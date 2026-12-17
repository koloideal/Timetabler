from datetime import date

from timetabler.domain.schedule import LessonHalf, LessonKind, LessonFlag, ResolvedLesson
from timetabler.domain.schedule_anomalies import (
    ScheduleAnomalyKind,
    ScheduleAnomalySeverity,
    detect_schedule_anomalies,
)

DAY = date(2026, 11, 5)


def lesson(
    group_id: int = 2124,
    *,
    subject: str = "Математика",
    teacher: str | None = None,
    audience: str | None = None,
    subgroup: int | None = None,
    position: int = 1,
    slot: int | None = 1,
    start: int | None = 32400,
    end: int | None = 38100,
    kind: LessonKind = LessonKind.LESSON,
    flags: frozenset[LessonFlag] = frozenset(),
) -> ResolvedLesson:
    return ResolvedLesson(
        group_id=group_id,
        date=DAY,
        position=position,
        subgroup=subgroup,
        ordinal=position,
        slot=slot,
        half=LessonHalf.FULL,
        start=start,
        end=end,
        kind=kind,
        subject=subject,
        teacher=teacher,
        audience=audience,
        flags=flags,
        source_time=None,
    )


def kinds(lessons: list[ResolvedLesson], audiences=None) -> list[ScheduleAnomalyKind]:
    return [a.kind for a in detect_schedule_anomalies(lessons, audiences or {})]


def test_same_group_overlap_is_critical() -> None:
    anomalies = detect_schedule_anomalies([
        lesson(subject="Математика"),
        lesson(subject="Физика", position=2),
    ], {})

    overlap = next(a for a in anomalies if a.kind == ScheduleAnomalyKind.GROUP_TIME_OVERLAP)
    assert overlap.severity == ScheduleAnomalySeverity.CRITICAL
    assert overlap.blocks_review is True
    assert overlap.groups == (2124,)


def test_distinct_subgroups_may_have_parallel_lessons() -> None:
    result = kinds([
        lesson(subject="Математика", subgroup=1),
        lesson(subject="Физика", subgroup=2, position=2),
    ])

    assert ScheduleAnomalyKind.GROUP_TIME_OVERLAP not in result


def test_teacher_cannot_be_in_two_places_at_once() -> None:
    anomalies = detect_schedule_anomalies([
        lesson(group_id=2124, teacher="Иванов И.И.", audience="101"),
        lesson(group_id=3125, subject="Физика", teacher="иванов и.и.", audience="102"),
    ], {})

    assert any(a.kind == ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED for a in anomalies)


def test_joint_multigroup_lesson_is_not_double_booking() -> None:
    result = kinds([
        lesson(group_id=2124, teacher="Иванов И.И.", audience="101"),
        lesson(group_id=3125, teacher="Иванов И.И.", audience="101"),
    ])

    assert ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED not in result
    assert ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED not in result


def test_room_cannot_host_two_groups_at_once() -> None:
    anomalies = detect_schedule_anomalies([
        lesson(group_id=2124, audience="101"),
        lesson(group_id=3125, subject="Физика", audience=" 101 ", teacher="Петров П.П."),
    ], {})

    assert any(a.kind == ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED for a in anomalies)


def test_base_audience_participates_in_room_detection() -> None:
    anomalies = detect_schedule_anomalies([
        lesson(group_id=2124),
        lesson(group_id=3125, subject="Физика", audience="35"),
    ], {2124: "35"})

    assert any(a.kind == ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED for a in anomalies)


def test_invalid_time_range_is_critical() -> None:
    anomalies = detect_schedule_anomalies([
        lesson(start=38100, end=32400),
    ], {})

    invalid = next(a for a in anomalies if a.kind == ScheduleAnomalyKind.INVALID_TIME_RANGE)
    assert invalid.severity == ScheduleAnomalySeverity.CRITICAL


def test_no_slot_is_warning_and_shifted_is_informational() -> None:
    anomalies = detect_schedule_anomalies([
        lesson(flags=frozenset({LessonFlag.NO_SLOT}), start=None, end=None),
        lesson(subject="Физика", flags=frozenset({LessonFlag.SHIFTED}), position=2),
    ], {})

    no_slot = next(a for a in anomalies if a.kind == ScheduleAnomalyKind.NO_SLOT)
    shifted = next(a for a in anomalies if a.kind == ScheduleAnomalyKind.SHIFTED_SLOT)
    assert no_slot.blocks_review is True
    assert shifted.blocks_review is False


def test_only_curator_hours_is_warning() -> None:
    anomalies = detect_schedule_anomalies([
        lesson(subject="Кураторский час", kind=LessonKind.KUR),
        lesson(group_id=3125, subject="Кураторский час", kind=LessonKind.KUR),
    ], {})

    curator = next(a for a in anomalies if a.kind == ScheduleAnomalyKind.ONLY_CURATOR_HOURS)
    assert curator.blocks_review is True
    assert curator.groups == (2124, 3125)


def test_duplicate_lesson_is_warning() -> None:
    first = lesson(subject="Математика", teacher="Иванов И.И.", audience="101")
    second = lesson(subject="Математика", teacher="Иванов И.И.", audience="101")
    anomalies = detect_schedule_anomalies([first, second], {})

    assert any(a.kind == ScheduleAnomalyKind.DUPLICATE_LESSON for a in anomalies)


def test_split_copies_of_same_whole_group_lesson_are_not_teacher_conflict() -> None:
    result = kinds([
        lesson(subject="Защита населения", teacher="Трус Е.А.", subgroup=1),
        lesson(subject="Защита населения", teacher="Трус Е.А.", subgroup=2),
    ])

    assert ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED not in result


def test_parallel_subgroup_lessons_without_joint_copy_still_conflict_teacher() -> None:
    result = kinds([
        lesson(subject="Математика", teacher="Иванов И.И.", subgroup=1, position=1),
        lesson(subject="Физика", teacher="Иванов И.И.", subgroup=2, position=2),
    ])

    assert ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED in result


def test_positionless_no_slot_rows_are_not_blocking_anomalies() -> None:
    result = kinds([
        lesson(
            subject="Кураторский час",
            kind=LessonKind.KUR,
            position=None,
            slot=None,
            start=None,
            end=None,
            flags=frozenset({LessonFlag.NO_SLOT}),
        )
    ])

    assert ScheduleAnomalyKind.NO_SLOT not in result


def test_pe_does_not_inherit_base_audience_for_room_conflicts() -> None:
    result = kinds([
        lesson(group_id=3126, subject="Физическая культура", kind=LessonKind.PE),
        lesson(group_id=4124, subject="Бухгалтерский учет", audience="23"),
    ], {3126: "23"})

    assert ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED not in result


def test_split_copies_produce_one_room_conflict_not_duplicates() -> None:
    anomalies = detect_schedule_anomalies([
        lesson(group_id=4124, subject="Бухгалтерский учет", audience="23", subgroup=1),
        lesson(group_id=4124, subject="Бухгалтерский учет", audience="23", subgroup=2),
        lesson(group_id=3126, subject="Математика", audience="23"),
    ], {})

    room_conflicts = [
        anomaly for anomaly in anomalies
        if anomaly.kind == ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED
    ]
    assert len(room_conflicts) == 1
