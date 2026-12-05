from dataclasses import replace
from datetime import date

from aiogram_dialog import DialogManager

from timetabler.presentation.messages.config import MessagesConfig
from timetabler.application.scheduling.browse import (
    lessons_for_teacher,
    unique_lessons,
)
from timetabler.domain.schedule import DaySchedule, LessonKind, ResolvedLesson
from timetabler.domain.users import User, UserRole


def _no_schedule_alert() -> str:
    return (
        "Расписания на этот день пока нет. "
        "Как только появится — пришлю автоматически, жать ничего не надо."
    )


def _onboarding(dialog_manager: DialogManager) -> bool:
    start_data = dialog_manager.start_data
    return bool(
        isinstance(start_data, dict) and start_data.get("onboarding")
    ) and not dialog_manager.dialog_data.get("onboarding_done")


def _user_lessons(day: DaySchedule, user: User) -> list[ResolvedLesson]:
    if user.main_group is not None:
        candidates: list[ResolvedLesson] = day.by_group.get(user.main_group, [])
    else:
        group_ids = set(user.groups)
        candidates = [l for gid in group_ids for l in day.by_group.get(gid, ())]
    return [
        replace(
            l,
            audience=(
                None if l.kind == LessonKind.PE
                else l.audience or day.audiences.get(l.group_id)
            ),
        )
        for l in candidates
        if user.mode_for(l.group_id) == "a"
        or l.subgroup in (None, int(user.mode_for(l.group_id)))
    ]


def _day_btn_label(for_date: date, messages_config: MessagesConfig) -> str:
    weekday = messages_config.weekdays_short[for_date.weekday()]
    return f"📅 {weekday}, {for_date.strftime('%d.%m')}"


def _teacher_lessons(day: DaySchedule, teacher: str) -> list[ResolvedLesson]:
    return [
        replace(
            l,
            audience=(
                None if l.kind == LessonKind.PE
                else l.audience or day.audiences.get(l.group_id)
            ),
        )
        for l in lessons_for_teacher(day, teacher)
    ]


def _schedule_lessons(day: DaySchedule, user: User) -> list[ResolvedLesson]:
    group_lessons = _user_lessons(day, user)
    if user.role == UserRole.TEACHER and user.self_teacher:
        return unique_lessons([*_teacher_lessons(day, user.self_teacher), *group_lessons])
    return group_lessons
