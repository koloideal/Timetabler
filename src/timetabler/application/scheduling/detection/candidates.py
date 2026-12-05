from dataclasses import dataclass

from timetabler.application.ports.content_hasher import ContentHasher
from timetabler.application.scheduling.detection.fingerprints import group_hashes
from timetabler.domain.revision_diff import compute_diff, new_groups_diff
from timetabler.domain.revisions import DiffLine, Revision, RevisionKind
from timetabler.domain.schedule import ResolvedLesson, ResolvedTimetable


@dataclass(frozen=True)
class RevisionCandidate:
    kind: RevisionKind
    changed_groups: list[int]
    diff: dict[int, list[DiffLine]]
    parent_revision_id: int | None
    group_hashes: dict[int, str]


def build_revision_candidate(
    snapshot: ResolvedTimetable,
    published: Revision | None,
    parent_entries: list[ResolvedLesson],
    hasher: ContentHasher,
) -> RevisionCandidate | None:
    if published is None:
        return RevisionCandidate(
            kind=RevisionKind.NEW,
            changed_groups=sorted({entry.group_id for entry in snapshot.lessons}),
            diff=new_groups_diff(snapshot),
            parent_revision_id=None,
            group_hashes=group_hashes(snapshot, hasher),
        )
    changed, diff = compute_diff(
        parent_entries, published.base_audiences, snapshot
    )
    if not changed:
        return None
    return RevisionCandidate(
        kind=RevisionKind.EDIT,
        changed_groups=changed,
        diff=diff,
        parent_revision_id=published.id,
        group_hashes=group_hashes(snapshot, hasher),
    )
