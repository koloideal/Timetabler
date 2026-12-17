from collections.abc import Iterable
from zoneinfo import ZoneInfo

from aiogram.types import (
    InputRichBlockDetails,
    InputRichBlockDivider,
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichBlockUnion,
    RichBlockTableCell,
    RichTextBold,
)

from timetabler.application.models import RevisionAnomalyReport
from timetabler.domain.revisions import RevisionKind
from timetabler.domain.schedule import ResolvedLesson
from timetabler.domain.schedule_anomalies import ScheduleAnomaly, ScheduleAnomalyKind
from timetabler.presentation.messages.config import MessagesConfig
from timetabler.presentation.messages.formatting import format_range, humanize_seconds


def _field(label: str, value: str) -> InputRichBlockParagraph:
    return InputRichBlockParagraph(text=[RichTextBold(text=label), f" {value}"])


def _kind_copy(kind: ScheduleAnomalyKind) -> tuple[str, str, str]:
    if kind == ScheduleAnomalyKind.GROUP_TIME_OVERLAP:
        return "🔴", "Пересечение пар у группы", "группа не может быть на двух парах"
    if kind == ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED:
        return "🔴", "Преподаватель в двух местах", "двойное бронирование преподавателя"
    if kind == ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED:
        return "🔴", "Аудитория занята дважды", "двойное бронирование аудитории"
    if kind == ScheduleAnomalyKind.INVALID_TIME_RANGE:
        return "🔴", "Невалидное время", "конец раньше начала или совпадает с ним"
    if kind == ScheduleAnomalyKind.DUPLICATE_LESSON:
        return "🟡", "Дублирующиеся занятия", "одна и та же строка встречается повторно"
    if kind == ScheduleAnomalyKind.NO_SLOT:
        return "🟡", "Занятие без слота", "не удалось подобрать время в сетке"
    if kind == ScheduleAnomalyKind.OFF_GRID_TIME:
        return "⚪", "Время вне сетки", "явное время не совпадает со стандартной сеткой"
    if kind == ScheduleAnomalyKind.SHIFTED_SLOT:
        return "⚪", "Пара смещена", "фактический слот не совпадает с номером в таблице"
    return "🟡", "Только кураторские часы", "в документе нет обычных занятий"


def _lesson_text(lesson: ResolvedLesson) -> str:
    subgroup = f" · {lesson.subgroup} пг" if lesson.subgroup is not None else ""
    details = []
    if lesson.teacher:
        details.append(lesson.teacher)
    if lesson.audience:
        details.append(f"ауд. {lesson.audience}")
    suffix = f" ({', '.join(details)})" if details else ""
    return f"{lesson.subject}{subgroup}{suffix}"


def _lessons_text(lessons: Iterable[ResolvedLesson]) -> str:
    return "\n".join(_lesson_text(lesson) for lesson in lessons)


def _object_text(anomaly: ScheduleAnomaly) -> str:
    if anomaly.kind == ScheduleAnomalyKind.TEACHER_DOUBLE_BOOKED:
        return anomaly.teachers[0] if anomaly.teachers else "—"
    if anomaly.kind == ScheduleAnomalyKind.ROOM_DOUBLE_BOOKED:
        return f"ауд. {anomaly.audiences[0]}" if anomaly.audiences else "—"
    if anomaly.kind == ScheduleAnomalyKind.ONLY_CURATOR_HOURS:
        return "группы " + ", ".join(str(group) for group in anomaly.groups)
    return "группа " + ", ".join(str(group) for group in anomaly.groups)


def _problem_text(anomaly: ScheduleAnomaly) -> str:
    if anomaly.kind == ScheduleAnomalyKind.SHIFTED_SLOT:
        lesson = anomaly.lessons[0]
        position = lesson.position if lesson.position is not None else "—"
        slot = lesson.slot if lesson.slot is not None else "—"
        return f"№{position} → слот {slot}"
    return _kind_copy(anomaly.kind)[2]


def _cell(text: str, *, header: bool = False, colspan: int | None = None) -> RichBlockTableCell:
    return RichBlockTableCell(
        align="left",
        valign="middle",
        text=text,
        is_header=header,
        colspan=colspan,
    )


def _anomaly_row(anomaly: ScheduleAnomaly) -> list[RichBlockTableCell]:
    return [
        _cell(_object_text(anomaly)),
        _cell(format_range(anomaly.start, anomaly.end)),
        _cell(_lessons_text(anomaly.lessons[:2])),
        _cell(_problem_text(anomaly)),
    ]


def _anomaly_table(anomalies: list[ScheduleAnomaly]) -> InputRichBlockTable:
    rows = [
        [
            _cell("Объект", header=True),
            _cell("Время", header=True),
            _cell("Занятие", header=True),
            _cell("Проблема", header=True),
        ]
    ]
    max_rows = 8
    rows += [_anomaly_row(anomaly) for anomaly in anomalies[:max_rows]]
    if len(anomalies) > max_rows:
        rows.append([
            _cell(f"… и ещё {len(anomalies) - max_rows} похожих", colspan=4)
        ])
    return InputRichBlockTable(
        cells=rows,
        is_bordered=True,
        is_striped=True,
        is_compact=True,
    )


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


def anomaly_report_blocks(
    report: RevisionAnomalyReport, config: MessagesConfig
) -> list[InputRichBlockUnion]:
    revision = report.revision
    weekday = config.weekdays_short[revision.weekday]
    kind = "новое расписание" if revision.kind == RevisionKind.NEW else "правка"
    tz = ZoneInfo(config.update_timezone)
    deadline = report.publish_not_before
    deadline_text = (
        f"{deadline.astimezone(tz).strftime('%H:%M')} "
        f"({humanize_seconds(report.review_seconds)} на исправления)"
        if deadline is not None
        else humanize_seconds(report.review_seconds)
    )
    groups = (
        f"все {len(revision.changed_groups)}"
        if revision.kind == RevisionKind.NEW
        else ", ".join(str(group) for group in revision.changed_groups) or "—"
    )
    blocks: list[InputRichBlockUnion] = [
        InputRichBlockSectionHeading(
            text=f"🚨 Аномалии расписания · #{revision.id}", size=2
        ),
        _field("📅 День:", f"{revision.for_date.strftime('%d.%m.%Y')} ({weekday})"),
        _field("🏷 Тип:", kind),
        _field("🎓 Группы:", groups),
        _field("⏳ Публикация после:", deadline_text),
        InputRichBlockParagraph(
            text=(
                f"🔴 Критические: {report.critical_count} · "
                f"🟡 Предупреждения: {report.warning_count} · "
                f"⚪ Заметки: {report.info_count}"
            )
        ),
        InputRichBlockParagraph(
            text=(
                "Публикация приостановлена. Исправьте Google Sheet — бот сам пересчитает ревизию. "
                "Если время выйдет, публикационный pipeline продолжится с этими аномалиями."
            )
        ),
        InputRichBlockDivider(),
    ]
    grouped: dict[ScheduleAnomalyKind, list[ScheduleAnomaly]] = {}
    for anomaly in report.anomalies:
        grouped.setdefault(anomaly.kind, []).append(anomaly)
    ordered_groups = sorted(
        grouped.items(), key=lambda item: (_kind_order(item[0]), item[0].value)
    )
    for index, (anomaly_kind, anomalies) in enumerate(ordered_groups):
        icon, title, _ = _kind_copy(anomaly_kind)
        blocks.append(InputRichBlockDetails(
            summary=f"{icon} {title} · {len(anomalies)}",
            blocks=[_anomaly_table(anomalies)],
            is_open=index == 0,
        ))
    blocks += [
        InputRichBlockDivider(),
        InputRichBlockParagraph(
            text=[
                RichTextBold(text="Что делать: "),
                "поправьте таблицу до дедлайна. Любое изменение снапшота вернёт ревизию "
                "на стабилизацию и проверка начнётся заново уже для нового содержимого.",
            ]
        ),
    ]
    return blocks
