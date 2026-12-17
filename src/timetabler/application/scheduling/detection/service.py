import logging
from collections.abc import Hashable
from dataclasses import dataclass, replace
from datetime import date

from timetabler.application.administration.error_reporting import ErrorReporter
from timetabler.application.administration.settings import SettingsService
from timetabler.application.config import DetectionConfig
from timetabler.application.exceptions import NotificationError
from timetabler.application.models import SheetSource, SheetsSettings
from timetabler.application.ports.content_hasher import ContentHasher
from timetabler.application.ports import CreatorNotifier, ScheduleParser
from timetabler.application.ports.repositories import RevisionReadRepository
from timetabler.application.scheduling.detection.candidates import build_revision_candidate
from timetabler.application.scheduling.detection.lifecycle import RevisionLifecycleService
from timetabler.application.scheduling.detection.snapshots import (
    SheetSnapshot,
    SheetSnapshotReader,
    parse_header_date,
)
from timetabler.application.scheduling.detection.validation import snapshot_is_sane
from timetabler.application.scheduling.anomaly_reports import RevisionAnomalyReportService
from timetabler.application.scheduling.revisions import RevisionWriteService
from timetabler.application.scheduling.sheets import SheetsService
from timetabler.application.scheduling.teacher_directory import TeacherDirectory
from timetabler.application.scheduling.transitions import RevisionTransitions
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule import ResolvedLesson, ResolvedTimetable
from timetabler.domain.timing import LessonTimingResolver


class DetectionState:
    def __init__(self) -> None:
        self.insane_hashes: set[str] = set()
        self.reported_errors: set[tuple[Hashable, ...]] = set()


@dataclass(frozen=True)
class DetectionInput:
    source: SheetSource
    settings: SheetsSettings
    sheet: SheetSnapshot


@dataclass(frozen=True)
class ValidatedSnapshot:
    snapshot: ResolvedTimetable
    parent_entries: list[ResolvedLesson]


class DetectRevision:
    def __init__(
        self,
        sheet_snapshots: SheetSnapshotReader,
        content_hasher: ContentHasher,
        parser: ScheduleParser,
        settings_service: SettingsService,
        sheets_service: SheetsService,
        revision_reads: RevisionReadRepository,
        revision_writes: RevisionWriteService,
        transitions: RevisionTransitions,
        teacher_directory: TeacherDirectory,
        anomaly_reports: RevisionAnomalyReportService,
        notifier: CreatorNotifier,
        config: DetectionConfig,
        timing: LessonTimingResolver,
        state: DetectionState,
    ) -> None:
        self.parser = parser
        self.settings_service = settings_service
        self.sheets_service = sheets_service
        self.revision_reads = revision_reads
        self.revision_writes = revision_writes
        self.teacher_directory = teacher_directory
        self.notifier = notifier
        self.config = config
        self.timing = timing
        self._logger = logging.getLogger(__name__)
        self._events = logging.getLogger("events")
        self.state = state
        self.sheet_snapshots = sheet_snapshots
        self.content_hasher = content_hasher
        self.error_reporter = ErrorReporter(notifier, state.reported_errors)
        self.lifecycle = RevisionLifecycleService(
            revision_writes, transitions, settings_service, notifier, config.revisions,
            anomaly_reports,
        )

    async def execute(self, for_date: date) -> Revision | None:
        input_data = await self._read_input(for_date)
        if input_data is None:
            return None
        weekday = for_date.weekday()
        content_hash = input_data.sheet.content_hash

        settling = await self._active_candidate(for_date)
        published = await self.revision_reads.get_published(for_date)

        handled, outcome = await self._handle_unchanged(
            input_data, settling, content_hash
        )
        if handled:
            return outcome
        if await self._drop_rollback(weekday, settling, published, content_hash):
            return None
        handled, outcome = await self._handle_known_insane(settling, content_hash)
        if handled:
            return outcome
        handled, outcome = await self._handle_header(
            for_date, weekday, input_data, settling, content_hash
        )
        if handled:
            return outcome

        validated = await self._validated_snapshot(
            for_date, input_data.sheet, published, content_hash
        )
        if validated is None:
            return None

        if settling is not None:
            approved = await self._refresh(
                settling,
                validated.snapshot,
                input_data.sheet.marker,
                content_hash,
                published,
                validated.parent_entries,
            )
        else:
            approved = await self._create(
                for_date,
                validated.snapshot,
                input_data.sheet.marker,
                content_hash,
                published,
                validated.parent_entries,
            )

        await self.sheets_service.set_last_hash(weekday, content_hash)
        if input_data.sheet.marker:
            await self.sheets_service.mark_header(weekday, input_data.sheet.marker)
        return approved

    async def _read_input(self, for_date: date) -> DetectionInput | None:
        weekday = for_date.weekday()
        source = await self.sheets_service.get_source(weekday)
        if not source or not source.spreadsheet_id:
            return None
        settings = await self.settings_service.get_sheets_settings()
        sheet = await self.sheet_snapshots.read(
            source.spreadsheet_id, settings.schedule_range, settings.date_cell
        )
        return DetectionInput(source=source, settings=settings, sheet=sheet)

    async def _active_candidate(self, for_date: date) -> Revision | None:
        settling = await self.revision_reads.get_settling(for_date)
        if settling is not None:
            return settling
        return await self.revision_reads.get_anomaly_review(for_date)

    async def _handle_unchanged(
        self,
        input_data: DetectionInput,
        settling: Revision | None,
        content_hash: str,
    ) -> tuple[bool, Revision | None]:
        if content_hash != input_data.source.last_hash:
            return False, None
        if settling is not None:
            if settling.status == RevisionStatus.ANOMALY_REVIEW:
                return True, await self.lifecycle.gate(settling)
            return True, await self.lifecycle.on_stable_poll(settling)
        return True, None

    async def _drop_rollback(
        self,
        weekday: int,
        settling: Revision | None,
        published: Revision | None,
        content_hash: str,
    ) -> bool:
        if (
            settling is None
            or published is None
            or content_hash != published.content_hash
        ):
            return False
        await self.revision_writes.delete(settling.id)
        await self.sheets_service.set_last_hash(weekday, content_hash)
        self._events.info(
            "↩️ Ревизия #%s откатилась к опубликованной — удалена", settling.id
        )
        return True

    async def _handle_known_insane(
        self,
        settling: Revision | None,
        content_hash: str,
    ) -> tuple[bool, Revision | None]:
        if content_hash not in self.state.insane_hashes:
            return False, None
        if settling is not None and self.lifecycle.settle_elapsed(settling):
            if settling.status == RevisionStatus.ANOMALY_REVIEW:
                return True, await self.lifecycle.gate(settling)
            return True, await self.lifecycle.settle(settling)
        return True, None

    async def _handle_header(
        self,
        for_date: date,
        weekday: int,
        input_data: DetectionInput,
        settling: Revision | None,
        content_hash: str,
    ) -> tuple[bool, Revision | None]:
        marker = input_data.sheet.marker
        marker_date = parse_header_date(marker, self.config.date_formats)
        if marker_date == for_date:
            return False, None
        if marker_date is None:
            self._logger.warning(
                "Cannot parse date in header %r for %s, skipping",
                marker, for_date,
            )
            await self.error_reporter.report_once(
                ("header", for_date, marker),
                f"Не распознана дата в шапке · {for_date:%d.%m.%Y}",
                f"Ячейка {input_data.settings.date_cell}: «{marker}»",
            )
        else:
            self._logger.info(
                "Sheet header %r is for %s, not %s — skipping",
                marker, marker_date, for_date,
            )
        if marker:
            await self.sheets_service.mark_header(weekday, marker)
        if marker_date is None or marker_date < for_date:
            await self._withdraw(for_date, content_hash, marker)
            return True, None
        if settling is not None and self.lifecycle.settle_elapsed(settling):
            if settling.status == RevisionStatus.ANOMALY_REVIEW:
                return True, await self.lifecycle.gate(settling)
            return True, await self.lifecycle.settle(settling)
        return True, None

    async def _validated_snapshot(
        self,
        for_date: date,
        sheet: SheetSnapshot,
        published: Revision | None,
        content_hash: str,
    ) -> ValidatedSnapshot | None:
        parsed = self.parser.parse(sheet.values, default_date=for_date)
        entries = await self.teacher_directory.dedupe_entries(parsed.entries)
        deduped = replace(parsed, entries=entries)
        snapshot = ResolvedTimetable(
            source_entries=entries,
            lessons=self.timing.resolve(deduped, for_date),
            base_audiences=parsed.base_audiences,
        )
        parent_entries = (
            await self.revision_reads.get_entries(published.id) if published else []
        )
        if snapshot_is_sane(snapshot, parent_entries):
            return ValidatedSnapshot(snapshot=snapshot, parent_entries=parent_entries)
        if len(self.state.insane_hashes) > 500:
            self.state.insane_hashes.clear()
        self.state.insane_hashes.add(content_hash)
        self._logger.warning(
            "Detected insane document for %s (empty or groups dropped), skipping",
            for_date,
        )
        old_groups = len({e.group_id for e in parent_entries})
        new_groups = len({e.group_id for e in snapshot.source_entries})
        await self.error_reporter.report_once(
            ("insane", for_date, content_hash),
            f"Подозрительный документ · {for_date:%d.%m.%Y} — пропущен",
            f"Групп в документе: {new_groups}, в опубликованном: {old_groups}"
            if snapshot.source_entries else "В документе не найдено ни одной пары",
        )
        return None

    async def _create(
        self,
        for_date: date,
        snapshot: ResolvedTimetable,
        marker: str,
        content_hash: str,
        published: Revision | None,
        parent_entries: list[ResolvedLesson],
    ) -> Revision | None:
        candidate = build_revision_candidate(snapshot, published, parent_entries, self.content_hasher)
        if candidate is None:
            self._events.info(
                "⏭ Правка на %s без реальных изменений в группах — пропущена",
                for_date.strftime("%d.%m.%Y"),
            )
            return None
        revision = await self.revision_writes.create(
            for_date=for_date,
            header=marker or None,
            content_hash=content_hash,
            group_hashes=candidate.group_hashes,
            kind=candidate.kind,
            changed_groups=candidate.changed_groups,
            diff=candidate.diff,
            parent_revision_id=candidate.parent_revision_id,
            snapshot=snapshot,
        )
        self._events.info(
            "🔎 Ревизия #%s (%s) на %s обнаружена: изменённые группы %s",
            revision.id,
            "новое расписание" if candidate.kind == RevisionKind.NEW else "правка",
            for_date.strftime("%d.%m.%Y"),
            candidate.changed_groups,
        )
        await self.teacher_directory.record_snapshot(snapshot)
        if candidate.kind == RevisionKind.NEW:
            return await self.lifecycle.settle(revision)
        return None

    async def _refresh(
        self,
        settling: Revision,
        snapshot: ResolvedTimetable,
        marker: str,
        content_hash: str,
        published: Revision | None,
        parent_entries: list[ResolvedLesson],
    ) -> Revision | None:
        candidate = build_revision_candidate(snapshot, published, parent_entries, self.content_hasher)
        if candidate is None:
            await self.revision_writes.delete(settling.id)
            self._events.info(
                "⏭ Ревизия #%s после доп. правок не меняет расписание — удалена",
                settling.id,
            )
            return None
        updated = await self.revision_writes.refresh_candidate(
            settling,
            header=marker or None,
            content_hash=content_hash,
            group_hashes=candidate.group_hashes,
            kind=candidate.kind,
            changed_groups=candidate.changed_groups,
            diff=candidate.diff,
            parent_revision_id=candidate.parent_revision_id,
            snapshot=snapshot,
        )
        if updated is not None:
            await self.teacher_directory.record_snapshot(snapshot)
        if candidate.kind == RevisionKind.NEW and updated is not None:
            return await self.lifecycle.settle(updated)
        return None

    async def _withdraw(self, for_date: date, content_hash: str, marker: str) -> None:
        hidden = await self.revision_writes.hide_day(for_date)
        if not hidden:
            return
        await self.sheets_service.set_last_hash(for_date.weekday(), content_hash)
        self._events.info(
            "🙈 Расписание на %s скрыто (ревизии %s): в шапке %r — ждём валидную дату",
            for_date.strftime("%d.%m.%Y"), [r.id for r in hidden], marker,
        )
        try:
            await self.notifier.notify_hidden_revision(for_date, marker)
        except NotificationError:
            self._logger.exception("Cannot send hidden notice to creator")
