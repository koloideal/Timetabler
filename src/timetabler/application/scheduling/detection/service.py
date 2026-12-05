import logging
from collections.abc import Hashable
from datetime import date

from timetabler.application.administration.error_reporting import ErrorReporter
from timetabler.application.administration.settings import SettingsService
from timetabler.application.config import DetectionConfig
from timetabler.application.exceptions import NotificationError
from timetabler.application.ports import CreatorNotifier, ScheduleParser
from timetabler.application.ports.repositories import RevisionReadRepository
from timetabler.application.scheduling.detection.candidates import build_revision_candidate
from timetabler.application.scheduling.detection.lifecycle import RevisionLifecycleService
from timetabler.application.scheduling.detection.snapshots import SheetSnapshotReader, parse_header_date
from timetabler.application.scheduling.detection.validation import (
    conflict_groups,
    only_curator_hours,
    snapshot_is_sane,
)
from timetabler.application.scheduling.revisions import RevisionWriteService
from timetabler.application.scheduling.sheets import SheetsService
from timetabler.application.scheduling.teacher_directory import TeacherDirectory
from timetabler.application.scheduling.transitions import RevisionTransitions
from timetabler.domain.revisions import Revision, RevisionKind
from timetabler.domain.schedule import ResolvedLesson, ResolvedTimetable
from timetabler.domain.timing import LessonTimingResolver


class DetectionState:
    def __init__(self) -> None:
        self.insane_hashes: set[str] = set()
        self.reported_errors: set[tuple[Hashable, ...]] = set()


class DetectRevision:
    def __init__(
        self,
        sheet_snapshots: SheetSnapshotReader,
        parser: ScheduleParser,
        settings_service: SettingsService,
        sheets_service: SheetsService,
        revision_reads: RevisionReadRepository,
        revision_writes: RevisionWriteService,
        transitions: RevisionTransitions,
        teacher_directory: TeacherDirectory,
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
        self.error_reporter = ErrorReporter(notifier, state.reported_errors)
        self.lifecycle = RevisionLifecycleService(
            revision_writes, transitions, settings_service, notifier, config.revisions
        )

    async def execute(self, for_date: date) -> Revision | None:
        weekday = for_date.weekday()
        source = await self.sheets_service.get_source(weekday)
        if not source or not source.spreadsheet_id:
            return None

        settings = await self.settings_service.get_sheets_settings()
        sheet = await self.sheet_snapshots.read(
            source.spreadsheet_id, settings.schedule_range, settings.date_cell
        )
        values = sheet.values
        content_hash = sheet.content_hash

        settling = await self.revision_reads.get_settling(for_date)
        if content_hash == source.last_hash:
            if settling is not None:
                return await self.lifecycle.on_stable_poll(settling)
            return None

        published = await self.revision_reads.get_published(for_date)
        if (
            settling is not None
            and published is not None
            and content_hash == published.content_hash
        ):
            await self.revision_writes.delete(settling.id)
            await self.sheets_service.set_last_hash(weekday, content_hash)
            self._events.info(
                "↩️ Ревизия #%s откатилась к опубликованной — удалена", settling.id
            )
            return None

        if content_hash in self.state.insane_hashes:
            if settling is not None and self.lifecycle.settle_elapsed(settling):
                return await self.lifecycle.settle(settling)
            return None

        marker = sheet.marker
        marker_date = parse_header_date(marker, self.config.date_formats)
        if marker_date != for_date:
            if marker_date is None:
                self._logger.warning(
                    "Cannot parse date in header %r for %s, skipping",
                    marker, for_date,
                )
                await self.error_reporter.report_once(
                    ("header", for_date, marker),
                    f"Не распознана дата в шапке · {for_date:%d.%m.%Y}",
                    f"Ячейка {settings.date_cell}: «{marker}»",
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
                return None
            if settling is not None and self.lifecycle.settle_elapsed(settling):
                return await self.lifecycle.settle(settling)
            return None

        parsed = self.parser.parse(values, default_date=for_date)
        snapshot = ResolvedTimetable(
            source_entries=parsed.entries,
            lessons=self.timing.resolve(parsed, for_date),
            base_audiences=parsed.base_audiences,
        )
        conflicts = conflict_groups(snapshot)
        if conflicts:
            await self.error_reporter.report_once(
                ("conflict", for_date, content_hash),
                f"Конфликт пар по времени · {for_date:%d.%m.%Y}",
                f"Пересекаются пары в группах: {', '.join(map(str, conflicts))}",
            )
        if only_curator_hours(parsed.entries, self.config.lesson_timing.kur_markers):
            await self.error_reporter.report_once(
                ("kuronly", for_date, content_hash),
                f"Аномалия: только кураторские часы · {for_date:%d.%m.%Y}",
                f"В документе {len(parsed.entries)} записей, и все — кураторский час. "
                "Похоже, лист ещё заполняется — проверь таблицу.",
            )
        parent_entries = (
            await self.revision_reads.get_entries(published.id) if published else []
        )
        if not snapshot_is_sane(snapshot, parent_entries):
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

        if settling is not None:
            approved = await self._refresh(settling, snapshot, marker, content_hash, published, parent_entries)
        else:
            approved = await self._create(for_date, snapshot, marker, content_hash, published, parent_entries)

        await self.sheets_service.set_last_hash(weekday, content_hash)
        if marker:
            await self.sheets_service.mark_header(weekday, marker)
        return approved

    async def _create(
        self,
        for_date: date,
        snapshot: ResolvedTimetable,
        marker: str,
        content_hash: str,
        published: Revision | None,
        parent_entries: list[ResolvedLesson],
    ) -> Revision | None:
        candidate = build_revision_candidate(snapshot, published, parent_entries)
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
        candidate = build_revision_candidate(snapshot, published, parent_entries)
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
