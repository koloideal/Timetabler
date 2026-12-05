from aiogram.types.input_rich_block_table import InputRichBlockTable
from datetime import date
from datetime import time as dtime

from timetabler.application.config import AppConfig
from timetabler.domain.schedule import ParsedTimetable, TimetableEntry, ResolvedLesson
from timetabler.domain.timing import LessonTimingResolver
from timetabler.presentation.messages.timetable_text import note_blocks, schedule_table

CFG = AppConfig()
D = date(2026, 11, 4)


def e(pos: int, subject: str="Предмет", teacher: str | None=None, aud: str | None=None, t: tuple[int, int] | None=None, sg: int | None=None, gid: int=2124) -> TimetableEntry:
    return TimetableEntry(
        group_id=gid, date=D, position=pos, subject=subject, teacher=teacher,
        audience=aud, starts_at=t and dtime(*t), subgroup=sg,
    )


def resolved(entries: list[TimetableEntry]) -> list[ResolvedLesson]:
    p = ParsedTimetable(entries=entries)
    return LessonTimingResolver(CFG.lesson_timing).resolve(p, D)


def texts(table: InputRichBlockTable):
    def txt(t):
        if isinstance(t, str):
            return t
        if isinstance(t, list):
            return ''.join(x if isinstance(x, str) else x.text for x in t)
        return t.text if hasattr(t, 'text') else str(t)
    return [[txt(c.text) for c in row] for row in table.cells]


def test_split_group_all_mode() -> None:
    lessons = resolved([
        e(1, "Защита", "Трус"),
        e(2, "Конструирование", "Винник", "36", (13, 20), 1),
        e(3, "Иностранный", "Соколовский", None, (10, 45), 1),
        e(3, "Иностранный", "Шавейко", "39", (10, 45), 2),
        e(4, "Техника", "Томило"),
    ])
    rows = texts(schedule_table(lessons, "31", CFG, "a", True))
    numbers = [r[0] for r in rows[1:] if r[0]]
    assert numbers == ['1', '2', '3', '4']
    assert any(r[1].startswith('1 п/г') for r in rows)
    assert any(r[1].startswith('2 п/г') for r in rows)
    assert rows[1][2] == '31 · 09:00-10:35'
    assert all('-' in r[2] or r[2] in ('', '—') for r in rows[1:])


def test_split_group_single_subgroup_mode() -> None:
    lessons = resolved([
        e(1, "Защита", "Трус"),
        e(2, "Конструирование", "Винник", "36", (13, 20), 1),
        e(3, "Иностранный", "Соколовский", None, (10, 45), 1),
    ])
    rows = texts(schedule_table(lessons, "31", CFG, "1", True))
    assert [r[0] for r in rows[1:]] == ['1', '2', '3']
    assert rows[2][2] == '10:45-12:20' or rows[2][2].endswith('10:45-12:20')
    assert rows[3][2] == '36 · 13:20-14:55'


def test_note_blocks_placement() -> None:
    bottom = note_blocks("Обновлено в 10:00")
    top = note_blocks("Обновлено в 10:00", top=True)
    assert type(bottom[0]).__name__ == "InputRichBlockDivider"
    assert type(bottom[1]).__name__ == "InputRichBlockParagraph"
    assert type(top[0]).__name__ == "InputRichBlockParagraph"
    assert type(top[1]).__name__ == "InputRichBlockDivider"


def test_nonsplit_group_subgroup_mode_not_empty() -> None:
    lessons = resolved([e(1, "Экономика", "Лобзанюк", gid=1226), e(2, "Менеджмент", gid=1226)])
    for mode in ('a', '1', '2'):
        rows = texts(schedule_table(lessons, None, CFG, mode, True))
        assert len(rows) == 3, mode
        assert rows[1][2] == '09:00-10:35'


def test_single_subgroup_pair_labelled_in_all_mode() -> None:
    lessons = resolved([
        e(1, "Практика", "Коваленко", None, (9, 0), 1),
        e(2, "ИТ", "Барсегян", None, (10, 45), 1),
        e(2, "ИТ", "Барсегян", None, (10, 45), 2),
        e(3, "Практика", "Соколовский", sg=2),
    ])
    rows = texts(schedule_table(lessons, "15", CFG, "a", True))
    assert rows[1:] == [
        ['1', 'Практика', ''],
        ['', '1 п/г · Коваленко', '15 · 09:00-10:35'],
        ['2', 'ИТ. Барсегян', '15 · 10:45-12:20'],
        ['3', 'Практика', ''],
        ['', '2 п/г · Соколовский', '15 · 13:20-14:55'],
    ]


def test_slot_numbers_in_all_mode() -> None:
    lessons = resolved([
        e(1, "Практика", "Захарич", "35", (13, 20), 1, gid=2123),
        e(1, "Практика", "Сучкевич", "31", (13, 20), 2, gid=2123),
        e(2, "Практика", "Захарич", "35", sg=1, gid=2123),
        e(2, "Практика", "Сучкевич", "31", sg=2, gid=2123),
        e(3, "Практика", "Захарич", "35", sg=1, gid=2123),
        e(3, "Практика", "Сучкевич", "31", sg=2, gid=2123),
    ])
    rows = texts(schedule_table(lessons, None, CFG, "a", True))
    numbers = [r[0] for r in rows[1:] if r[0]]
    assert numbers == ['3', '4', '5']


def test_rows_ordered_by_slot_not_position() -> None:
    lessons = resolved([
        e(1, "Практика", "Иванов", t=(13, 20)),
        e(2, "Математика", "Петров"),
    ])
    rows = texts(schedule_table(lessons, None, CFG, "a", True))
    numbers = [r[0] for r in rows[1:] if r[0]]
    assert numbers == ['2', '3']
    assert 'Математика' in rows[1][1]
    assert 'Практика' in rows[2][1]


def test_now_status_lines_are_visually_separated() -> None:
    from timetabler.domain.schedule import NowStatus, NowStatusKind
    from timetabler.presentation.messages.timetable_text import now_status_text

    text = now_status_text(NowStatus(
        kind=NowStatusKind.LESSON,
        current_subjects=["Математика"],
        current_end=36000,
        next_subjects=["Физика"],
        next_start=39000,
        last_end=48000,
    ))
    assert "\n\n➡️" in text
    assert "\n\n🏁" in text
