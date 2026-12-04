import logging
from datetime import datetime, timedelta, timezone

from timetabler.application.administration.settings import SettingsService
from timetabler.application.ports import CreatorNotifier
from timetabler.application.scheduling.revisions import RevisionService
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus
from timetabler.infrastructure.config.app import RevisionsConfig


class RevisionLifecycleService:
    def __init__(
        self,
        revision_service: RevisionService,
        settings_service: SettingsService,
        notifier: CreatorNotifier,
        config: RevisionsConfig,
    ) -> None:
        self.revision_service = revision_service
        self.settings_service = settings_service
        self.notifier = notifier
        self.config = config
        self._events = logging.getLogger("events")

    def settle_elapsed(self, revision: Revision) -> bool:
        elapsed = datetime.now(timezone.utc) - revision.detected_at
        return elapsed >= timedelta(seconds=self.config.max_settle_seconds)

    async def on_stable_poll(self, settling: Revision) -> Revision | None:
        revision = await self.revision_service.bump_stable(settling.id)
        if revision is None:
            return None
        if (
            revision.stable_polls >= self.config.stable_polls
            or self.settle_elapsed(revision)
        ):
            return await self.settle(revision)
        return None

    async def settle(self, revision: Revision) -> Revision | None:
        updated = await self.revision_service.mark_settled(
            revision.id, datetime.now(timezone.utc)
        )
        return await self.gate(updated or revision)

    def is_mass_change(self, revision: Revision) -> bool:
        total = len(revision.group_hashes)
        if revision.kind != RevisionKind.EDIT or not total:
            return False
        changed = len(revision.changed_groups)
        return (
            changed >= self.config.mass_change_min_groups
            and changed / total >= self.config.mass_change_threshold
        )

    async def gate(self, revision: Revision) -> Revision | None:
        settings = await self.settings_service.get_sheets_settings()
        age = int((datetime.now(timezone.utc) - revision.detected_at).total_seconds())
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
            updated = await self.revision_service.set_status(
                revision.id, RevisionStatus.PENDING_APPROVAL
            )
            await self.notifier.ask_revision_approval(updated or revision)
            return None
        self._events.info(
            "✅ Ревизия #%s стабильна (%s с после обнаружения) — отправляю в рассылку",
            revision.id,
            age,
        )
        return await self.revision_service.set_status(
            revision.id, RevisionStatus.APPROVED
        )
