from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from timetabler.domain.schedule import LessonFlag, LessonKind, ResolvedLesson


class ScheduleAnomalyKind(StrEnum):
    GROUP_TIME_OVERLAP = "group_time_overlap"
    TEACHER_DOUBLE_BOOKED = "teacher_double_booked"
    ROOM_DOUBLE_BOOKED = "room_double_booked"
    INVALID_TIME_RANGE = "invalid_time_range"
    DUPLICATE_LESSON = "duplicate_lesson"
    NO_SLOT = "no_slot"
    OFF_GRID_TIME = "off_grid_time"
    SHIFTED_SLOT = "shifted_slot"
    ONLY_CURATOR_HOURS = "only_curator_hours"

    @property
    def severity(self) -> "ScheduleAnomalySeverity":
        if self in {
            ScheduleAnomalyKind.GROUP_TIME_OVERLAP,
            ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED,
            ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED,
            ScheduleAnomalyKind.INVALID_TIME_RANGE,
        }:
            return ScheduleAnomalySeverity.CRITICAL
        if self in {
            ScheduleAnomalyKind.DUPLICATE_LESSON,
            ScheduleAnomalyKind.NO_SLOT,
            ScheduleAnomalyKind.ONLY_CURATOR_HOURS,
        }:
            return ScheduleAnomalySeverity.WARNING
        return ScheduleAnomalySeverity.INFO

    @property
    def blocks_review(self) -> bool:
        return self.severity in {
            ScheduleAnomalySeverity.CRITICAL,
            ScheduleAnomalySeverity.WARNING,
        }


class ScheduleAnomalySeverity(StrEnum):
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True)
class ScheduleAnomaly:
    kind: ScheduleAnomalyKind
    lessons: tuple[ResolvedLesson, ...]
    groups: tuple[int, ...]
    teachers: tuple[str, ...] = ()
    audiences: tuple[str, ...] = ()
    start: int | None = None
    end: int | None = None

    @property
    def severity(self) -> ScheduleAnomalySeverity:
        return self.kind.severity

    @property
    def blocks_review(self) -> bool:
        return self.kind.blocks_review


def _norm(value: str | None) -> str:
    return " ".join((value or "").lower().split())


def _overlap(a: ResolvedLesson, b: ResolvedLesson) -> bool:
    if a.start is None or a.end is None or b.start is None or b.end is None:
        return False
    return a.start < b.end and b.start < a.end


def _same_attendance(a: ResolvedLesson, b: ResolvedLesson) -> bool:
    if a.group_id != b.group_id:
        return False
    if a.subgroup is not None and b.subgroup is not None and a.subgroup != b.subgroup:
        return False
    return True


def _audience(lesson: ResolvedLesson, base_audiences: Mapping[int, str]) -> str | None:
    if lesson.kind == LessonKind.PE:
        return lesson.audience
    return lesson.audience or base_audiences.get(lesson.group_id)


def _joint_session(
    a: ResolvedLesson, b: ResolvedLesson, base_audiences: Mapping[int, str]
) -> bool:
    first_audience = _audience(a, base_audiences)
    second_audience = _audience(b, base_audiences)
    same_audience = _norm(first_audience) == _norm(second_audience)
    split_copy = bool(
        a.group_id == b.group_id
        and a.subgroup is not None
        and b.subgroup is not None
        and a.subgroup != b.subgroup
        and a.position == b.position
        and a.start == b.start
        and a.end == b.end
        and same_audience
    )
    return bool(
        _norm(a.subject) == _norm(b.subject)
        and _norm(a.teacher)
        and _norm(a.teacher) == _norm(b.teacher)
        and (
            split_copy
            or (first_audience and same_audience)
        )
    )


def _sorted_pair(a: ResolvedLesson, b: ResolvedLesson) -> tuple[ResolvedLesson, ResolvedLesson]:
    first = (a.group_id, a.position or 0, a.slot or 0, a.subgroup or 0, a.subject)
    second = (b.group_id, b.position or 0, b.slot or 0, b.subgroup or 0, b.subject)
    return (a, b) if first <= second else (b, a)


def _groups(lessons: Sequence[ResolvedLesson]) -> tuple[int, ...]:
    return tuple(sorted({lesson.group_id for lesson in lessons}))


def _lesson_identity(lesson: ResolvedLesson) -> tuple[object, ...]:
    return (
        lesson.group_id,
        lesson.position if lesson.position is not None else -1,
        _norm(lesson.subject),
        _norm(lesson.teacher),
        _norm(lesson.audience),
        lesson.start if lesson.start is not None else -1,
        lesson.end if lesson.end is not None else -1,
    )


def _dedupe_anomalies(anomalies: list[ScheduleAnomaly]) -> list[ScheduleAnomaly]:
    deduped: dict[tuple[object, ...], ScheduleAnomaly] = {}
    for anomaly in anomalies:
        identity = tuple(sorted(_lesson_identity(lesson) for lesson in anomaly.lessons))
        key = (anomaly.kind.value, identity)
        if key not in deduped:
            deduped[key] = anomaly
    return list(deduped.values())


def detect_schedule_anomalies(
    lessons: Sequence[ResolvedLesson],
    base_audiences: Mapping[int, str],
) -> list[ScheduleAnomaly]:
    anomalies: list[ScheduleAnomaly] = []
    ordered = sorted(
        lessons,
        key=lambda lesson: (
            lesson.group_id,
            lesson.position or 0,
            lesson.slot or 0,
            lesson.subgroup or 0,
            lesson.subject,
        ),
    )
    for index, first in enumerate(ordered):
        for second in ordered[index + 1:]:
            if not _overlap(first, second):
                continue
            pair = _sorted_pair(first, second)
            start = max(first.start or 0, second.start or 0)
            end = min(first.end or 0, second.end or 0)
            if _same_attendance(first, second):
                anomalies.append(ScheduleAnomaly(
                    kind=ScheduleAnomalyKind.GROUP_TIME_OVERLAP,
                    lessons=pair,
                    groups=_groups(pair),
                    start=start,
                    end=end,
                ))
            first_teacher = _norm(first.teacher)
            second_teacher = _norm(second.teacher)
            if (
                first_teacher
                and first_teacher == second_teacher
                and not _joint_session(first, second, base_audiences)
            ):
                anomalies.append(ScheduleAnomaly(
                    kind=ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED,
                    lessons=pair,
                    groups=_groups(pair),
                    teachers=(first.teacher or "",),
                    start=start,
                    end=end,
                ))
            first_audience = _audience(first, base_audiences)
            second_audience = _audience(second, base_audiences)
            if (
                first.group_id != second.group_id
                and first_audience
                and _norm(first_audience) == _norm(second_audience)
                and not _joint_session(first, second, base_audiences)
            ):
                anomalies.append(ScheduleAnomaly(
                    kind=ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED,
                    lessons=pair,
                    groups=_groups(pair),
                    audiences=(first_audience,),
                    start=start,
                    end=end,
                ))
    seen_lessons: dict[tuple[object, ...], ResolvedLesson] = {}
    for lesson in ordered:
        if lesson.start is not None and lesson.end is not None and lesson.end <= lesson.start:
            anomalies.append(ScheduleAnomaly(
                kind=ScheduleAnomalyKind.INVALID_TIME_RANGE,
                lessons=(lesson,),
                groups=(lesson.group_id,),
                teachers=(lesson.teacher,) if lesson.teacher else (),
                audiences=(lesson.audience,) if lesson.audience else (),
                start=lesson.start,
                end=lesson.end,
            ))
        key = (
            lesson.group_id,
            lesson.subgroup,
            lesson.position,
            lesson.slot,
            lesson.start,
            lesson.end,
            _norm(lesson.subject),
            _norm(lesson.teacher),
            _norm(lesson.audience),
        )
        previous = seen_lessons.get(key)
        if previous is not None:
            pair = _sorted_pair(previous, lesson)
            anomalies.append(ScheduleAnomaly(
                kind=ScheduleAnomalyKind.DUPLICATE_LESSON,
                lessons=pair,
                groups=_groups(pair),
                teachers=(lesson.teacher,) if lesson.teacher else (),
                audiences=(lesson.audience,) if lesson.audience else (),
                start=lesson.start,
                end=lesson.end,
            ))
        else:
            seen_lessons[key] = lesson
        if LessonFlag.NO_SLOT in lesson.flags and lesson.position is not None:
            anomalies.append(ScheduleAnomaly(
                kind=ScheduleAnomalyKind.NO_SLOT,
                lessons=(lesson,),
                groups=(lesson.group_id,),
                teachers=(lesson.teacher,) if lesson.teacher else (),
                audiences=(lesson.audience,) if lesson.audience else (),
                start=lesson.start,
                end=lesson.end,
            ))
        if LessonFlag.OFF_GRID in lesson.flags:
            anomalies.append(ScheduleAnomaly(
                kind=ScheduleAnomalyKind.OFF_GRID_TIME,
                lessons=(lesson,),
                groups=(lesson.group_id,),
                teachers=(lesson.teacher,) if lesson.teacher else (),
                audiences=(lesson.audience,) if lesson.audience else (),
                start=lesson.start,
                end=lesson.end,
            ))
        if LessonFlag.SHIFTED in lesson.flags:
            anomalies.append(ScheduleAnomaly(
                kind=ScheduleAnomalyKind.SHIFTED_SLOT,
                lessons=(lesson,),
                groups=(lesson.group_id,),
                teachers=(lesson.teacher,) if lesson.teacher else (),
                audiences=(lesson.audience,) if lesson.audience else (),
                start=lesson.start,
                end=lesson.end,
            ))
    if ordered and all(lesson.kind == LessonKind.KUR for lesson in ordered):
        anomalies.append(ScheduleAnomaly(
            kind=ScheduleAnomalyKind.ONLY_CURATOR_HOURS,
            lessons=tuple(ordered),
            groups=_groups(ordered),
        ))
    return sorted(
        _dedupe_anomalies(anomalies),
        key=lambda anomaly: (
            anomaly.kind.value,
            anomaly.groups,
            anomaly.teachers,
            anomaly.audiences,
            anomaly.start or 0,
            anomaly.end or 0,
            tuple(lesson.subject for lesson in anomaly.lessons),
        ),
    )
