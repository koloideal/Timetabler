import asyncio
from datetime import UTC, date, datetime

import pytest

from timetabler.application.scheduling.transitions import (
    InvalidRevisionTransitionError,
    RevisionTransitions,
)
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus

FOR_DATE = date(2025, 1, 15)


def _revision(status: RevisionStatus=RevisionStatus.SETTLING) -> Revision:
    return Revision(
        id=1,
        for_date=FOR_DATE,
        weekday=FOR_DATE.weekday(),
        header=None,
        content_hash="h",
        group_hashes={},
        base_audiences={},
        kind=RevisionKind.NEW,
        changed_groups=[],
        diff={},
        parent_revision_id=None,
        status=status,
        stable_polls=0,
        detected_at=datetime.now(UTC),
        settled_at=None,
        published_at=None,
    )


class FakeRevisionWrites:
    def __init__(self, revision: Revision) -> None:
        self.revision = revision

    async def mark_settled(self, revision_id, settled_at):
        self.revision.settled_at = settled_at
        return self.revision

    async def mark_anomaly_review(self, revision_id):
        self.revision.status = RevisionStatus.ANOMALY_REVIEW
        return self.revision

    async def mark_anomaly_reported(self, revision_id, reported_at):
        self.revision.anomaly_reported_at = reported_at
        return self.revision

    async def mark_pending_approval(self, revision_id):
        self.revision.status = RevisionStatus.PENDING_APPROVAL
        return self.revision

    async def mark_approved(self, revision_id):
        self.revision.status = RevisionStatus.APPROVED
        return self.revision

    async def mark_rejected(self, revision_id):
        self.revision.status = RevisionStatus.REJECTED
        return self.revision

    async def mark_published(self, revision_id, published_at):
        self.revision.status = RevisionStatus.PUBLISHED
        self.revision.published_at = published_at
        return self.revision


def test_settle_then_pending_confirm_then_publish() -> None:
    asyncio.run(_test_settle_then_pending_confirm_then_publish())


async def _test_settle_then_pending_confirm_then_publish() -> None:
    revision = _revision()
    transitions = RevisionTransitions(FakeRevisionWrites(revision))

    settled = await transitions.settle(revision, datetime.now(UTC))
    pending = await transitions.wait_for_approval(settled)
    approved = await transitions.confirm(pending)
    published = await transitions.publish(approved, datetime.now(UTC))

    assert published.status == RevisionStatus.PUBLISHED
    assert published.settled_at is not None
    assert published.published_at is not None


def test_reject_requires_pending_approval() -> None:
    revision = _revision()
    transitions = RevisionTransitions(FakeRevisionWrites(revision))

    with pytest.raises(InvalidRevisionTransitionError):
        asyncio.run(transitions.reject(revision))


def test_publish_requires_approved_state() -> None:
    revision = _revision()
    transitions = RevisionTransitions(FakeRevisionWrites(revision))

    with pytest.raises(InvalidRevisionTransitionError):
        asyncio.run(transitions.publish(revision, datetime.now(UTC)))


def test_anomaly_review_can_be_approved_after_window() -> None:
    asyncio.run(_test_anomaly_review_can_be_approved_after_window())


async def _test_anomaly_review_can_be_approved_after_window() -> None:
    revision = _revision()
    transitions = RevisionTransitions(FakeRevisionWrites(revision))

    settled = await transitions.settle(revision, datetime.now(UTC))
    reviewing = await transitions.start_anomaly_review(settled)
    approved = await transitions.auto_approve(reviewing)

    assert approved.status == RevisionStatus.APPROVED


def test_anomaly_review_requires_settling_state() -> None:
    revision = _revision(RevisionStatus.APPROVED)
    transitions = RevisionTransitions(FakeRevisionWrites(revision))

    with pytest.raises(InvalidRevisionTransitionError):
        asyncio.run(transitions.start_anomaly_review(revision))
