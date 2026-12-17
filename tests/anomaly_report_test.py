from datetime import UTC, date, datetime

from timetabler.application.models import RevisionAnomalyReport
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule_anomalies import ScheduleAnomalyKind, detect_schedule_anomalies
from timetabler.presentation.messages.anomaly_report import anomaly_report_blocks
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


def _texts(blocks) -> str:
    return " ".join(str(block) for block in blocks)


def test_anomaly_report_contains_summary_deadline_and_details() -> None:
    lessons = [
        lesson(subject="Математика", teacher="Иванов И.И.", audience="101"),
        lesson(subject="Физика", teacher="Петров П.П.", audience="102", position=2),
    ]
    anomalies = detect_schedule_anomalies(lessons, {})
    report = RevisionAnomalyReport(
        revision=_revision(),
        anomalies=tuple(anomalies),
        review_seconds=600,
        detected_at=datetime.now(UTC),
    )

    text = _texts(anomaly_report_blocks(report, MessagesConfig(update_timezone="Europe/Minsk")))

    assert "Аномалии расписания" in text
    assert "05.11.2026" in text
    assert "10 мин на исправления" in text
    assert "Пересечение пар у группы" in text
    assert "Математика" in text
    assert "Публикация приостановлена" in text


def test_report_groups_anomaly_kinds() -> None:
    lessons = [
        lesson(subject="Математика"),
        lesson(subject="Физика", position=2),
        lesson(group_id=3125, teacher="Иванов И.И.", audience="101"),
        lesson(group_id=4126, teacher="Иванов И.И.", audience="102"),
    ]
    anomalies = detect_schedule_anomalies(lessons, {})
    report = RevisionAnomalyReport(
        revision=_revision(),
        anomalies=tuple(anomalies),
        review_seconds=600,
        detected_at=datetime.now(UTC),
    )

    text = _texts(anomaly_report_blocks(report, MessagesConfig(update_timezone="Europe/Minsk")))

    assert "Преподаватель в двух местах" in text
    assert "Что делать" in text
    assert any(a.kind == ScheduleAnomalyKind.GROUP_TIME_OVERLAP for a in anomalies)
