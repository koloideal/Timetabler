from collections.abc import Hashable
from datetime import date

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputRichBlockDetails,
    InputRichBlockDivider,
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichBlockUnion,
    RichBlockTableCell,
    RichTextBold,
    RichTextItalic,
    RichTextUnion,
)

from timetabler.presentation.messages.config import MessagesConfig
from timetabler.domain.schedule import DaySchedule, LessonKind, NowStatus, NowStatusKind, ResolvedLesson
from timetabler.domain.users import SubgroupMode
from timetabler.presentation.messages.formatting import format_range, format_time


def _details_text(lesson: ResolvedLesson, base_audience: str | None) -> RichTextUnion:
    aud = (
        "—" if lesson.kind == LessonKind.PE
        else lesson.audience or base_audience
    )
    rng = format_range(lesson.start, lesson.end) if lesson.start is not None else None
    if aud and rng:
        return [f"{aud} · ", RichTextItalic(text=rng)]
    if rng:
        return RichTextItalic(text=rng)
    return aud or "—"


def _cell(
    text: RichTextUnion | None,
    align: str = "center",
    *,
    header: bool = False,
) -> RichBlockTableCell:
    return RichBlockTableCell(
        align=align,
        valign="middle",
        text=text,
        is_header=True if header else None,
    )


def _header_cells(is_compact: bool) -> list[RichBlockTableCell]:
    labels = (
        ["№", "Предмет", "Ауд. · Время"]
        if is_compact
        else ["№", "Предмет", "Ауд.", "Время", "Преподаватель"]
    )
    aligns = ["center", "left", "center", "center", "left"]
    return [_cell(label, align=align, header=True) for label, align in zip(labels, aligns)]


def _subject_text(lesson: ResolvedLesson) -> RichTextUnion:
    if lesson.teacher:
        return [RichTextBold(text=lesson.subject), f". {lesson.teacher}"]
    return RichTextBold(text=lesson.subject)


def _lesson_row(
    lesson: ResolvedLesson,
    label: str,
    base_audience: str | None,
    is_compact: bool,
    role: str = "normal",
) -> list[RichBlockTableCell]:
    if role == "variant" and lesson.subgroup is not None:
        subject: RichTextUnion = (
            f"{lesson.subgroup} п/г" + (f" · {lesson.teacher}" if lesson.teacher else "")
            if is_compact
            else f"{lesson.subgroup} п/г"
        )
    elif role == "header":
        subject = RichTextBold(text=lesson.subject)
    else:
        subject = _subject_text(lesson)
    if is_compact:
        details = _details_text(lesson, base_audience) if role != "header" else ""
        return [
            _cell(RichTextBold(text=label) if label else ""),
            _cell(subject, align="left"),
            _cell(details),
        ]
    if role == "header":
        return [
            _cell(RichTextBold(text=label) if label else ""),
            _cell(subject, align="left"),
            _cell("—"),
            _cell("—"),
            _cell("—", align="left"),
        ]
    return [
        _cell(RichTextBold(text=label) if label else ""),
        _cell(subject, align="left"),
        _cell(
            "—" if lesson.kind == LessonKind.PE
            else lesson.audience or base_audience or "—"
        ),
        _cell(RichTextItalic(text=format_range(lesson.start, lesson.end))),
        _cell(lesson.teacher or "—", align="left"),
    ]


def _pos_label(lesson: ResolvedLesson) -> str:
    if lesson.slot is not None:
        return str(lesson.slot)
    return "–" if lesson.position is None else str(lesson.position)


def _display_rows(
    lessons: list[ResolvedLesson], mode: SubgroupMode
) -> list[tuple[str, ResolvedLesson, str]]:
    if mode != SubgroupMode.ALL:
        sub = 1 if mode == SubgroupMode.FIRST else 2
        return [
            (_pos_label(l), l, "normal")
            for l in sorted(
                (l for l in lessons if l.subgroup in (sub, None)),
                key=lambda l: l.ordinal,
            )
        ]
    ordered = sorted(
        lessons,
        key=lambda l: (
            l.position is None,
            l.slot if l.slot is not None else (l.position or 0),
            l.position or 0,
            l.subgroup or 0,
        ),
    )
    blocks: list[list[ResolvedLesson]] = []
    for l in ordered:
        if (
            blocks
            and blocks[-1][0].position == l.position
            and blocks[-1][0].subject == l.subject
        ):
            blocks[-1].append(l)
        else:
            blocks.append([l])
    rows: list[tuple[str, ResolvedLesson, str]] = []
    for block in blocks:
        variants: list[ResolvedLesson] = []
        seen: set[tuple[Hashable, ...]] = set()
        for l in block:
            key = (l.start, l.end, l.teacher, l.audience)
            if key not in seen:
                seen.add(key)
                variants.append(l)
        pos = _pos_label(block[0])
        subgroups = {l.subgroup for l in block}
        if len(variants) == 1 and (None in subgroups or len(subgroups) > 1):
            rows.append((pos, variants[0], "normal"))
        else:
            rows.append((pos, block[0], "header"))
            rows += [("", l, "variant") for l in variants]
    return rows


def _text_len(text: RichTextUnion | None) -> int:
    if isinstance(text, str):
        return len(text)
    if isinstance(text, list):
        return sum(_text_len(item) for item in text)
    if isinstance(text, RichTextBold) and isinstance(text.text, str):
        return len(text.text)
    return 0


def _row_text_len(row: list[RichBlockTableCell]) -> int:
    return sum(_text_len(cell.text) for cell in row)


def schedule_table(
    lessons: list[ResolvedLesson],
    base_audience: str | None,
    config: MessagesConfig,
    mode: SubgroupMode = SubgroupMode.ALL,
    is_compact: bool = False,
) -> InputRichBlockTable:
    cells = [_header_cells(is_compact)]

    used = _row_text_len(cells[0])
    for label, lesson, role in _display_rows(lessons, mode):
        row = _lesson_row(lesson, label, base_audience, is_compact, role)
        used += _row_text_len(row)
        if used > config.rich_message_limit:
            break
        cells.append(row)

    return InputRichBlockTable(
        cells=cells,
        is_bordered=True,
        is_striped=True,
        is_compact=True,
    )


def format_group_schedule_body(
    base_audience: str | None,
    lessons: list[ResolvedLesson],
    config: MessagesConfig,
    mode: SubgroupMode = SubgroupMode.ALL,
    is_compact: bool = False,
) -> list[InputRichBlockUnion]:
    return [schedule_table(lessons, base_audience, config, mode, is_compact)]


def format_group_schedule(
    group_label: str,
    base_audience: str | None,
    lessons: list[ResolvedLesson],
    config: MessagesConfig,
    mode: SubgroupMode = SubgroupMode.ALL,
    is_compact: bool = False,
) -> list[InputRichBlockUnion]:
    num, sep, alias = group_label.partition(" — ")
    heading: RichTextUnion = (
        [f"🎓 Группа {num}{sep}", RichTextItalic(text=alias)]
        if sep and alias
        else f"🎓 Группа {group_label}"
    )
    return [
        InputRichBlockSectionHeading(text=heading, size=3),
        *format_group_schedule_body(base_audience, lessons, config, mode, is_compact),
    ]


def build_broadcast_blocks(
    for_date: date,
    parts: list[list[InputRichBlockUnion]],
    config: MessagesConfig,
) -> list[InputRichBlockUnion]:
    weekday = config.weekdays_short[for_date.weekday()]
    blocks: list[InputRichBlockUnion] = [
        InputRichBlockSectionHeading(
            text=f"📅 Расписание на {for_date.strftime('%d.%m.%Y')} ({weekday})",
            size=2,
        ),
    ]
    for part in parts:
        if not part:
            continue
        blocks.append(InputRichBlockDivider())
        blocks.extend(part)
    return blocks


def build_channel_blocks(
    for_date: date,
    parts: list[tuple[RichTextUnion, list[InputRichBlockUnion]]],
    config: MessagesConfig,
) -> list[InputRichBlockUnion]:
    weekday = config.weekdays_short[for_date.weekday()]
    blocks: list[InputRichBlockUnion] = [
        InputRichBlockSectionHeading(
            text=f"📅 Расписание на {for_date.strftime('%d.%m.%Y')} ({weekday})",
            size=2,
        ),
    ]
    blocks += [
        InputRichBlockDetails(summary=label, blocks=body, is_open=False)
        for label, body in parts
    ]
    return blocks


def format_browse_schedule(
    kind: str,
    entity: str,
    for_date: date,
    lessons: list[ResolvedLesson],
    day: DaySchedule,
    config: MessagesConfig,
) -> list[InputRichBlockUnion]:
    weekday = config.weekdays_short[for_date.weekday()]
    icon, title = ("👤", entity) if kind == "teacher" else ("🚪", f"Ауд. {entity}")
    cells = [
        [
            _cell(h, align=a, header=True)
            for h, a in zip(
                ["№", "Группа", "Предмет", "Ауд. · Время" if kind == "teacher" else "Время"],
                ["center", "center", "left", "center"],
            )
        ]
    ]
    used = _row_text_len(cells[0])
    for lesson in lessons:
        subject: RichTextUnion
        details: RichTextUnion | None
        if kind == "teacher":
            subject = RichTextBold(text=lesson.subject)
            details = _details_text(lesson, day.audiences.get(lesson.group_id))
        else:
            subject = _subject_text(lesson)
            details = (
                RichTextItalic(text=format_range(lesson.start, lesson.end))
                if lesson.start is not None
                else "—"
            )
        row = [
            _cell(RichTextBold(text=_pos_label(lesson))),
            _cell(str(lesson.group_id)),
            _cell(subject, align="left"),
            _cell(details),
        ]
        used += _row_text_len(row)
        if used > config.rich_message_limit:
            break
        cells.append(row)
    return [
        InputRichBlockSectionHeading(
            text=f"{icon} {title} · {for_date.strftime('%d.%m.%Y')} ({weekday})",
            size=2,
        ),
        InputRichBlockTable(cells=cells, is_bordered=True, is_striped=True, is_compact=True),
    ]


def note_blocks(note: str, top: bool = False) -> list[InputRichBlockUnion]:
    paragraph = InputRichBlockParagraph(text=[RichTextItalic(text=f"🔄 {note}")])
    divider = InputRichBlockDivider()
    return [paragraph, divider] if top else [divider, paragraph]


def _subjects_line(subjects: list[str], audiences: dict[str, str] | None = None) -> str:
    audiences = audiences or {}
    return " / ".join(
        f"«{s}»" + (f" (ауд. {audiences[s]})" if audiences.get(s) else "")
        for s in subjects
    )


def now_status_text(
    status: NowStatus,
    next_first: tuple[int, list[str], dict[str, str]] | None = None,
    next_label: str = "завтра",
) -> str:
    if status.kind == NowStatusKind.LESSON:
        if status.current_end is None or status.last_end is None:
            raise RuntimeError("inconsistent NowStatus for lesson")
        slot = f" ({status.current_slot}-я)" if status.current_slot else ""
        lines = [
            f"⏰ <b>Сейчас{slot}:</b> {_subjects_line(status.current_subjects, status.current_audiences)} "
            f"— до <i>{format_time(status.current_end)}</i>",
        ]
        if status.next_start is not None:
            lines.append(
                f"➡️ <b>Дальше:</b> {_subjects_line(status.next_subjects, status.next_audiences)} "
                f"— в <i>{format_time(status.next_start)}</i>"
            )
        lines.append(f"🏁 <b>Конец пар:</b> <i>{format_time(status.last_end)}</i>")
        return "\n\n".join(lines)
    if status.kind == NowStatusKind.BREAK:
        if status.next_start is None or status.last_end is None:
            raise RuntimeError("inconsistent NowStatus for break")
        return (
            f"⏸ <b>Перемена</b> — до <i>{format_time(status.next_start)}</i>\n\n"
            f"➡️ <b>Дальше:</b> {_subjects_line(status.next_subjects, status.next_audiences)}\n\n"
            f"🏁 <b>Конец пар:</b> <i>{format_time(status.last_end)}</i>"
        )
    if status.kind == NowStatusKind.BEFORE:
        if status.next_start is None or status.last_end is None:
            raise RuntimeError("inconsistent NowStatus for before")
        return (
            "🌅 <b>Пары ещё не начались</b>\n\n"
            f"▶️ <b>Первая:</b> {_subjects_line(status.next_subjects, status.next_audiences)} "
            f"— в <i>{format_time(status.next_start)}</i>\n\n"
            f"🏁 <b>Конец пар:</b> <i>{format_time(status.last_end)}</i>"
        )
    head = (
        "✅ <b>Пары на сегодня закончились</b>"
        if status.kind == NowStatusKind.DONE
        else "🛌 <b>Сегодня пар нет</b>"
    )
    if next_first is None:
        return f"{head}\n\n📅 <i>На {next_label} расписания пока нет</i>"
    start, subjects, audiences = next_first
    return (
        f"{head}\n\n"
        f"📅 <b>{next_label.capitalize()}:</b> первая в "
        f"<i>{format_time(start)}</i> — {_subjects_line(subjects, audiences)}"
    )


def subgroup_callback(group_id: int, for_date: date, mode: str) -> str:
    return f"sg:{group_id}:{for_date.strftime('%Y%m%d')}:{mode}"


def subgroup_markup(
    group_id: int, for_date: date, mode: SubgroupMode = SubgroupMode.ALL
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=("🟢 " if code == mode else "⚪ ") + label,
                    callback_data=subgroup_callback(group_id, for_date, code),
                )
                for code, label in (("1", "1 п/г"), ("2", "2 п/г"), ("a", "Все"))
            ]
        ]
    )


def subgroup_markup_mode(markup: InlineKeyboardMarkup | None) -> str | None:
    if markup is None:
        return None
    for row in markup.inline_keyboard:
        for button in row:
            if button.text.startswith("🟢") and button.callback_data:
                return button.callback_data.rsplit(":", 1)[-1]
    return None


def has_home_button(markup: InlineKeyboardMarkup | None) -> bool:
    if markup is None:
        return False
    return any(
        button.callback_data == "view:home"
        for row in markup.inline_keyboard
        for button in row
    )


def with_home_button(markup: InlineKeyboardMarkup | None) -> InlineKeyboardMarkup:
    rows = [list(row) for row in markup.inline_keyboard] if markup else []
    if not any(
        button.callback_data == "view:home" for row in rows for button in row
    ):
        rows.append([
            InlineKeyboardButton(text="◀️ Меню", callback_data="view:home")
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)
