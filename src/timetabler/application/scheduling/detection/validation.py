import re
from collections.abc import Iterable
from dataclasses import replace

from timetabler.domain.schedule import LessonFlag, ResolvedLesson, ResolvedTimetable, TimetableEntry


def conflict_groups(snapshot: ResolvedTimetable) -> list[int]:
    return sorted(
        {
            lesson.group_id
            for lesson in snapshot.lessons
            if LessonFlag.CONFLICT in lesson.flags
        }
    )


def only_curator_hours(
    entries: list[TimetableEntry], kur_markers: tuple[str, ...] | list[str]
) -> bool:
    return bool(entries) and all(
        any(marker in entry.subject.lower() for marker in kur_markers)
        for entry in entries
    )


def snapshot_is_sane(
    snapshot: ResolvedTimetable, parent_entries: list[ResolvedLesson]
) -> bool:
    if not snapshot.source_entries:
        return False
    if not parent_entries:
        return True
    old_groups = {entry.group_id for entry in parent_entries}
    new_groups = {entry.group_id for entry in snapshot.source_entries}
    return len(new_groups) >= len(old_groups) * 2 / 3


def normalize_teacher_format(name: str) -> str:
    parts = name.split()
    if len(parts) < 2:
        return name
    tail = parts[-1]
    letters = tail.replace(".", "")
    if not re.fullmatch(r"[А-ЯЁІЎ]{1,2}", letters) or not re.fullmatch(r"[А-ЯЁІЎ.]+", tail):
        return name
    consumed = 1
    if len(letters) == 1 and len(parts) >= 3:
        prev = parts[-2]
        prev_letters = prev.replace(".", "")
        if re.fullmatch(r"[А-ЯЁІЎ]", prev_letters) and re.fullmatch(r"[А-ЯЁІЎ]\.?", prev):
            letters = prev_letters + letters
            consumed = 2
    if len(letters) != 2:
        return name
    head = " ".join(parts[: len(parts) - consumed])
    return f"{head} {letters[0]}.{letters[1]}."


def dedupe_teacher_names(
    entries: list[TimetableEntry],
    directory_names: Iterable[str],
    absent_values: Iterable[str] = (),
) -> list[TimetableEntry]:
    blocked = {value.strip().lower() for value in absent_values}
    counts: dict[str, int] = {}
    by_surname: dict[str, set[str]] = {}
    for entry in entries:
        teacher = entry.teacher
        if not teacher or teacher.strip().lower() in blocked:
            continue
        surname = teacher.split()[0].lower()
        by_surname.setdefault(surname, set()).add(teacher)
        counts[teacher] = counts.get(teacher, 0) + 1

    directory = set(directory_names)
    mapping: dict[str, str] = {}
    for surname, names in by_surname.items():
        if len(names) < 2 or surname == "трус":
            continue
        winner = sorted(
            names,
            key=lambda n: (n not in directory, -counts.get(n, 0), n.lower()),
        )[0]
        for name in names:
            if name != winner:
                mapping[name] = winner

    if not mapping:
        return entries
    return [
        replace(entry, teacher=mapping.get(entry.teacher, entry.teacher))
        if entry.teacher
        else entry
        for entry in entries
    ]
