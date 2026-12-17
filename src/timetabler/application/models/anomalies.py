from dataclasses import dataclass
from datetime import datetime, timedelta

from timetabler.domain.revisions import Revision
from timetabler.domain.schedule_anomalies import ScheduleAnomaly, ScheduleAnomalySeverity


@dataclass(frozen=True)
class RevisionAnomalyReport:
    revision: Revision
    anomalies: tuple[ScheduleAnomaly, ...]
    review_seconds: int
    detected_at: datetime

    @property
    def blocking_anomalies(self) -> tuple[ScheduleAnomaly, ...]:
        return tuple(anomaly for anomaly in self.anomalies if anomaly.blocks_review)

    @property
    def informational_anomalies(self) -> tuple[ScheduleAnomaly, ...]:
        return tuple(anomaly for anomaly in self.anomalies if not anomaly.blocks_review)

    @property
    def has_blocking_anomalies(self) -> bool:
        return bool(self.blocking_anomalies)

    @property
    def critical_count(self) -> int:
        return sum(
            anomaly.severity == ScheduleAnomalySeverity.CRITICAL
            for anomaly in self.anomalies
        )

    @property
    def warning_count(self) -> int:
        return sum(
            anomaly.severity == ScheduleAnomalySeverity.WARNING
            for anomaly in self.anomalies
        )

    @property
    def info_count(self) -> int:
        return sum(
            anomaly.severity == ScheduleAnomalySeverity.INFO
            for anomaly in self.anomalies
        )

    @property
    def publish_not_before(self) -> datetime | None:
        if self.revision.settled_at is None:
            return None
        return self.revision.settled_at + timedelta(seconds=self.review_seconds)
