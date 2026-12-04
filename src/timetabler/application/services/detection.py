import hashlib
import html
import logging
import re
from collections.abc import Hashable, Sequence
from datetime import date, datetime, timedelta, timezone

import orjson
from aiogram.exceptions import TelegramAPIError

from timetabler.application.ports import CreatorNotifier, ScheduleParser
from timetabler.application.ports.schedule_parser import CellValue
from timetabler.application.services.revision import RevisionService
from timetabler.application.services.settings import SettingsService
from timetabler.application.services.sheets import SheetsService
from timetabler.domain.revision_diff import compute_diff, new_groups_diff
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule import LessonFlag, ResolvedLesson, ResolvedTimetable, TimetableEntry
from timetabler.domain.timing import LessonTimingResolver
from timetabler.infrastructure.config.app import AppConfig
from timetabler.infrastructure.sheets import GoogleSheetsClient


def _normalize_cell(value: CellValue) -> str:
    text = re.sub(r"\s+", " ", str(value).strip())
    return re.sub(r"^(-?\d+)\.0+$", r"\1", text)


def _normalize_grid(values: list[list[CellValue]]) -> list[list[str]]:
    rows = []
    for row in values:
        cells = [_normalize_cell(c) for c in row]
        while cells and cells[-1] == "":
            cells.pop()
        if cells:
            rows.append(cells)
    return rows


def _grid_hash(values: list[list[CellValue]]) -> str:
    return hashlib.sha256(orjson.dumps(_normalize_grid(values))).hexdigest()


def _group_hash(entries: Sequence[TimetableEntry | ResolvedLesson]) -> str:
    def cols(e: TimetableEntry | ResolvedLesson) -> list[CellValue]:
        if isinstance(e, ResolvedLesson):
            return [e.ordinal, e.position, e.subgroup, e.slot, e.half,
                    e.start, e.end, e.subject, e.teacher, e.audience]
        return [None, e.position, e.subgroup, None, None, None, None,
                e.subject, e.teacher, e.audience]

    rows = [
        cols(e)
        for e in sorted(
            entries, key=lambda e: (e.position is None, e.position or 0, e.subgroup or 0)
        )
    ]
    return hashlib.sha256(orjson.dumps(rows)).hexdigest()


def _a1_indexes(ref: str) -> tuple[int, int] | None:
    m = re.fullmatch(r"([A-Za-z]+)(\d+)", ref)
    if not m:
        return None
    col = 0
    for ch in m.group(1).upper():
        col = col * 26 + (ord(ch) - ord("A") + 1)
    return int(m.group(2)) - 1, col - 1


def _a1_col(idx: int) -> str:
    out = ""
    idx += 1
    while idx:
        idx, rem = divmod(idx - 1, 26)
        out = chr(ord("A") + rem) + out
    return out


def _widened_range(a1_range: str, cell: str) -> str:
    bounds = re.fullmatch(r"([A-Za-z]+\d+):([A-Za-z]+\d+)", a1_range)
    target = _a1_indexes(cell)
    if not bounds or target is None:
        return a1_range
    r0 = _a1_indexes(bounds.group(1))
    r1 = _a1_indexes(bounds.group(2))
    if not r0 or not r1:
        return a1_range
    row0, col0 = min(r0[0], target[0]), min(r0[1], target[1])
    row1, col1 = max(r1[0], target[0]), max(r1[1], target[1])
    return f"{_a1_col(col0)}{row0 + 1}:{_a1_col(col1)}{row1 + 1}"


def _cell_in_grid(
    values: list[list[CellValue]], a1_range: str, cell: str
) -> CellValue | None:
    bounds = re.fullmatch(r"([A-Za-z]+\d+):([A-Za-z]+\d+)", a1_range)
    if not bounds:
        return None
    r0 = _a1_indexes(bounds.group(1))
    r1 = _a1_indexes(bounds.group(2))
    target = _a1_indexes(cell)
    if not r0 or not r1 or target is None:
        return None
    row, col = target
    if not (r0[0] <= row <= r1[0] and r0[1] <= col <= r1[1]):
        return None
    try:
        return values[row - r0[0]][col - r0[1]]
    except IndexError:
        return None


def parse_header_date(marker: str, formats: tuple[str, ...]) -> date | None:
    for match in re.findall(
        r"\d{1,4}\s*[.\-/]\s*\d{1,2}\s*[.\-/]\s*\d{1,4}", marker
    ):
        candidate = re.sub(r"\s+", "", match)
        for fmt in formats:
            try:
                return datetime.strptime(candidate, fmt).date()
            except ValueError:
                continue
    return None


class DetectionService:
    def __init__(
        self,
        sheets_client: GoogleSheetsClient,
        parser: ScheduleParser,
        settings_service: SettingsService,
        sheets_service: SheetsService,
        revision_service: RevisionService,
        notifier: CreatorNotifier,
        config: AppConfig,
        timing: LessonTimingResolver,
    ) -> None:
        self.sheets_client = sheets_client
        self.parser = parser
        self.settings_service = settings_service
        self.sheets_service = sheets_service
        self.revision_service = revision_service
        self.notifier = notifier
        self.config = config
        self.timing = timing
        self._logger = logging.getLogger(__name__)
        self._events = logging.getLogger("events")
        self._insane_hashes: set[str] = set()
        self._reported: set[tuple[Hashable, ...]] = set()

    async def _report_once(
        self, key: tuple[Hashable, ...], title: str, details: str = ""
    ) -> None:
        if key in self._reported:
            return
        if len(self._reported) > 500:
            self._reported.clear()
        self._reported.add(key)
        try:
            await self.notifier.notify_error(title, details)
        except TelegramAPIError:
            self._logger.exception("Cannot send error notice to creator")

    async def poll_day(self, for_date: date) -> Revision | None:
        weekday = for_date.weekday()
        source = await self.sheets_service.get_source(weekday)
        if not source or not source.spreadsheet_id:
            return None

        settings = await self.settings_service.get_sheets_settings()
        fetch_range = _widened_range(settings.schedule_range, settings.date_cell)
        values = await self.sheets_client.read_values(
            source.spreadsheet_id, fetch_range
        )
        content_hash = _grid_hash(values)

        settling = await self.revision_service.get_settling(for_date)
        if content_hash == source.last_hash:
            if settling is not None:
                return await self._on_stable_poll(settling)
            return None

        published = await self.revision_service.get_published(for_date)
        if (
            settling is not None
            and published is not None
            and content_hash == published.content_hash
        ):
            await self.revision_service.delete(settling.id)
            await self.sheets_service.set_last_hash(weekday, content_hash)
            self._events.info(
                "↩️ Ревизия #%s откатилась к опубликованной — удалена", settling.id
            )
            return None

        if content_hash in self._insane_hashes:
            if settling is not None and self._settle_elapsed(settling):
                return await self._settle(settling)
            return None

        raw_marker = _cell_in_grid(values, fetch_range, settings.date_cell)
        if raw_marker is None:
            marker = await self._read_marker(source.spreadsheet_id, settings.date_cell)
        else:
            marker = _normalize_cell(raw_marker)
        marker_date = parse_header_date(marker, self.config.date_formats)
        if marker_date != for_date:
            if marker_date is None:
                self._logger.warning(
                    "Cannot parse date in header %r for %s, skipping",
                    marker, for_date,
                )
                await self._report_once(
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
            if settling is not None and self._settle_elapsed(settling):
                return await self._settle(settling)
            return None

        parsed = self.parser.parse(values, default_date=for_date)
        snapshot = ResolvedTimetable(
            source_entries=parsed.entries,
            lessons=self.timing.resolve(parsed, for_date),
            base_audiences=parsed.base_audiences,
        )
        conflicts = sorted(
            {l.group_id for l in snapshot.lessons if LessonFlag.CONFLICT in l.flags}
        )
        if conflicts:
            await self._report_once(
                ("conflict", for_date, content_hash),
                f"Конфликт пар по времени · {for_date:%d.%m.%Y}",
                f"Пересекаются пары в группах: {', '.join(map(str, conflicts))}",
            )
        kur_markers = self.config.lesson_timing.kur_markers
        if parsed.entries and all(
            any(m in e.subject.lower() for m in kur_markers)
            for e in parsed.entries
        ):
            await self._report_once(
                ("kuronly", for_date, content_hash),
                f"Аномалия: только кураторские часы · {for_date:%d.%m.%Y}",
                f"В документе {len(parsed.entries)} записей, и все — кураторский час. "
                "Похоже, лист ещё заполняется — проверь таблицу.",
            )
        parent_entries = (
            await self.revision_service.get_entries(published.id) if published else []
        )
        if not self._is_sane(snapshot, parent_entries):
            if len(self._insane_hashes) > 500:
                self._insane_hashes.clear()
            self._insane_hashes.add(content_hash)
            self._logger.warning(
                "Detected insane document for %s (empty or groups dropped), skipping",
                for_date,
            )
            old_groups = len({e.group_id for e in parent_entries})
            new_groups = len({e.group_id for e in snapshot.source_entries})
            await self._report_once(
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
        kind = RevisionKind.NEW if published is None else RevisionKind.EDIT
        if kind == RevisionKind.EDIT:
            if published is None:
                self._logger.error("edit kind without published for %s", for_date)
                await self._report_once(
                    ("nopub", for_date),
                    f"Внутренняя ошибка · {for_date:%d.%m.%Y}",
                    "правка без опубликованной ревизии",
                )
                return None
            changed, diff = compute_diff(parent_entries, published.base_audiences, snapshot)
            if not changed:
                self._events.info(
                    "⏭ Правка на %s без реальных изменений в группах — пропущена",
                    for_date.strftime("%d.%m.%Y"),
                )
                return None
        else:
            changed = sorted({e.group_id for e in snapshot.lessons})
            diff = new_groups_diff(snapshot)

        revision = await self.revision_service.create(
            for_date=for_date,
            header=marker or None,
            content_hash=content_hash,
            group_hashes=self._group_hashes(snapshot),
            kind=kind,
            changed_groups=changed,
            diff=diff,
            parent_revision_id=published.id if published else None,
            snapshot=snapshot,
        )
        self._events.info(
            "🔎 Ревизия #%s (%s) на %s обнаружена: изменённые группы %s",
            revision.id, "новое расписание" if kind == RevisionKind.NEW else "правка",
            for_date.strftime("%d.%m.%Y"), changed,
        )
        if kind == RevisionKind.NEW:
            return await self._settle(revision)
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
        kind = RevisionKind.NEW if published is None else RevisionKind.EDIT
        if kind == RevisionKind.EDIT:
            if published is None:
                self._logger.error(
                    "edit kind without published for %s", settling.for_date
                )
                return None
            changed, diff = compute_diff(parent_entries, published.base_audiences, snapshot)
            if not changed:
                await self.revision_service.delete(settling.id)
                self._events.info(
                    "⏭ Ревизия #%s после доп. правок не меняет расписание — удалена",
                    settling.id,
                )
                return None
        else:
            changed = sorted({e.group_id for e in snapshot.lessons})
            diff = new_groups_diff(snapshot)

        updated = await self.revision_service.refresh_candidate(
            settling,
            header=marker or None,
            content_hash=content_hash,
            group_hashes=self._group_hashes(snapshot),
            kind=kind,
            changed_groups=changed,
            diff=diff,
            parent_revision_id=published.id if published else None,
            snapshot=snapshot,
        )
        if kind == RevisionKind.NEW and updated is not None:
            return await self._settle(updated)
        return None

    async def _withdraw(self, for_date: date, content_hash: str, marker: str) -> None:
        hidden = await self.revision_service.hide_day(for_date)
        if not hidden:
            return
        await self.sheets_service.set_last_hash(for_date.weekday(), content_hash)
        self._events.info(
            "🙈 Расписание на %s скрыто (ревизии %s): в шапке %r — ждём валидную дату",
            for_date.strftime("%d.%m.%Y"), [r.id for r in hidden], marker,
        )
        try:
            await self.notifier.notify_creator(
                self.config.revisions.hidden_notice_text.format(
                    date=for_date.strftime("%d.%m.%Y"),
                    marker=html.escape(marker or "пусто"),
                )
            )
        except TelegramAPIError:
            self._logger.exception("Cannot send hidden notice to creator")

    def _settle_elapsed(self, revision: Revision) -> bool:
        elapsed = datetime.now(timezone.utc) - revision.detected_at
        return elapsed >= timedelta(
            seconds=self.config.revisions.max_settle_seconds
        )

    async def _on_stable_poll(self, settling: Revision) -> Revision | None:
        rev = await self.revision_service.bump_stable(settling.id)
        if rev is None:
            return None
        if (
            rev.stable_polls >= self.config.revisions.stable_polls
            or self._settle_elapsed(rev)
        ):
            return await self._settle(rev)
        return None

    async def _settle(self, revision: Revision) -> Revision | None:
        rev = await self.revision_service.mark_settled(
            revision.id, datetime.now(timezone.utc)
        )
        return await self._gate(rev or revision)

    def _is_mass_change(self, revision: Revision) -> bool:
        total = len(revision.group_hashes)
        if revision.kind != RevisionKind.EDIT or not total:
            return False
        changed = len(revision.changed_groups)
        return (
            changed >= self.config.revisions.mass_change_min_groups
            and changed / total >= self.config.revisions.mass_change_threshold
        )

    async def _gate(self, revision: Revision) -> Revision | None:
        settings = await self.settings_service.get_sheets_settings()
        age = int((datetime.now(timezone.utc) - revision.detected_at).total_seconds())
        mass = self._is_mass_change(revision)
        if mass:
            self._events.info(
                "⚠️ Ревизия #%s — массовая правка (%s из %s групп) — ждёт подтверждения",
                revision.id, len(revision.changed_groups), len(revision.group_hashes),
            )
        if settings.require_confirmation or mass:
            self._events.info(
                "🕓 Ревизия #%s стабильна (%s с после обнаружения) — ждёт подтверждения админа",
                revision.id, age,
            )
            rev = await self.revision_service.set_status(revision.id, RevisionStatus.PENDING_APPROVAL)
            await self.notifier.ask_revision_approval(rev or revision)
            return None
        self._events.info(
            "✅ Ревизия #%s стабильна (%s с после обнаружения) — отправляю в рассылку",
            revision.id, age,
        )
        return await self.revision_service.set_status(revision.id, RevisionStatus.APPROVED)

    def _is_sane(
        self, snapshot: ResolvedTimetable, parent_entries: list[ResolvedLesson]
    ) -> bool:
        if not snapshot.source_entries:
            return False
        if not parent_entries:
            return True
        old_groups = {e.group_id for e in parent_entries}
        new_groups = {e.group_id for e in snapshot.source_entries}
        return len(new_groups) >= len(old_groups) * 2 / 3

    @staticmethod
    def _group_hashes(snapshot: ResolvedTimetable) -> dict[int, str]:
        by_group: dict[int, list[TimetableEntry]] = {}
        for e in snapshot.source_entries:
            by_group.setdefault(e.group_id, []).append(e)
        return {g: _group_hash(entries) for g, entries in by_group.items()}

    async def _read_marker(self, spreadsheet_id: str, date_cell: str) -> str:
        values: list[list[CellValue]] = await self.sheets_client.read_values(
            spreadsheet_id, date_cell
        )
        if not values or not values[0]:
            return ""
        return _normalize_cell(values[0][0])
