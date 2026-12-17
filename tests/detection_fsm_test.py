import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Sequence, Any

from timetabler.application.config import AppConfig, DetectionConfig
from timetabler.application.models import RevisionAnomalyReport, SheetSource, SheetsSettings
from timetabler.application.scheduling.detection.service import DetectionState, DetectRevision
from timetabler.application.scheduling.detection.snapshots import (
    SheetSnapshotReader,
    normalize_cell,
    normalize_grid,
)
from timetabler.infrastructure.hashing import OrjsonContentHasher

HASHER = OrjsonContentHasher()


def grid_hash(values) -> str:
    return HASHER.digest(normalize_grid(values))
from timetabler.application.scheduling.teacher_directory import TeacherDirectory
from timetabler.application.scheduling.transitions import RevisionTransitions
from timetabler.domain.revisions import Revision
from timetabler.domain.schedule_anomalies import detect_schedule_anomalies
from timetabler.domain.schedule import LessonHalf, LessonKind, ParsedTimetable, ResolvedLesson, TimetableEntry
from timetabler.presentation.messages.notifications import hidden_revision_text

FOR_DATE = date(2026, 11, 5)  # Thursday
MARKER = f"РАСПИСАНИЕ ЗАНЯТИЙ НА {FOR_DATE:%d.%m.%Y}"


def _lesson(subject: str, position: int = 1) -> ResolvedLesson:
    return ResolvedLesson(
        group_id=2124,
        date=FOR_DATE,
        position=position,
        subgroup=None,
        ordinal=1,
        slot=position,
        half=LessonHalf.FULL,
        start=32400,
        end=38100,
        kind=LessonKind.LESSON,
        subject=subject,
        teacher=None,
        audience=None,
        flags=frozenset(),
        source_time=None,
    )


def _entry(subject: str, position: int = 1) -> TimetableEntry:
    return TimetableEntry(
        group_id=2124,
        date=FOR_DATE,
        position=position,
        subject=subject,
    )


def _revision(rev_id: int, status: str, **kw) -> Revision:
    base: dict[str, Any] = dict(
        id=rev_id,
        for_date=FOR_DATE,
        weekday=FOR_DATE.weekday(),
        header=None,
        content_hash="h",
        group_hashes={2124: "x"},
        base_audiences={},
        kind="edit",
        changed_groups=[2124],
        diff={},
        parent_revision_id=None,
        status=status,
        stable_polls=0,
        detected_at=datetime.now(UTC),
        settled_at=None,
        published_at=None,
    )
    base.update(kw)
    return Revision(**base)


class FakeSheetsClient:
    def __init__(self, values) -> None:
        self.values = values

    async def read_values(self, spreadsheet_id, a1_range):
        return self.values


class FakeParser:
    def __init__(self, parsed) -> None:
        self.parsed = parsed

    def parse(self, values, default_date):
        return self.parsed


class FakeTiming:
    def resolve(self, parsed, for_date):
        lessons = []
        for e in parsed.entries:
            start = (
                32400 + (e.position - 1) * 5400
                if e.position is not None else None
            )
            lessons.append(ResolvedLesson(
                group_id=e.group_id,
                date=e.date,
                position=e.position,
                subgroup=e.subgroup,
                ordinal=e.position or 0,
                slot=e.position,
                half=LessonHalf.FULL,
                start=start,
                end=start + 5400 if start is not None else None,
                kind=(
                    LessonKind.KUR if "куратор" in e.subject.lower() else LessonKind.LESSON
                ),
                subject=e.subject,
                teacher=e.teacher,
                audience=e.audience,
                flags=frozenset(),
                source_time=e.starts_at,
            ))
        return lessons


class FakeSettingsService:
    def __init__(self, require_confirmation: bool=False, anomaly_review_seconds: int=600) -> None:
        self.anomaly_review_seconds = anomaly_review_seconds
        self.settings = SheetsSettings(
            schedule_range="A1:I200",
            date_cell="A1",
            poll_interval_seconds=180,
            lookahead_poll_seconds=3600,
            require_confirmation=require_confirmation,
            anomaly_review_seconds=anomaly_review_seconds,
        )

    async def get_sheets_settings(self):
        return self.settings


class FakeSheetsService:
    def __init__(self, last_hash=None) -> None:
        self.source = SheetSource(
            weekday=FOR_DATE.weekday(),
            spreadsheet_id="sid",
            last_header=None,
            last_hash=last_hash,
        )

    async def get_source(self, weekday):
        return self.source if weekday == self.source.weekday else None

    async def set_last_hash(self, weekday, content_hash) -> None:
        self.source.last_hash = content_hash

    async def mark_header(self, weekday, marker) -> None:
        self.source.last_header = marker


class FakeNotifier:
    def __init__(self) -> None:
        self.approvals = []
        self.errors = []
        self.messages = []

    async def notify_creator(self, text: str) -> None:
        self.messages.append(text)

    async def ask_revision_approval(self, revision) -> None:
        self.approvals.append(revision)

    async def notify_error(self, title, details: str="") -> None:
        self.errors.append((title, details))

    async def notify_hidden_revision(self, for_date, marker) -> None:
        self.messages.append(hidden_revision_text(for_date, marker))


class FakeKnownTeachers:
    def __init__(self) -> None:
        self.names = set()

    async def list_names(self):
        return sorted(self.names)

    async def touch(self, names: Sequence[str]) -> None:
        self.names.update(names)


class FakeRevisionService:
    def __init__(self) -> None:
        self.revisions: dict[int, Revision] = {}
        self.entries: dict[int, list] = {}
        self._next_id = 1

    def _save(self, rev):
        self.revisions[rev.id] = rev
        return rev

    def seed(self, rev, entries=None):
        self._save(rev)
        self.entries[rev.id] = entries or []
        self._next_id = max(self._next_id, rev.id + 1)
        return rev

    async def get_settling(self, for_date):
        for r in self.revisions.values():
            if r.for_date == for_date and r.status == "settling":
                return r
        return None

    async def get_anomaly_review(self, for_date):
        for r in self.revisions.values():
            if r.for_date == for_date and r.status == "anomaly_review":
                return r
        return None

    async def get_published(self, for_date):
        for r in sorted(self.revisions.values(), key=lambda r: -r.id):
            if r.for_date == for_date and r.status == "published":
                return r
        return None

    async def get_entries(self, revision_id):
        return list(self.entries.get(revision_id, []))

    async def create(self, *, snapshot, **kw):
        rev = _revision(self._next_id, status="settling", **kw)
        self._next_id += 1
        self.entries[rev.id] = list(snapshot.lessons)
        return self._save(rev)

    async def refresh_candidate(self, settling, *, snapshot, **kw):
        old = self.revisions[settling.id]
        rev = _revision(
            old.id, "settling", stable_polls=0,
            detected_at=old.detected_at, settled_at=None,
            anomaly_reported_at=None, **kw
        )
        self.entries[rev.id] = list(snapshot.lessons)
        return self._save(rev)

    async def bump_stable(self, revision_id):
        old = self.revisions[revision_id]
        old.stable_polls += 1
        return old

    async def mark_settled(self, revision_id, settled_at):
        old = self.revisions[revision_id]
        old.settled_at = settled_at
        return old

    async def mark_anomaly_review(self, revision_id):
        return await self._set_status(revision_id, "anomaly_review")

    async def mark_anomaly_reported(self, revision_id, reported_at):
        old = self.revisions[revision_id]
        old.anomaly_reported_at = reported_at
        return old

    async def mark_pending_approval(self, revision_id):
        return await self._set_status(revision_id, "pending_approval")

    async def mark_approved(self, revision_id):
        return await self._set_status(revision_id, "approved")

    async def mark_rejected(self, revision_id):
        return await self._set_status(revision_id, "rejected")

    async def mark_published(self, revision_id, published_at):
        old = await self._set_status(revision_id, "published")
        old.published_at = published_at
        return old

    async def _set_status(self, revision_id, status: str):
        old = self.revisions[revision_id]
        old.status = status
        return old

    async def delete(self, revision_id):
        return self.revisions.pop(revision_id, None) is not None

    async def hide_day(self, for_date):
        for r in list(self.revisions.values()):
            if r.for_date == for_date and r.status in ("settling", "anomaly_review", "pending_approval"):
                del self.revisions[r.id]
        hidden = [
            r for r in self.revisions.values()
            if r.for_date == for_date and r.status == "published"
        ]
        for r in hidden:
            r.status = "hidden"
        return hidden


class FakeAnomalyReports:
    def __init__(self, revisions: FakeRevisionService) -> None:
        self.revisions = revisions
        self.reports = []

    async def inspect(self, revision, review_seconds: int):
        entries = await self.revisions.get_entries(revision.id)
        return RevisionAnomalyReport(
            revision=revision,
            anomalies=tuple(detect_schedule_anomalies(entries, revision.base_audiences)),
            review_seconds=review_seconds,
            detected_at=datetime.now(UTC),
        )

    async def ensure_reported(self, report) -> bool:
        revision = self.revisions.revisions[report.revision.id]
        if revision.anomaly_reported_at is not None:
            return True
        self.reports.append(report)
        revision.anomaly_reported_at = datetime.now(UTC)
        return True


def make_service(values, parsed, *, published=None, published_entries=None,
                 last_hash=None, require_confirmation: bool=False,
                 anomaly_review_seconds: int=600) -> tuple[DetectRevision, FakeRevisionService, FakeNotifier]:
    client = FakeSheetsClient(values)
    rev_service = FakeRevisionService()
    if published is not None:
        rev_service.seed(published, published_entries)
    notifier = FakeNotifier()
    service = DetectRevision(
        SheetSnapshotReader(client, HASHER),
        HASHER,
        FakeParser(parsed),
        FakeSettingsService(require_confirmation, anomaly_review_seconds),
        FakeSheetsService(last_hash),
        rev_service,
        rev_service,
        RevisionTransitions(rev_service),
        TeacherDirectory(FakeKnownTeachers(), AppConfig().grid),
        FakeAnomalyReports(rev_service),
        notifier,
        DetectionConfig(),
        FakeTiming(),
        DetectionState(),
    )
    return service, rev_service, notifier


def grid(*data_rows):
    return [[MARKER], *data_rows]


def test_new_revision_auto_approved() -> None:
    asyncio.run(_test_new_revision_auto_approved())


async def _test_new_revision_auto_approved() -> None:
    values = grid(["row"])
    parsed = ParsedTimetable(entries=[_entry("Математика")])
    service, revs, notifier = make_service(values, parsed)

    rev = await service.execute(FOR_DATE)

    assert rev is not None
    assert rev.status == "approved"
    assert rev.kind == "new"
    assert notifier.approvals == []
    assert await service.execute(FOR_DATE) is None


def test_edit_settles_after_stable_polls() -> None:
    asyncio.run(_test_edit_settles_after_stable_polls())


async def _test_edit_settles_after_stable_polls() -> None:
    values = grid(["changed"])
    content_hash = grid_hash(values)
    published = _revision(
        1, "published", header=normalize_cell(MARKER), content_hash="old"
    )
    parsed = ParsedTimetable(entries=[_entry("Физика")])
    service, revs, notifier = make_service(
        values, parsed, published=published,
        published_entries=[_lesson("Математика")],
    )

    assert await service.execute(FOR_DATE) is None
    settling = next(
        r for r in revs.revisions.values() if r.status == "settling"
    )
    assert settling.id != 1
    assert settling.kind == "edit"
    assert settling.content_hash == content_hash

    assert await service.execute(FOR_DATE) is None
    assert settling.stable_polls == 1
    approved = await service.execute(FOR_DATE)
    assert approved is not None
    assert approved.status == "approved"


def test_refresh_resets_stable_polls() -> None:
    asyncio.run(_test_refresh_resets_stable_polls())


async def _test_refresh_resets_stable_polls() -> None:
    first = grid(["v1"])
    second = grid(["v2"])
    published = _revision(
        1, "published", header=normalize_cell(MARKER), content_hash="old"
    )
    parsed1 = ParsedTimetable(entries=[_entry("Физика")])
    parsed2 = ParsedTimetable(entries=[_entry("Химия")])
    service, revs, _ = make_service(
        first, parsed1, published=published,
        published_entries=[_lesson("Математика")],
    )

    assert await service.execute(FOR_DATE) is None
    assert await service.execute(FOR_DATE) is None
    settling = next(r for r in revs.revisions.values() if r.status == "settling")
    assert settling.stable_polls == 1

    service.sheet_snapshots.sheets_client.values = second
    service.parser.parsed = parsed2
    assert await service.execute(FOR_DATE) is None
    settling = next(r for r in revs.revisions.values() if r.status == "settling")
    assert settling.stable_polls == 0
    assert settling.content_hash == grid_hash(second)


def test_revert_to_published_deletes_candidate() -> None:
    asyncio.run(_test_revert_to_published_deletes_candidate())


async def _test_revert_to_published_deletes_candidate() -> None:
    values = grid(["v1"])
    published = _revision(
        1, "published", header=normalize_cell(MARKER),
        content_hash=grid_hash(values),
    )
    service, revs, _ = make_service(
        grid(["other"]), ParsedTimetable(entries=[_entry("Физика")]),
        published=published, published_entries=[_lesson("Математика")],
    )
    revs.seed(_revision(2, "settling", content_hash="cand"))
    service.sheet_snapshots.sheets_client.values = values

    assert await service.execute(FOR_DATE) is None
    assert all(r.status == "published" for r in revs.revisions.values())


def test_insane_document_skipped() -> None:
    asyncio.run(_test_insane_document_skipped())


async def _test_insane_document_skipped() -> None:
    service, revs, _ = make_service(
        grid(["x"]), ParsedTimetable(entries=[]),
    )
    assert await service.execute(FOR_DATE) is None
    assert revs.revisions == {}
    assert await service.execute(FOR_DATE) is None


def test_require_confirmation_goes_to_pending() -> None:
    asyncio.run(_test_require_confirmation_goes_to_pending())


async def _test_require_confirmation_goes_to_pending() -> None:
    parsed = ParsedTimetable(entries=[_entry("Математика")])
    service, revs, notifier = make_service(
        grid(["row"]), parsed, require_confirmation=True,
    )
    assert await service.execute(FOR_DATE) is None
    rev = next(iter(revs.revisions.values()))
    assert rev.status == "pending_approval"
    assert len(notifier.approvals) == 1


def test_header_text_change_with_same_date_is_edit_not_new() -> None:
    asyncio.run(_test_header_text_change_with_same_date_is_edit_not_new())


async def _test_header_text_change_with_same_date_is_edit_not_new() -> None:
    published = _revision(
        1, "published", header=f"{MARKER} (изм.)", content_hash="old"
    )
    parsed = ParsedTimetable(entries=[_entry("Физика")])
    service, revs, _ = make_service(
        grid(["changed"]), parsed, published=published,
        published_entries=[_lesson("Математика")],
    )

    assert await service.execute(FOR_DATE) is None
    settling = next(r for r in revs.revisions.values() if r.status == "settling")
    assert settling.kind == "edit"
    assert settling.changed_groups == [2124]


def test_unparsable_header_is_reported_once() -> None:
    asyncio.run(_test_unparsable_header_is_reported_once())


async def _test_unparsable_header_is_reported_once() -> None:
    values = [["РАСПИСАНИЕ БЕЗ ДАТЫ"], ["row"]]
    service, _, notifier = make_service(values, ParsedTimetable(entries=[_entry("x")]))
    assert await service.execute(FOR_DATE) is None
    assert await service.execute(FOR_DATE) is None
    assert len(notifier.errors) == 1
    assert "Не распознана дата" in notifier.errors[0][0]
    assert "БЕЗ ДАТЫ" in notifier.errors[0][1]


def test_insane_document_is_reported_once() -> None:
    asyncio.run(_test_insane_document_is_reported_once())


async def _test_insane_document_is_reported_once() -> None:
    service, _, notifier = make_service(grid(["x"]), ParsedTimetable(entries=[]))
    await service.execute(FOR_DATE)
    await service.execute(FOR_DATE)
    assert len(notifier.errors) == 1
    assert "Подозрительный документ" in notifier.errors[0][0]


def _published_with_settling() -> tuple[DetectRevision, FakeRevisionService, FakeNotifier]:
    published = _revision(
        1, "published", header=normalize_cell(MARKER), content_hash=grid_hash(grid(["v1"])),
    )
    service, revs, notifier = make_service(
        grid(["v1"]), ParsedTimetable(entries=[_entry("Математика")]),
        published=published, published_entries=[_lesson("Математика")],
        last_hash=grid_hash(grid(["v1"])),
    )
    revs.seed(_revision(2, "settling", content_hash="cand"))
    return service, revs, notifier


def test_stale_date_hides_published_day() -> None:
    asyncio.run(_test_stale_date_hides_published_day())


async def _test_stale_date_hides_published_day() -> None:
    service, revs, notifier = _published_with_settling()
    stale = [["РАСПИСАНИЕ ЗАНЯТИЙ НА 29.10.2026"], ["v1"]]
    service.sheet_snapshots.sheets_client.values = stale

    assert await service.execute(FOR_DATE) is None
    assert {r.id: r.status for r in revs.revisions.values()} == {1: "hidden"}
    assert service.sheets_service.source.last_hash == grid_hash(stale)
    assert len(notifier.messages) == 1 and "29.10.2026" in notifier.messages[0]

    service.sheet_snapshots.sheets_client.values = [["РАСПИСАНИЕ ЗАНЯТИЙ НА 29.10.2026"], ["v2"]]
    assert await service.execute(FOR_DATE) is None
    assert len(notifier.messages) == 1


def test_unparsable_date_hides_published_day() -> None:
    asyncio.run(_test_unparsable_date_hides_published_day())


async def _test_unparsable_date_hides_published_day() -> None:
    service, revs, _ = _published_with_settling()
    service.sheet_snapshots.sheets_client.values = [["РАСПИСАНИЕ ЗАНЯТИЙ НА ..."], ["v1"]]
    assert await service.execute(FOR_DATE) is None
    assert revs.revisions[1].status == "hidden"


def test_next_week_date_does_not_hide() -> None:
    asyncio.run(_test_next_week_date_does_not_hide())


async def _test_next_week_date_does_not_hide() -> None:
    service, revs, notifier = _published_with_settling()
    service.sheet_snapshots.sheets_client.values = [["РАСПИСАНИЕ ЗАНЯТИЙ НА 12.11.2026"], ["v1"]]
    assert await service.execute(FOR_DATE) is None
    assert revs.revisions[1].status == "published"
    assert 2 in revs.revisions
    assert notifier.messages == []


def test_restored_date_republishes_as_new() -> None:
    asyncio.run(_test_restored_date_republishes_as_new())


async def _test_restored_date_republishes_as_new() -> None:
    service, revs, _ = _published_with_settling()
    service.sheet_snapshots.sheets_client.values = [["РАСПИСАНИЕ ЗАНЯТИЙ НА 29.10.2026"], ["v1"]]
    await service.execute(FOR_DATE)

    service.sheet_snapshots.sheets_client.values = grid(["v1"])
    approved = await service.execute(FOR_DATE)
    assert approved is not None
    assert approved.kind == "new" and approved.status == "approved"
    assert revs.revisions[1].status == "hidden"


def _entries_multi(groups: list[int], subject: str="Математика"):
    return [
        TimetableEntry(group_id=g, date=FOR_DATE, position=1, subject=subject)
        for g in groups
    ]


def _lessons_multi(groups: list[int], subject: str="Математика"):
    return [
        ResolvedLesson(
            group_id=g, date=FOR_DATE, position=1, subgroup=None, ordinal=1,
            slot=1, half=LessonHalf.FULL, start=32400, end=38100, kind=LessonKind.LESSON,
            subject=subject, teacher=None, audience=None, flags=frozenset(),
            source_time=None,
        )
        for g in groups
    ]


GROUPS10 = list(range(2000, 2010))


def test_mass_edit_requires_approval_even_without_confirmation() -> None:
    asyncio.run(_test_mass_edit_requires_approval_even_without_confirmation())


async def _test_mass_edit_requires_approval_even_without_confirmation() -> None:
    values = grid(["mass"])
    published = _revision(
        1, "published", header=normalize_cell(MARKER), content_hash="old"
    )
    parsed = ParsedTimetable(entries=_entries_multi(GROUPS10, "Физика"))
    service, revs, notifier = make_service(
        values, parsed, published=published,
        published_entries=_lessons_multi(GROUPS10),
    )

    assert await service.execute(FOR_DATE) is None
    assert await service.execute(FOR_DATE) is None
    assert await service.execute(FOR_DATE) is None
    settling_or_pending = [
        r for r in revs.revisions.values() if r.id != 1
    ]
    assert settling_or_pending[0].status == "pending_approval"
    assert len(notifier.approvals) == 1


def test_small_edit_auto_approved_despite_ratio() -> None:
    asyncio.run(_test_small_edit_auto_approved_despite_ratio())


async def _test_small_edit_auto_approved_despite_ratio() -> None:
    values = grid(["small"])
    published = _revision(
        1, "published", header=normalize_cell(MARKER), content_hash="old"
    )
    changed = GROUPS10[:2]
    unchanged = GROUPS10[2:]
    parsed = ParsedTimetable(
        entries=_entries_multi(unchanged) + _entries_multi(changed, "Физика")
    )
    service, revs, notifier = make_service(
        values, parsed, published=published,
        published_entries=_lessons_multi(GROUPS10),
    )

    approved = None
    for _ in range(4):
        result = await service.execute(FOR_DATE)
        approved = approved or result
    assert approved is not None
    assert approved.status == "approved"
    assert notifier.approvals == []


def test_kur_only_document_is_reported() -> None:
    asyncio.run(_test_kur_only_document_is_reported())


async def _test_kur_only_document_is_reported() -> None:
    values = grid(["kur"])
    published = _revision(
        1, "published", header=normalize_cell(MARKER), content_hash="old"
    )
    parsed = ParsedTimetable(entries=[
        TimetableEntry(group_id=2124, date=FOR_DATE, position=None, subject="Кураторский час"),
        TimetableEntry(group_id=2125, date=FOR_DATE, position=None, subject="Кураторский час"),
    ])
    service, revs, notifier = make_service(
        values, parsed, published=published,
        published_entries=_lessons_multi([2124, 2125]),
    )
    await service.execute(FOR_DATE)
    await service.execute(FOR_DATE)
    await service.execute(FOR_DATE)

    revision = next(r for r in revs.revisions.values() if r.id != 1)
    assert revision.status == "anomaly_review"
    reports = service.lifecycle.anomaly_reports.reports
    assert len(reports) == 1
    assert any(
        anomaly.kind == "only_curator_hours"
        for anomaly in reports[0].anomalies
    )
    assert not any("ураторск" in title for title, _ in notifier.errors)


def test_mixed_document_no_kur_alert() -> None:
    asyncio.run(_test_mixed_document_no_kur_alert())


async def _test_mixed_document_no_kur_alert() -> None:
    values = grid(["mix"])
    published = _revision(
        1, "published", header=normalize_cell(MARKER), content_hash="old"
    )
    parsed = ParsedTimetable(entries=[
        TimetableEntry(group_id=2124, date=FOR_DATE, position=1, subject="Математика"),
        TimetableEntry(group_id=2124, date=FOR_DATE, position=None, subject="Кураторский час"),
    ])
    service, revs, notifier = make_service(
        values, parsed, published=published,
        published_entries=_lessons_multi([2124], "Физика"),
    )
    await service.execute(FOR_DATE)
    titles = [t for t, _ in notifier.errors]
    assert not any("ураторск" in t for t in titles)
    assert service.lifecycle.anomaly_reports.reports == []


def _overlap_entries(groups=(2124,)) -> list[TimetableEntry]:
    return [
        TimetableEntry(group_id=group, date=FOR_DATE, position=1, subject=subject)
        for group in groups
        for subject in ("Математика", "Физика")
    ]


def test_blocking_anomaly_holds_revision_before_publication() -> None:
    asyncio.run(_test_blocking_anomaly_holds_revision_before_publication())


async def _test_blocking_anomaly_holds_revision_before_publication() -> None:
    values = grid(["overlap"])
    published = _revision(
        1, "published", header=normalize_cell(MARKER), content_hash="old"
    )
    service, revs, _ = make_service(
        values,
        ParsedTimetable(entries=_overlap_entries()),
        published=published,
        published_entries=[_lesson("История")],
    )

    assert await service.execute(FOR_DATE) is None
    assert await service.execute(FOR_DATE) is None
    assert await service.execute(FOR_DATE) is None

    revision = next(r for r in revs.revisions.values() if r.id != 1)
    assert revision.status == "anomaly_review"
    assert revision.anomaly_reported_at is not None
    reports = service.lifecycle.anomaly_reports.reports
    assert len(reports) == 1
    assert reports[0].has_blocking_anomalies

    assert await service.execute(FOR_DATE) is None
    assert len(service.lifecycle.anomaly_reports.reports) == 1
    assert revision.status == "anomaly_review"


def test_anomaly_review_continues_after_window_elapsed() -> None:
    asyncio.run(_test_anomaly_review_continues_after_window_elapsed())


async def _test_anomaly_review_continues_after_window_elapsed() -> None:
    values = grid(["overlap"])
    published = _revision(
        1, "published", header=normalize_cell(MARKER), content_hash="old"
    )
    service, revs, _ = make_service(
        values,
        ParsedTimetable(entries=_overlap_entries()),
        published=published,
        published_entries=[_lesson("История")],
    )
    for _ in range(3):
        await service.execute(FOR_DATE)
    revision = next(r for r in revs.revisions.values() if r.id != 1)
    revision.settled_at = datetime.now(UTC) - timedelta(seconds=601)

    approved = await service.execute(FOR_DATE)

    assert approved is not None
    assert approved.status == "approved"


def test_sheet_correction_resets_anomaly_review_to_settling() -> None:
    asyncio.run(_test_sheet_correction_resets_anomaly_review_to_settling())


async def _test_sheet_correction_resets_anomaly_review_to_settling() -> None:
    first = grid(["overlap"])
    fixed = grid(["fixed"])
    published = _revision(
        1, "published", header=normalize_cell(MARKER), content_hash="old"
    )
    service, revs, _ = make_service(
        first,
        ParsedTimetable(entries=_overlap_entries()),
        published=published,
        published_entries=[_lesson("История")],
    )
    for _ in range(3):
        await service.execute(FOR_DATE)
    revision = next(r for r in revs.revisions.values() if r.id != 1)
    assert revision.status == "anomaly_review"

    service.sheet_snapshots.sheets_client.values = fixed
    service.parser.parsed = ParsedTimetable(entries=[
        TimetableEntry(group_id=2124, date=FOR_DATE, position=1, subject="Математика"),
        TimetableEntry(group_id=2124, date=FOR_DATE, position=2, subject="Физика"),
    ])
    assert await service.execute(FOR_DATE) is None
    revision = revs.revisions[revision.id]
    assert revision.status == "settling"
    assert revision.anomaly_reported_at is None
    assert revision.settled_at is None

    assert await service.execute(FOR_DATE) is None
    approved = await service.execute(FOR_DATE)
    assert approved is not None
    assert approved.status == "approved"
    assert len(service.lifecycle.anomaly_reports.reports) == 1


def test_zero_review_seconds_disables_anomaly_hold() -> None:
    asyncio.run(_test_zero_review_seconds_disables_anomaly_hold())


async def _test_zero_review_seconds_disables_anomaly_hold() -> None:
    values = grid(["overlap"])
    published = _revision(
        1, "published", header=normalize_cell(MARKER), content_hash="old"
    )
    service, revs, _ = make_service(
        values,
        ParsedTimetable(entries=_overlap_entries()),
        published=published,
        published_entries=[_lesson("История")],
        anomaly_review_seconds=0,
    )

    approved = None
    for _ in range(3):
        approved = await service.execute(FOR_DATE) or approved

    assert approved is not None
    assert approved.status == "approved"
    assert service.lifecycle.anomaly_reports.reports == []


def test_manual_confirmation_is_requested_only_after_anomaly_window() -> None:
    asyncio.run(_test_manual_confirmation_is_requested_only_after_anomaly_window())


async def _test_manual_confirmation_is_requested_only_after_anomaly_window() -> None:
    values = grid(["overlap"])
    published = _revision(
        1, "published", header=normalize_cell(MARKER), content_hash="old"
    )
    service, revs, notifier = make_service(
        values,
        ParsedTimetable(entries=_overlap_entries()),
        published=published,
        published_entries=[_lesson("История")],
        require_confirmation=True,
    )
    for _ in range(3):
        await service.execute(FOR_DATE)
    revision = next(r for r in revs.revisions.values() if r.id != 1)
    assert revision.status == "anomaly_review"
    assert notifier.approvals == []

    revision.settled_at = datetime.now(UTC) - timedelta(seconds=601)
    assert await service.execute(FOR_DATE) is None

    assert revision.status == "pending_approval"
    assert len(notifier.approvals) == 1
