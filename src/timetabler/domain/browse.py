from collections.abc import Iterable

from timetabler.domain.schemas import DaySchedule, ResolvedLesson


def _all_lessons(day: DaySchedule) -> list[ResolvedLesson]:
    return [l for lessons in day.by_group.values() for l in lessons]


def effective_audience(day: DaySchedule, lesson: ResolvedLesson) -> str | None:
    if lesson.kind == "pe":
        return None
    return lesson.audience or day.audiences.get(lesson.group_id)


# Имя укорочено: летит в callback_data = intent_id\x1D<widget_id>:<item_id>,
# лимит 64 байта суммарно (intent ~7 байт, префикс виджета до ~18)
PE_TEACHER_NAME = "🏃 Физкультура"


def lesson_teacher(lesson: ResolvedLesson) -> str | None:
    """Преподаватель урока; пары физры без препода в таблице
    приписываются общему псевдо-преподу."""
    if lesson.teacher:
        return lesson.teacher
    if lesson.kind == "pe":
        return PE_TEACHER_NAME
    return None


def day_teachers(day: DaySchedule) -> list[str]:
    return sorted(
        {t for l in _all_lessons(day) if (t := lesson_teacher(l))},
        key=str.lower,
    )


def day_audiences(day: DaySchedule) -> list[str]:
    auds = {effective_audience(day, l) for l in _all_lessons(day)}
    return sorted(
        (a for a in auds if a),
        key=lambda s: (not s.isdigit(), int(s) if s.isdigit() else 0, s),
    )


def _uniq_sorted(lessons: Iterable[ResolvedLesson]) -> list[ResolvedLesson]:
    out: list[ResolvedLesson] = []
    seen: set[tuple] = set()
    for l in sorted(
        lessons,
        key=lambda l: (l.start is None, l.start or 0, l.ordinal, l.group_id),
    ):
        key = (l.group_id, l.position, l.subject, l.teacher, l.audience, l.start, l.end)
        if key in seen:
            continue
        seen.add(key)
        out.append(l)
    return out


def lessons_for_teacher(day: DaySchedule, teacher: str) -> list[ResolvedLesson]:
    return _uniq_sorted(
        l for l in _all_lessons(day) if lesson_teacher(l) == teacher
    )


def lessons_for_audience(day: DaySchedule, audience: str) -> list[ResolvedLesson]:
    return _uniq_sorted(
        l for l in _all_lessons(day) if effective_audience(day, l) == audience
    )


# Имена длиннее не влезают в callback_data (64 байта) — окно бы упало
MAX_TEACHER_NAME_BYTES = 39


def merged_teacher_index(
    live: Iterable[str],
    directory: Iterable[str],
    excluded: Iterable[str] = (),
) -> list[str]:
    """Индекс преподавателей = живые дни + постоянная директория,
    без маркеров отсутствия («нет»), пустых и слишком длинных имён."""
    blocked = {t.strip().lower() for t in excluded}
    names = {
        t.strip()
        for t in (*live, *directory)
        if t
        and t.strip()
        and t.strip().lower() not in blocked
        and len(t.strip().encode()) <= MAX_TEACHER_NAME_BYTES
    }
    return sorted(names, key=str.lower)


def _levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _norm(text: str) -> str:
    return text.lower().replace("ё", "е").strip()


def fuzzy_match(query: str, candidates: list[str]) -> list[str]:
    q = _norm(query)
    if not q:
        return list(candidates)
    max_dist = 1 if len(q) <= 5 else 2
    out = []
    for candidate in candidates:
        norm = _norm(candidate)
        if q in norm or _levenshtein(q, norm) <= max_dist:
            out.append(candidate)
            continue
        if any(_levenshtein(q, token) <= max_dist for token in norm.split()):
            out.append(candidate)
    return out

