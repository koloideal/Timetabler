import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from timetabler.application.administration.settings import SettingsService
from timetabler.application.config import RevisionsConfig
from timetabler.application.models import SheetsSettings
from timetabler.application.ports import CreatorNotifier
from timetabler.application.scheduling.anomaly_reports import RevisionAnomalyReportService
from timetabler.application.scheduling.revisions import RevisionWriteService
from timetabler.application.scheduling.transitions import RevisionTransitions
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus


class RevisionLifecycleService:
    def __init__(
        self,
        revision_writes: RevisionWriteService,
        transitions: RevisionTransitions,
        settings_service: SettingsService,
        notifier: CreatorNotifier,
        config: RevisionsConfig,
        anomaly_reports: RevisionAnomalyReportService,
    ) -> None:
        self.revision_writes = revision_writes
        self.transitions = transitions
        self.settings_service = settings_service
        self.notifier = notifier
        self.config = config
        self.anomaly_reports = anomaly_reports
        self._events = logging.getLogger("events")

    def settle_elapsed(self, revision: Revision) -> bool:
        elapsed = datetime.now(UTC) - revision.detected_at
        return elapsed >= timedelta(seconds=self.config.max_settle_seconds)

    async def on_stable_poll(self, settling: Revision) -> Revision | None:
        revision = await self.revision_writes.bump_stable(settling.id)
        if revision is None:
            return None
        if (
            revision.stable_polls >= self.config.stable_polls
            or self.settle_elapsed(revision)
        ):
            return await self.settle(revision)
        return None

    async def settle(self, revision: Revision) -> Revision | None:
        updated = await self.transitions.settle(revision, datetime.now(UTC))
        return await self.gate(updated)

    def anomaly_review_elapsed(self, revision: Revision, review_seconds: int) -> bool:
        if review_seconds <= 0 or revision.settled_at is None:
            return True
        settled_at = revision.settled_at
        if settled_at.tzinfo is None:
            settled_at = settled_at.replace(tzinfo=UTC)
        deadline = settled_at + timedelta(seconds=review_seconds)
        return datetime.now(UTC) >= deadline

    def is_mass_change(self, revision: Revision) -> bool:
        total = len(revision.group_hashes)
        if revision.kind != RevisionKind.EDIT or not total:
            return False
        changed = len(revision.changed_groups)
        return (
            changed >= self.config.mass_change_min_groups
            and changed / total >= self.config.mass_change_threshold
        )

    async def _hold_for_anomaly_review(
        self, revision: Revision, settings: SheetsSettings
    ) -> bool:
        review_seconds = settings.anomaly_review_seconds
        if review_seconds <= 0:
            return False
        report = await self.anomaly_reports.inspect(revision, review_seconds)
        if not report.has_blocking_anomalies:
            return False
        if self.anomaly_review_elapsed(revision, review_seconds):
            return False
        if revision.status == RevisionStatus.SETTLING:
            revision = await self.transitions.start_anomaly_review(revision)
            report = replace(report, revision=revision)
            self._events.info(
                "🚨 Ревизия #%s: аномалий %s — пауза %s с перед публикацией",
                revision.id,
                len(report.blocking_anomalies),
                review_seconds,
            )
        elif revision.status != RevisionStatus.ANOMALY_REVIEW:
            return False
        await self.anomaly_reports.ensure_reported(report)
        return True

    async def gate(self, revision: Revision) -> Revision | None:
        settings = await self.settings_service.get_sheets_settings()
        held = await self._hold_for_anomaly_review(revision, settings)
        if held:
            return None
        if revision.status == RevisionStatus.ANOMALY_REVIEW:
            self._events.info(
                "⏳ Окно проверки аномалий ревизии #%s истекло — продолжаю публикацию",
                revision.id,
            )
        age = int((datetime.now(UTC) - revision.detected_at).total_seconds())
        mass = self.is_mass_change(revision)
        if mass:
            self._events.info(
                "⚠️ Ревизия #%s — массовая правка (%s из %s групп) — ждёт подтверждения",
                revision.id,
                len(revision.changed_groups),
                len(revision.group_hashes),
            )
        if settings.require_confirmation or mass:
            self._events.info(
                "🕓 Ревизия #%s стабильна (%s с после обнаружения) — ждёт подтверждения админа",
                revision.id,
                age,
            )
            updated = await self.transitions.wait_for_approval(revision)
            await self.notifier.ask_revision_approval(updated)
            return None
        self._events.info(
            "✅ Ревизия #%s стабильна (%s с после обнаружения) — отправляю в рассылку",
            revision.id,
            age,
        )
        return await self.transitions.auto_approve(revision)
