"""Golden-тесты на снапшотах реальных листов (tests/fixtures/sheet_wd*.json).

Снапшоты сняты с боевых таблиц 27.11.2026 (неделя 23.11–28.11).
При правках парсера/резолвера прогонять обязательно — листы уже ушли вперёд,
и воспроизвести регрессию на живых данных будет нельзя.
"""
from timetabler.domain.schedule import ParsedTimetable
import json
from datetime import date
from pathlib import Path

import pytest

from timetabler.application.config import AppConfig
from timetabler.domain.timing import LessonTimingResolver
from timetabler.infrastructure.parsing.grid_parser import GridScheduleParser

FIXTURES = Path(__file__).parent / "fixtures"
CFG = AppConfig()

EXPECTED_GROUPS = {
    1124, 1125, 1126, 1225, 1226, 2123, 2124, 2125, 2126,
    3124, 3125, 3126, 4124, 4125, 4126, 5125, 5126,
}

# даты соответствуют содержимому листов на момент снятия снапшота
FIXTURE_DATES = {
    0: date(2026, 11, 23),
    1: date(2026, 11, 24),
    2: date(2026, 11, 25),
    3: date(2026, 11, 26),
    4: date(2026, 11, 27),
    5: date(2026, 11, 28),
}


def load(wd: int):
    return json.loads((FIXTURES / f"sheet_wd{wd}.json").read_text())


def parse(wd: int) -> ParsedTimetable:
    parser = GridScheduleParser(CFG.grid)
    return parser.parse(load(wd), default_date=FIXTURE_DATES[wd])


@pytest.mark.parametrize("wd", range(6))
def test_real_sheet_parses_full_group_set(wd) -> None:
    parsed = parse(wd)
    groups = {e.group_id for e in parsed.entries}
    assert groups == EXPECTED_GROUPS
    assert len(parsed.entries) >= 40


def test_wd3_2123_practice_block_chains_forward() -> None:
    """Кейс 26.11: пара 1 «с 13:20», пары 2–3 того же предмета без времени —
    должны идти цепочкой в слоты 3, 4, 5, а не вставать на номинальные."""
    parsed = parse(3)
    resolved = LessonTimingResolver(CFG.lesson_timing).resolve(parsed, FIXTURE_DATES[3])
    lessons = [
        l for l in resolved
        if l.group_id == 2123 and l.position in (1, 2, 3) and l.subgroup == 1
    ]
    lessons.sort(key=lambda l: l.position)
    assert [l.slot for l in lessons] == [3, 4, 5]
    assert lessons[0].start == 13 * 3600 + 20 * 60


def test_wd3_2123_kur_hour_present() -> None:
    parsed = parse(3)
    kur = [
        e for e in parsed.entries
        if e.group_id == 2123 and "кураторск" in e.subject.lower()
    ]
    assert kur
