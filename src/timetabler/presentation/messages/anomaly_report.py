from collections.abc import Iterable
from zoneinfo import ZoneInfo

from aiogram.types import (
    InputRichBlockDetails,
    InputRichBlockDivider,
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichBlockUnion,
    RichTextBold,
    RichTextItalic,
    RichTextUnion,
)

from timetabler.application.models import RevisionAnomalyReport
from timetabler.domain.revisions import Revision, RevisionKind
from timetabler.domain.schedule import ResolvedLesson
from timetabler.domain.schedule_anomalies import (
    ScheduleAnomaly,
    ScheduleAnomalyKind,
    ScheduleAnomalySeverity,
)
from timetabler.presentation.messages.config import MessagesConfig
from timetabler.presentation.messages.formatting import format_range, humanize_seconds


def _kind_copy(kind: ScheduleAnomalyKind) -> tuple[str, str]:
    if kind == ScheduleAnomalyKind.GROUP_TIME_OVERLAP:
        return "🔴", "Пересечения у групп"
    if kind == ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED:
        return "🔴", "Преподаватели в двух местах"
    if kind == ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED:
        return "🔴", "Аудитории заняты дважды"
    if kind == ScheduleAnomalyKind.INVALID_TIME_RANGE:
        return "🔴", "Невалидное время"
    if kind == ScheduleAnomalyKind.DUPLICATE_LESSON:
        return "🟡", "Дубли занятий"
    if kind == ScheduleAnomalyKind.NO_SLOT:
        return "🟡", "Занятия без слота"
    if kind == ScheduleAnomalyKind.OFF_GRID_TIME:
        return "⚪", "Время вне сетки"
    if kind == ScheduleAnomalyKind.SHIFTED_SLOT:
        return "⚪", "Смещённые пары"
    return "🟡", "Только кураторские часы"


def _clean(value: str | None) -> str:
    return " ".join((value or "").split())


def _groups_text(groups: Iterable[int]) -> str:
    return ", ".join(str(group) for group in groups)


def _time_text(anomaly: ScheduleAnomaly) -> str:
    return format_range(anomaly.start, anomaly.end)


def _lesson_line(
    lesson: ResolvedLesson,
    *,
    show_group: bool,
    show_position: bool = True,
    show_teacher: bool = True,
    shared_audience: str | None = None,
) -> str:
    prefix: list[str] = []
    if show_group:
        prefix.append(str(lesson.group_id))
    if show_position and lesson.position is not None:
        prefix.append(f"№{lesson.position}")
    if lesson.subgroup is not None:
        prefix.append(f"{lesson.subgroup} пг")
    head = " · ".join(prefix)
    if head:
        head += " · "
    details = []
    if show_teacher and lesson.teacher:
        details.append(_clean(lesson.teacher))
    if shared_audience is not None:
        if lesson.audience is None:
            details.append(f"ауд. {_clean(shared_audience)} (базовая)")
        elif _clean(lesson.audience) != _clean(shared_audience):
            details.append(f"ауд. {_clean(lesson.audience)}")
    elif lesson.audience:
        details.append(f"ауд. {_clean(lesson.audience)}")
    suffix = f" — {', '.join(details)}" if details else ""
    return f"• {head}«{_clean(lesson.subject)}»{suffix}"


def _lesson_lines(anomaly: ScheduleAnomaly) -> str:
    kind = anomaly.kind
    shared_audience = (
        anomaly.audiences[0]
        if kind == ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED and anomaly.audiences
        else None
    )
    multi_group = len(anomaly.groups) > 1 or kind in {
        ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED,
        ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED,
    }
    single_lesson = kind in {
        ScheduleAnomalyKind.SHIFTED_SLOT,
        ScheduleAnomalyKind.NO_SLOT,
        ScheduleAnomalyKind.OFF_GRID_TIME,
        ScheduleAnomalyKind.INVALID_TIME_RANGE,
    }
    lines = [
        _lesson_line(
            lesson,
            show_group=multi_group,
            show_position=not single_lesson,
            show_teacher=kind != ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED,
            shared_audience=shared_audience,
        )
        for lesson in anomaly.lessons[:4]
    ]
    hidden = len(anomaly.lessons) - 4
    if hidden > 0:
        lines.append(f"… и ещё {hidden}")
    return "\n".join(lines)


def _headline(anomaly: ScheduleAnomaly) -> str:
    time_text = _time_text(anomaly)
    if anomaly.kind == ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED:
        teacher = anomaly.teachers[0] if anomaly.teachers else "—"
        return f"👤 {teacher} · {time_text}"
    if anomaly.kind == ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED:
        audience = anomaly.audiences[0] if anomaly.audiences else "—"
        return f"🚪 ауд. {audience} · {time_text}"
    if anomaly.kind == ScheduleAnomalyKind.NO_SLOT:
        lesson = anomaly.lessons[0]
        position = f"№{lesson.position}" if lesson.position is not None else "без номера"
        return f"🎓 {lesson.group_id} · {position}"
    if anomaly.kind == ScheduleAnomalyKind.SHIFTED_SLOT:
        lesson = anomaly.lessons[0]
        position_number = lesson.position if lesson.position is not None else "—"
        slot = lesson.slot if lesson.slot is not None else "—"
        return f"🎓 {lesson.group_id} · №{position_number} → слот {slot}"
    if anomaly.kind == ScheduleAnomalyKind.ONLY_CURATOR_HOURS:
        return f"🎓 группы {_groups_text(anomaly.groups)}"
    return f"🎓 {_groups_text(anomaly.groups)} · {time_text}"


def _anomaly_card(anomaly: ScheduleAnomaly) -> InputRichBlockParagraph:
    if anomaly.kind == ScheduleAnomalyKind.ONLY_CURATOR_HOURS:
        body = (
            f"\n• групп затронуто: {len(anomaly.groups)}"
            "\n• обычных занятий в документе нет"
        )
    else:
        body = "\n" + _lesson_lines(anomaly)
    text: list[RichTextUnion] = [
        RichTextBold(text=_headline(anomaly)),
        body,
    ]
    return InputRichBlockParagraph(text=text)


def _kind_order(kind: ScheduleAnomalyKind) -> int:
    order = [
        ScheduleAnomalyKind.GROUP_TIME_OVERLAP,
        ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED,
        ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED,
        ScheduleAnomalyKind.INVALID_TIME_RANGE,
        ScheduleAnomalyKind.DUPLICATE_LESSON,
        ScheduleAnomalyKind.NO_SLOT,
        ScheduleAnomalyKind.ONLY_CURATOR_HOURS,
        ScheduleAnomalyKind.OFF_GRID_TIME,
        ScheduleAnomalyKind.SHIFTED_SLOT,
    ]
    return order.index(kind)


def _kind_details(
    anomaly_kind: ScheduleAnomalyKind,
    anomalies: list[ScheduleAnomaly],
    *,
    is_open: bool,
) -> InputRichBlockDetails:
    default_icon, title = _kind_copy(anomaly_kind)
    if any(anomaly.severity == ScheduleAnomalySeverity.CRITICAL for anomaly in anomalies):
        icon = "🔴"
    elif all(anomaly.severity == ScheduleAnomalySeverity.WARNING for anomaly in anomalies):
        icon = "🟡"
    else:
        icon = default_icon
    max_cards = 5
    blocks: list[InputRichBlockUnion] = []
    for index, anomaly in enumerate(anomalies[:max_cards]):
        if index:
            blocks.append(InputRichBlockDivider())
        blocks.append(_anomaly_card(anomaly))
    if len(anomalies) > max_cards:
        blocks.append(InputRichBlockParagraph(
            text=RichTextItalic(text=f"… и ещё {len(anomalies) - max_cards} таких же")
        ))
    return InputRichBlockDetails(
        summary=f"{icon} {title} · {len(anomalies)}",
        blocks=blocks,
        is_open=is_open,
    )


def _severity_counts(anomalies: Iterable[ScheduleAnomaly]) -> tuple[int, int, int]:
    items = tuple(anomalies)
    critical = sum(
        anomaly.severity == ScheduleAnomalySeverity.CRITICAL for anomaly in items
    )
    warning = sum(
        anomaly.severity == ScheduleAnomalySeverity.WARNING for anomaly in items
    )
    info = sum(
        anomaly.severity == ScheduleAnomalySeverity.INFO for anomaly in items
    )
    return critical, warning, info


def _counts_text(critical: int, warning: int, info: int) -> str:
    return " · ".join(
        part
        for part in (
            f"🔴 {critical}" if critical else "",
            f"🟡 {warning}" if warning else "",
            f"⚪ {info}" if info else "",
        )
        if part
    )


def _anomaly_details_blocks(
    anomalies: Iterable[ScheduleAnomaly],
) -> list[InputRichBlockUnion]:
    grouped: dict[ScheduleAnomalyKind, list[ScheduleAnomaly]] = {}
    for anomaly in anomalies:
        grouped.setdefault(anomaly.kind, []).append(anomaly)
    ordered_groups = sorted(
        grouped.items(), key=lambda item: (_kind_order(item[0]), item[0].value)
    )
    return [
        _kind_details(anomaly_kind, items, is_open=index == 0)
        for index, (anomaly_kind, items) in enumerate(ordered_groups)
    ]


def anomaly_report_blocks(
    report: RevisionAnomalyReport, config: MessagesConfig
) -> list[InputRichBlockUnion]:
    revision = report.revision
    weekday = config.weekdays_short[revision.weekday]
    kind = "новое расписание" if revision.kind == RevisionKind.NEW else "правка"
    tz = ZoneInfo(config.update_timezone)
    deadline = report.publish_not_before
    deadline_text = (
        deadline.astimezone(tz).strftime("%H:%M")
        if deadline is not None
        else humanize_seconds(report.review_seconds)
    )
    groups = (
        f"все {len(revision.changed_groups)}"
        if revision.kind == RevisionKind.NEW
        else _groups_text(revision.changed_groups) or "—"
    )
    counts = _counts_text(report.critical_count, report.warning_count, report.info_count)
    blocks: list[InputRichBlockUnion] = [
        InputRichBlockSectionHeading(
            text=f"🚨 Аномалии расписания · {revision.for_date.strftime('%d.%m')}",
            size=2,
        ),
        InputRichBlockParagraph(text=[
            RichTextBold(text=f"#{revision.id} · {revision.for_date.strftime('%d.%m.%Y')} ({weekday})"),
            f" · {kind} · группы {groups}",
        ]),
        InputRichBlockParagraph(
            text=(
                f"⏳ на исправления до {deadline_text} "
                f"({humanize_seconds(report.review_seconds)})"
                + (f" · {counts}" if counts else "")
            )
        ),
        InputRichBlockDivider(),
    ]
    blocks += _anomaly_details_blocks(report.anomalies)
    return blocks


def anomaly_scan_blocks(
    revision: Revision,
    anomalies: Iterable[ScheduleAnomaly],
    lesson_count: int,
    config: MessagesConfig,
) -> list[InputRichBlockUnion]:
    items = tuple(anomalies)
    critical, warning, info = _severity_counts(items)
    blocking = critical + warning
    counts = _counts_text(critical, warning, info)
    weekday = config.weekdays_short[revision.weekday]
    status = "🚨 нужна проверка" if blocking else "✅ проверка не требуется"
    blocks: list[InputRichBlockUnion] = [
        InputRichBlockSectionHeading(
            text=f"🔎 Проверка расписания · {revision.for_date.strftime('%d.%m')}",
            size=2,
        ),
        InputRichBlockParagraph(text=[
            RichTextBold(text=f"#{revision.id} · {revision.for_date.strftime('%d.%m.%Y')} ({weekday})"),
            f" · финальная ревизия · занятий: {lesson_count}",
        ]),
        InputRichBlockParagraph(
            text=status + (f" · {counts}" if counts else "")
        ),
        InputRichBlockDivider(),
    ]
    blocks += _anomaly_details_blocks(items)
    return blocks
