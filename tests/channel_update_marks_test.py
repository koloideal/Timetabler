import asyncio
import json
from datetime import UTC, date, datetime
from typing import cast
from zoneinfo import ZoneInfo

from aiogram.types import InputRichBlockDetails

from timetabler.application.ports.repositories import RevisionReadRepository, StudyGroupRepository
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.domain.revisions import Revision
from timetabler.domain.schedule import DaySchedule, LessonHalf, LessonKind, ResolvedLesson
from timetabler.domain.timing import LessonTimingResolver
from timetabler.presentation.messages.config import MessagesConfig
from timetabler.presentation.messages.day_schedule import channel_blocks

FOR_DATE = date(2026, 12, 18)


def _lesson(group_id: int = 2124, subject: str = "Математика") -> ResolvedLesson:
    return ResolvedLesson(
        group_id=group_id, date=FOR_DATE, position=1, subgroup=None, ordinal=1,
        slot=1, half=LessonHalf.FULL, start=32400, end=38100, kind=LessonKind.LESSON,
        subject=subject, teacher=None, audience=None, flags=frozenset(), source_time=None,
    )


def _day(updated_groups: frozenset[int] = frozenset()) -> DaySchedule:
    lessons = [_lesson(2124), _lesson(3125, "Физика")]
    return DaySchedule(
        by_group={2124: [lessons[0]], 3125: [lessons[1]]},
        audiences={},
        group_aliases={2124: None, 3125: None},
        split=set(),
        updated_groups=updated_groups,
    )


def _summaries(blocks) -> list[str]:
    out = []
    for block in blocks:
        if isinstance(block, InputRichBlockDetails):
            out.append(json.dumps(block.summary, ensure_ascii=False, default=str) if not isinstance(block.summary, str) else block.summary)
    return out


def test_updated_group_is_marked_in_channel_summary() -> None:
    blocks = channel_blocks(
        _day(updated_groups=frozenset({2124})), FOR_DATE, MessagesConfig(update_timezone="Europe/Minsk")
    )

    summaries = _summaries(blocks)
    assert any("2124" in summary and "🔄" in summary for summary in summaries)
    assert not any("3125" in summary and "🔄" in summary for summary in summaries)


def test_new_revision_day_has_no_update_marks() -> None:
    blocks = channel_blocks(_day(), FOR_DATE, MessagesConfig(update_timezone="Europe/Minsk"))

    assert all("🔄" not in summary for summary in _summaries(blocks))


class _FakeRevisions:
    def __init__(self, entries: list[ResolvedLesson]) -> None:
        self.entries = entries

    async def get_entries(self, revision_id: int):
        return self.entries


class _FakeStudyGroups:
    async def get_all(self):
        return []


def _revision(kind: str, changed_groups: list[int]) -> Revision:
    return Revision(
        id=1, for_date=FOR_DATE, weekday=FOR_DATE.weekday(), header=None,
        content_hash="h", group_hashes={}, base_audiences={}, kind=kind,
        changed_groups=changed_groups, diff={}, parent_revision_id=None,
        status="published", stable_polls=0, detected_at=datetime.now(UTC),
        settled_at=None, published_at=None,
    )


def _catalog(entries: list[ResolvedLesson]) -> ScheduleCatalog:
    return ScheduleCatalog(
        cast(RevisionReadRepository, _FakeRevisions(entries)),
        cast(StudyGroupRepository, _FakeStudyGroups()),
        cast(LessonTimingResolver, None),
        ZoneInfo("Europe/Minsk"),
        7,
    )


def test_revision_schedule_populates_updated_groups_for_edit() -> None:
    catalog = _catalog([_lesson(2124), _lesson(3125, "Физика")])

    day = asyncio.run(catalog.revision_schedule(_revision("edit", [2124])))

    assert day.updated_groups == frozenset({2124})


def test_revision_schedule_has_no_updated_groups_for_new() -> None:
    catalog = _catalog([_lesson(2124), _lesson(3125, "Физика")])

    day = asyncio.run(catalog.revision_schedule(_revision("new", [2124, 3125])))

    assert day.updated_groups == frozenset()
