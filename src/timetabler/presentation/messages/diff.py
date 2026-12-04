from timetabler.domain.revisions import (BaseAudienceDiffLine, DiffLine, GroupDiffLine, LessonDiffFacts,
                                         LessonDiffLine)
from timetabler.presentation.messages.formatting import format_range


def _pos_label(position: int | None, subgroup: int | None) -> str:
    label = "–" if position is None else f"п.{position}"
    if subgroup:
        label += f"/{subgroup}п"
    return label


def _fmt_change_val(label: str, value: object) -> str:
    if value is None:
        return "—"
    return f"ауд. {value}" if label == "ауд." else str(value)


def _lesson_desc(facts: LessonDiffFacts) -> str:
    parts = [facts.subject or "—"]
    if facts.teacher:
        parts.append(facts.teacher)
    if facts.audience:
        parts.append(f"ауд. {facts.audience}")
    if facts.start is not None:
        parts.append(format_range(facts.start, facts.end))
    return " · ".join(parts)


def _time_text(facts: LessonDiffFacts) -> str | None:
    return facts.source_time.strftime("%H:%M") if facts.source_time else None


def _changed_side(
    old: LessonDiffFacts, new: LessonDiffFacts, side: int
) -> str:
    fields = (
        ("предмет", old.subject, new.subject),
        ("препод", old.teacher, new.teacher),
        ("ауд.", old.audience, new.audience),
        ("время", _time_text(old), _time_text(new)),
    )
    return " · ".join(
        _fmt_change_val(label, values[side])
        for label, *values in fields
        if values[0] != values[1]
    )


def render_diff_line(line: DiffLine) -> tuple[str, str | None, str | None]:
    if isinstance(line, LessonDiffLine):
        pos = _pos_label(line.position, line.subgroup)
        if line.old is None:
            return pos, None, _lesson_desc(line.new) if line.new else None
        if line.new is None:
            return pos, _lesson_desc(line.old), None
        return pos, _changed_side(line.old, line.new, 0), _changed_side(line.old, line.new, 1)
    if isinstance(line, GroupDiffLine):
        return (
            "вся группа",
            f"{line.old_count} пар" if line.old_count is not None else None,
            f"{line.new_count} пар" if line.new_count is not None else None,
        )
    if isinstance(line, BaseAudienceDiffLine):
        return (
            "сбор",
            f"ауд. {line.old}" if line.old else None,
            f"ауд. {line.new}" if line.new else None,
        )
    raise TypeError(f"unknown diff line: {type(line)!r}")
