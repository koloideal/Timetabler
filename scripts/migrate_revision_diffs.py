#!/usr/bin/env python3
"""Recompute legacy text revision diffs as structural diff JSON.

One-off deploy-time data migration. Safe to rerun: rows that already contain
typed diff entries are skipped.
"""

import argparse
import asyncio
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select

from timetabler.domain.revision_diff import compute_diff, new_groups_diff
from timetabler.domain.revisions import RevisionKind
from timetabler.domain.schedule import (LessonFlag, LessonHalf, LessonKind, ParsedTimetable,
                                        ResolvedLesson, ResolvedTimetable, TimetableEntry)
from timetabler.domain.timing import LessonTimingConfig, LessonTimingResolver
from timetabler.infrastructure.config.loader import load_config
from timetabler.infrastructure.database.config import new_engine, new_session_maker
from timetabler.infrastructure.database.dao.revisions_dao import _serialize_diff
from timetabler.infrastructure.database.models import TimetableRevision as OrmRevision
from timetabler.infrastructure.database.models import TimetableRevisionEntry as OrmEntry


def _has_legacy_lines(raw: Any) -> bool:
    if not isinstance(raw, dict):
        return False
    return any(
        isinstance(item, dict) and ("type" not in item or item.get("type") == "legacy")
        for lines in raw.values()
        if isinstance(lines, list)
        for item in lines
    )


def _int_keys(raw: Any) -> dict[int, str]:
    if not isinstance(raw, dict):
        return {}
    return {
        int(key): value
        for key, value in raw.items()
        if isinstance(value, str) and str(key).isdigit()
    }


def _row_to_lesson(row: OrmEntry, for_date) -> ResolvedLesson:
    return ResolvedLesson(
        group_id=row.study_group_id,
        date=for_date,
        position=row.position,
        subgroup=row.subgroup,
        ordinal=row.ordinal or 0,
        slot=row.slot,
        half=LessonHalf(row.half or LessonHalf.FULL.value),
        start=row.start_sec,
        end=row.end_sec,
        kind=LessonKind(row.kind or LessonKind.LESSON.value),
        subject=row.subject,
        teacher=row.teacher,
        audience=row.audience,
        flags=frozenset(LessonFlag(flag) for flag in (row.flags or [])),
        source_time=row.starts_at,
    )


def _reresolve_legacy_entries(
    rows: Sequence[OrmEntry], for_date, timing: LessonTimingResolver
) -> list[ResolvedLesson]:
    lessons = [_row_to_lesson(row, for_date) for row in rows]
    if not lessons or not all(lesson.ordinal == 0 for lesson in lessons):
        return lessons
    parsed = ParsedTimetable(
        entries=[
            TimetableEntry(
                group_id=lesson.group_id,
                date=for_date,
                position=lesson.position,
                subject=lesson.subject,
                teacher=lesson.teacher,
                audience=lesson.audience,
                starts_at=lesson.source_time,
                subgroup=lesson.subgroup,
            )
            for lesson in lessons
        ]
    )
    return timing.resolve(parsed, for_date)


async def _entries(session, revision_id: int, for_date, timing) -> list[ResolvedLesson]:
    result = await session.execute(
        select(OrmEntry)
        .where(OrmEntry.revision_id == revision_id)
        .order_by(OrmEntry.study_group_id, OrmEntry.ordinal, OrmEntry.position)
    )
    return _reresolve_legacy_entries(list(result.scalars().all()), for_date, timing)


async def migrate(config_path: str, dry_run: bool) -> None:
    config = load_config(config_path)
    engine = new_engine(config.postgres.dsn)
    session_maker = new_session_maker(engine)
    timing = LessonTimingResolver(LessonTimingConfig())

    scanned = migrated = 0
    async with session_maker() as session:
        result = await session.execute(select(OrmRevision).order_by(OrmRevision.id))
        revisions = list(result.scalars().all())
        by_id = {revision.id: revision for revision in revisions}

        for revision in revisions:
            if not _has_legacy_lines(revision.diff):
                continue
            scanned += 1
            entries = await _entries(session, revision.id, revision.for_date, timing)
            snapshot = ResolvedTimetable(
                source_entries=[],
                lessons=entries,
                base_audiences=_int_keys(revision.base_audiences),
            )

            if revision.kind == RevisionKind.EDIT.value and revision.parent_revision_id in by_id:
                parent = by_id[revision.parent_revision_id]
                parent_entries = await _entries(session, parent.id, parent.for_date, timing)
                _, diff = compute_diff(
                    parent_entries,
                    _int_keys(parent.base_audiences),
                    snapshot,
                )
            elif revision.kind == RevisionKind.EDIT.value:
                print(f"revision {revision.id}: edit without parent, using group summary")
                diff = new_groups_diff(snapshot)
            else:
                diff = new_groups_diff(snapshot)

            migrated += 1
            print(f"revision {revision.id}: migrated {len(diff)} group diffs")
            if not dry_run:
                revision.diff = _serialize_diff(diff)

        if dry_run:
            await session.rollback()
        else:
            await session.commit()

    await engine.dispose()

    action = "would migrate" if dry_run else "migrated"
    print(f"done: {action} {migrated}, legacy rows scanned {scanned}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="secret_data/config.toml")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(migrate(args.config, args.dry_run))


if __name__ == "__main__":
    main()
