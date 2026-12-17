from datetime import datetime

from timetabler.application.ports.repositories import RevisionWriteRepository
from timetabler.domain.revisions import Revision, RevisionStatus


class InvalidRevisionTransitionError(RuntimeError):
    pass


class RevisionTransitions:
    def __init__(self, revisions: RevisionWriteRepository) -> None:
        self.revisions = revisions

    async def settle(self, revision: Revision, settled_at: datetime) -> Revision:
        self._require(revision, {RevisionStatus.SETTLING}, "settle")
        return self._finish(
            await self.revisions.mark_settled(revision.id, settled_at),
            revision,
            "settle",
        )

    async def start_anomaly_review(self, revision: Revision) -> Revision:
        self._require(revision, {RevisionStatus.SETTLING}, "start anomaly review")
        return self._finish(
            await self.revisions.mark_anomaly_review(revision.id),
            revision,
            "start anomaly review",
        )

    async def wait_for_approval(self, revision: Revision) -> Revision:
        self._require(
            revision,
            {RevisionStatus.SETTLING, RevisionStatus.ANOMALY_REVIEW},
            "wait for approval",
        )
        return self._finish(
            await self.revisions.mark_pending_approval(revision.id),
            revision,
            "wait for approval",
        )

    async def auto_approve(self, revision: Revision) -> Revision:
        self._require(
            revision,
            {RevisionStatus.SETTLING, RevisionStatus.ANOMALY_REVIEW},
            "auto approve",
        )
        return self._finish(
            await self.revisions.mark_approved(revision.id),
            revision,
            "auto approve",
        )

    async def confirm(self, revision: Revision) -> Revision:
        self._require(revision, {RevisionStatus.PENDING_APPROVAL}, "confirm")
        return self._finish(
            await self.revisions.mark_approved(revision.id),
            revision,
            "confirm",
        )

    async def reject(self, revision: Revision) -> Revision:
        self._require(revision, {RevisionStatus.PENDING_APPROVAL}, "reject")
        return self._finish(
            await self.revisions.mark_rejected(revision.id),
            revision,
            "reject",
        )

    async def publish(self, revision: Revision, published_at: datetime) -> Revision:
        self._require(
            revision,
            {RevisionStatus.APPROVED, RevisionStatus.PUBLISHED},
            "publish",
        )
        return self._finish(
            await self.revisions.mark_published(revision.id, published_at),
            revision,
            "publish",
        )

    def _require(
        self,
        revision: Revision,
        allowed: set[RevisionStatus],
        operation: str,
    ) -> None:
        if revision.status not in allowed:
            allowed_text = ", ".join(sorted(allowed))
            raise InvalidRevisionTransitionError(
                f"cannot {operation} revision #{revision.id} "
                f"from {revision.status}; expected {allowed_text}"
            )

    def _finish(
        self,
        updated: Revision | None,
        revision: Revision,
        operation: str,
    ) -> Revision:
        if updated is None:
            raise InvalidRevisionTransitionError(
                f"revision #{revision.id} disappeared during {operation}"
            )
        return updated
