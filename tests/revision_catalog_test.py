import asyncio
from datetime import date

from timetabler.application.scheduling.revisions import RevisionCatalog
from timetabler.domain.revisions import RevisionStatus


class _Revision:
    def __init__(self, id: int, for_date: date, status: RevisionStatus) -> None:
        self.id = id
        self.for_date = for_date
        self.status = status


class FakeRevisions:
    def __init__(self, rows: list[_Revision]) -> None:
        self.rows = rows

    async def get_published(self, for_date):
        return next(
            (r for r in self.rows if r.for_date == for_date and r.status == RevisionStatus.PUBLISHED),
            None,
        )

    async def get_settling(self, for_date):
        return next(
            (r for r in self.rows if r.for_date == for_date and r.status == RevisionStatus.SETTLING),
            None,
        )

    async def get_anomaly_review(self, for_date):
        return next(
            (r for r in self.rows if r.for_date == for_date and r.status == RevisionStatus.ANOMALY_REVIEW),
            None,
        )

    async def get_by_status(self, status):
        return [r for r in self.rows if r.status == status]


TARGET = date(2026, 12, 5)


def test_day_overview_assembles_all_states() -> None:
    rows = [
        _Revision(1, TARGET, RevisionStatus.PUBLISHED),
        _Revision(2, TARGET, RevisionStatus.PENDING_APPROVAL),
        _Revision(3, date(2026, 12, 6), RevisionStatus.PENDING_APPROVAL),
    ]
    catalog = RevisionCatalog(FakeRevisions(rows))

    overview = asyncio.run(catalog.day_overview(TARGET))

    assert overview.published.id == 1
    assert overview.pending.id == 2
    assert overview.settling is None


def test_day_overview_ignores_other_dates() -> None:
    rows = [_Revision(3, date(2026, 12, 6), RevisionStatus.PENDING_APPROVAL)]
    catalog = RevisionCatalog(FakeRevisions(rows))

    overview = asyncio.run(catalog.day_overview(TARGET))

    assert overview.pending is None
    assert overview.published is None


def test_pending_for_date() -> None:
    rows = [_Revision(2, TARGET, RevisionStatus.PENDING_APPROVAL)]
    catalog = RevisionCatalog(FakeRevisions(rows))

    pending = asyncio.run(catalog.pending_for_date(TARGET))

    assert pending is not None and pending.id == 2


def test_day_overview_treats_anomaly_review_as_active_candidate() -> None:
    rows = [_Revision(4, TARGET, RevisionStatus.ANOMALY_REVIEW)]
    catalog = RevisionCatalog(FakeRevisions(rows))

    overview = asyncio.run(catalog.day_overview(TARGET))

    assert overview.settling is not None and overview.settling.id == 4
