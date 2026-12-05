from datetime import date, time

from timetabler.domain.revision_diff import compute_diff
from timetabler.domain.schedule import LessonHalf, LessonKind, ResolvedLesson, ResolvedTimetable
from timetabler.presentation.messages.diff import render_diff_line

D = date(2026, 11, 10)


def _lesson(
    group: int=2124, position: int=1, subgroup=None, subject: str="Математика",
    teacher: str="Иванов", audience: str="204", start: int=32400, end: int=38100,
    source_time=None,
) -> ResolvedLesson:
    return ResolvedLesson(
        group_id=group, date=D, position=position, subgroup=subgroup,
        ordinal=position, slot=position, half=LessonHalf.FULL, start=start, end=end,
        kind=LessonKind.LESSON, subject=subject, teacher=teacher, audience=audience,
        flags=frozenset(), source_time=source_time,
    )


def _diff(old: list[ResolvedLesson], new: list[ResolvedLesson], old_aud=None, new_aud=None):
    parsed = ResolvedTimetable(
        source_entries=[], lessons=new, base_audiences=new_aud or {}
    )
    return compute_diff(old, old_aud or {}, parsed)


def test_timing_only_difference_is_not_a_change() -> None:
    old = [_lesson(start=32400, end=35100)]
    new = [_lesson(start=32400, end=38100)]
    assert _diff(old, new) == ([], {})


def test_identical_subgroups_equal_whole_group_lesson() -> None:
    old = [_lesson(subgroup=None)]
    new = [_lesson(subgroup=1), _lesson(subgroup=2)]
    assert _diff(old, new) == ([], {})
    assert _diff(new, old) == ([], {})


def test_only_really_changed_group_is_reported() -> None:
    old = [_lesson(group=2124), _lesson(group=3125, teacher="Петров")]
    new = [_lesson(group=2124, start=1, end=2), _lesson(group=3125, teacher="Сидоров")]
    changed, diff = _diff(old, new)
    assert changed == [3125]
    assert [render_diff_line(l) for l in diff[3125]] == [
        ("п.1", "Петров", "Сидоров")
    ]


def test_changes_in_one_lesson_are_a_single_row() -> None:
    old = [_lesson(subject="Математика", audience="204")]
    new = [_lesson(subject="Физика", audience="305")]
    _, diff = _diff(old, new)
    assert len(diff[2124]) == 1
    row = diff[2124][0]
    assert render_diff_line(row) == ("п.1", "Математика · ауд. 204", "Физика · ауд. 305")


def test_explicit_source_time_change_is_reported() -> None:
    old = [_lesson(source_time=time(9, 0))]
    new = [_lesson(source_time=time(9, 30))]
    changed, diff = _diff(old, new)
    assert changed == [2124]
    assert render_diff_line(diff[2124][0]) == ("п.1", "09:00", "09:30")


def test_whitespace_noise_is_not_a_change() -> None:
    old = [_lesson(subject="История  Беларуси")]
    new = [_lesson(subject="История Беларуси")]
    assert _diff(old, new) == ([], {})


def test_structural_diff_survives_db_serialization() -> None:
    from timetabler.infrastructure.database.dao.revisions_dao import _deserialize_diff, _serialize_diff

    old = [_lesson(subject="Математика", audience="204")]
    new = [_lesson(subject="Физика", audience="305", source_time=time(9, 30))]
    _, diff = _diff(old, new)

    assert _deserialize_diff(_serialize_diff(diff)) == diff


def test_deserialize_diff_reads_legacy_bare_format() -> None:
    from timetabler.infrastructure.database.dao.revisions_dao import _deserialize_diff

    bare = {
        "1125": [
            {
                "type": "group",
                "old_count": None,
                "new_count": 3,
            }
        ]
    }
    result = _deserialize_diff(bare)
    assert 1125 in result
    assert len(result[1125]) == 1


def test_serialize_diff_writes_versioned_envelope() -> None:
    from timetabler.infrastructure.database.dao.revisions_dao import _serialize_diff

    old = [_lesson(subject="Математика")]
    new = [_lesson(subject="Физика")]
    _, diff = _diff(old, new)
    serialized = _serialize_diff(diff)
    assert serialized["v"] == 1
    assert "groups" in serialized
