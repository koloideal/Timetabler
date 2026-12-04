from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import time

from timetabler.domain.revisions import (BaseAudienceDiffLine, DiffLine, GroupDiffLine, LessonDiffFacts,
                                         LessonDiffLine)
from timetabler.domain.schedule import ResolvedLesson, ResolvedTimetable, TimetableEntry

_DiffEntry = TimetableEntry | ResolvedLesson
_SrcKey = tuple[str | None, str | None, str | None, time | None]


def _clean(value: object) -> str | None:
    text = " ".join(str(value).split()) if value is not None else ""
    return text or None


def _facts(entry: _DiffEntry) -> LessonDiffFacts:
    raw = entry.source_time if isinstance(entry, ResolvedLesson) else entry.starts_at
    return LessonDiffFacts(
        subject=_clean(entry.subject),
        teacher=_clean(entry.teacher),
        audience=_clean(entry.audience),
        source_time=raw,
        start=entry.start if isinstance(entry, ResolvedLesson) else None,
        end=entry.end if isinstance(entry, ResolvedLesson) else None,
    )


def _src(entry: _DiffEntry) -> _SrcKey:
    facts = _facts(entry)
    return facts.subject, facts.teacher, facts.audience, facts.source_time


@dataclass
class _Row:
    position: int | None
    subgroup: int | None
    src: _SrcKey
    entry: _DiffEntry


def _canon_rows(entries: Sequence[_DiffEntry]) -> list[_Row]:
    by_pos: dict[int | None, list[_DiffEntry]] = {}
    for e in entries:
        by_pos.setdefault(e.position, []).append(e)
    rows: list[_Row] = []
    for pos, items in by_pos.items():
        sg1 = [e for e in items if e.subgroup == 1]
        sg2 = [e for e in items if e.subgroup == 2]
        merge = bool(sg1) and bool(sg2) and Counter(map(_src, sg1)) == Counter(
            map(_src, sg2)
        )
        for e in items:
            if merge and e.subgroup == 2:
                continue
            sub = None if merge and e.subgroup == 1 else e.subgroup
            rows.append(_Row(pos, sub, _src(e), e))
    return rows


def _signature(
    rows: list[_Row],
) -> Counter[tuple[int | None, int | None, _SrcKey]]:
    return Counter((r.position, r.subgroup, r.src) for r in rows)


def _src_changed(old: _SrcKey, new: _SrcKey) -> bool:
    return old != new


def compute_diff(
    old_entries: list[ResolvedLesson],
    old_audiences: dict[int, str],
    snapshot: ResolvedTimetable,
) -> tuple[list[int], dict[int, list[DiffLine]]]:
    old_by_group: dict[int, list[ResolvedLesson]] = {}
    for e in old_entries:
        old_by_group.setdefault(e.group_id, []).append(e)
    new_by_group: dict[int, list[_DiffEntry]] = {}
    for ne in snapshot.lessons:
        new_by_group.setdefault(ne.group_id, []).append(ne)

    diff: dict[int, list[DiffLine]] = {}
    for group_id in sorted(set(old_by_group) | set(new_by_group)):
        lines: list[DiffLine] = []
        old_g = old_by_group.get(group_id)
        new_g = new_by_group.get(group_id)
        if old_g is None and new_g is not None:
            lines.append(GroupDiffLine(None, len(new_g)))
        elif new_g is None and old_g is not None:
            lines.append(GroupDiffLine(len(old_g), None))
        elif old_g is not None and new_g is not None:
            old_rows = _canon_rows(old_g)
            new_rows = _canon_rows(new_g)
            if _signature(old_rows) != _signature(new_rows):
                lines.extend(_row_lines(old_rows, new_rows))
            old_aud = old_audiences.get(group_id)
            new_aud = snapshot.base_audiences.get(group_id)
            if old_aud != new_aud:
                lines.append(BaseAudienceDiffLine(old_aud, new_aud))
        if lines:
            diff[group_id] = lines
    return sorted(diff), diff


def _row_lines(old_rows: list[_Row], new_rows: list[_Row]) -> list[DiffLine]:
    old_map: dict[tuple[int | None, int | None], list[_Row]] = {}
    for r in old_rows:
        old_map.setdefault((r.position, r.subgroup), []).append(r)
    new_map: dict[tuple[int | None, int | None], list[_Row]] = {}
    for r in new_rows:
        new_map.setdefault((r.position, r.subgroup), []).append(r)

    def key_order(k: tuple[int | None, int | None]) -> tuple[bool, int, int]:
        return (k[0] is None, k[0] or 0, k[1] or 0)

    def by_src(r: _Row) -> tuple[str, ...]:
        return tuple(x.isoformat() if isinstance(x, time) else x or "" for x in r.src)

    lines: list[DiffLine] = []
    for key in sorted(set(old_map) | set(new_map), key=key_order):
        olds = sorted(old_map.get(key, []), key=by_src)
        news = sorted(new_map.get(key, []), key=by_src)
        position, subgroup = key
        for old_r, new_r in zip(olds, news):
            if _src_changed(old_r.src, new_r.src):
                lines.append(
                    LessonDiffLine(
                        position, subgroup, _facts(old_r.entry), _facts(new_r.entry)
                    )
                )
        for r in olds[len(news):]:
            lines.append(LessonDiffLine(position, subgroup, _facts(r.entry), None))
        for r in news[len(olds):]:
            lines.append(LessonDiffLine(position, subgroup, None, _facts(r.entry)))
    return lines


def new_groups_diff(snapshot: ResolvedTimetable) -> dict[int, list[DiffLine]]:
    counts: dict[int, int] = {}
    for e in snapshot.lessons:
        counts[e.group_id] = counts.get(e.group_id, 0) + 1
    return {
        g: [GroupDiffLine(None, n)]
        for g, n in sorted(counts.items())
    }
