import json
from datetime import UTC, date, datetime

from aiogram.types import InputRichBlockDetails, InputRichBlockParagraph, InputRichMessage

from timetabler.application.models import RevisionAnomalyReport
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule_anomalies import ScheduleAnomalyKind, detect_schedule_anomalies
from timetabler.presentation.messages.anomaly_report import anomaly_report_blocks, anomaly_scan_blocks
from timetabler.presentation.messages.config import MessagesConfig
from tests.schedule_anomalies_test import lesson


def _revision() -> Revision:
    return Revision(
        id=7,
        for_date=date(2026, 11, 5),
        weekday=3,
        header=None,
        content_hash="h",
        group_hashes={},
        base_audiences={},
        kind=RevisionKind.EDIT,
        changed_groups=[2124],
        diff={},
        parent_revision_id=None,
        status=RevisionStatus.ANOMALY_REVIEW,
        stable_polls=0,
        detected_at=datetime.now(UTC),
        settled_at=datetime.now(UTC),
        published_at=None,
    )


def _report(lessons) -> RevisionAnomalyReport:
    return RevisionAnomalyReport(
        revision=_revision(),
        anomalies=tuple(detect_schedule_anomalies(lessons, {})),
        review_seconds=600,
        detected_at=datetime.now(UTC),
    )


def _blocks(report: RevisionAnomalyReport):
    return anomaly_report_blocks(report, MessagesConfig(update_timezone="Europe/Minsk"))


def _texts(blocks) -> str:
    return json.dumps(
        [block.model_dump(mode="json", exclude_none=True) for block in blocks],
        ensure_ascii=False,
    )


def test_anomaly_report_is_compact_and_serializable() -> None:
    report = _report([
        lesson(subject="Математика", teacher="Иванов И.И.", audience="101"),
        lesson(subject="Физика", teacher="Петров П.П.", audience="102", position=2),
    ])

    blocks = _blocks(report)
    text = _texts(blocks)

    InputRichMessage(blocks=blocks)
    assert "Аномалии расписания · 05.11" in text
    assert "#7 · 05.11.2026" in text
    assert "на исправления до" in text
    assert "🔴 1" in text
    assert "🟡 0" not in text
    assert "Публикация приостановлена" not in text
    assert "Что делать" not in text


def test_anomaly_card_has_headline_and_one_lesson_per_line() -> None:
    report = _report([
        lesson(subject="Математика", teacher="Иванов И.И.", audience="101"),
        lesson(subject="Физика", teacher="Петров П.П.", audience="102", position=2),
    ])

    details = next(block for block in _blocks(report) if isinstance(block, InputRichBlockDetails))
    card = details.blocks[0]

    assert details.summary == "🔴 Пересечения у групп · 1"
    assert details.is_open is True
    assert isinstance(card, InputRichBlockParagraph)
    assert isinstance(card.text, list)
    assert card.text[0].text == "🎓 2124 · 09:00-10:35"
    assert "\n• №1 · «Математика» — Иванов И.И., ауд. 101" in card.text[1]
    assert "\n• №2 · «Физика» — Петров П.П., ауд. 102" in card.text[1]


def test_report_groups_anomaly_kinds_with_short_plural_summaries() -> None:
    report = _report([
        lesson(subject="Математика"),
        lesson(subject="Физика", position=2, audience="102"),
        lesson(group_id=3125, teacher="Иванов И.И.", audience="101"),
        lesson(group_id=4126, teacher="Иванов И.И.", audience="102"),
    ])

    text = _texts(_blocks(report))

    assert "Пересечения у групп" in text
    assert "Преподаватели в двух местах" in text
    assert "Аудитории заняты дважды" in text
    assert any(a.kind == ScheduleAnomalyKind.GROUP_TIME_OVERLAP for a in report.anomalies)


def test_scan_report_has_retrospective_status_without_review_deadline() -> None:
    report = _report([
        lesson(subject="Математика", teacher="Иванов И.И.", audience="101"),
        lesson(subject="Физика", teacher="Петров П.П.", audience="102", position=2),
    ])

    blocks = anomaly_scan_blocks(
        report.revision,
        report.anomalies,
        42,
        MessagesConfig(update_timezone="Europe/Minsk"),
    )
    text = _texts(blocks)

    InputRichMessage(blocks=blocks)
    assert "Проверка расписания · 05.11" in text
    assert "финальная ревизия · занятий: 42" in text
    assert "нужна проверка: 1" in text
    assert "на исправления до" not in text
    assert "Пересечения у групп" in text


def test_room_card_marks_inherited_base_audience_and_subgroup_position() -> None:
    anomalies = detect_schedule_anomalies([
        lesson(group_id=2124, subject="Иностранный язык", subgroup=1),
        lesson(group_id=3125, subject="Информатика", audience="31", teacher="Шинкевич Е.В."),
    ], {2124: "31"})
    report = RevisionAnomalyReport(
        revision=_revision(),
        anomalies=tuple(anomalies),
        review_seconds=600,
        detected_at=datetime.now(UTC),
    )

    text = _texts(_blocks(report))

    assert "ауд. 31 (базовая)" in text
    assert "2124 · №1 · 1 пг · «Иностранный язык»" in text
