from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from aiogram.types import InlineKeyboardMarkup, InputRichBlockUnion, RichTextItalic, RichTextUnion

from timetabler.presentation.messages.config import MessagesConfig
from timetabler.domain.schedule import DaySchedule
from timetabler.domain.users import SubgroupMode
from timetabler.presentation.messages.notifications import hidden_schedule_note
from timetabler.presentation.messages.timetable_text import (
    build_broadcast_blocks,
    build_channel_blocks,
    format_group_schedule,
    format_group_schedule_body,
    note_blocks,
    subgroup_markup,
)


def group_display_name(day: DaySchedule, group_id: int) -> str:
    alias = day.group_aliases.get(group_id)
    return f"{group_id} — {alias}" if alias else str(group_id)


def schedule_notice(day: DaySchedule, config: MessagesConfig) -> str | None:
    if day.hidden:
        return hidden_schedule_note()
    if day.updated_at is None:
        return None
    moment = day.updated_at.astimezone(ZoneInfo(config.update_timezone))
    return f"Обновлено {moment.strftime('%d.%m в %H:%M')}"


def with_schedule_notice(
    blocks: list[InputRichBlockUnion], day: DaySchedule, config: MessagesConfig
) -> list[InputRichBlockUnion]:
    notice = schedule_notice(day, config)
    return blocks + note_blocks(notice) if notice else blocks


@dataclass
class SchedulePreview:
    blocks: list[InputRichBlockUnion]
    groups: int
    lessons: int


def _part(
    day: DaySchedule,
    group_id: int,
    config: MessagesConfig,
    mode: SubgroupMode = SubgroupMode.ALL,
    is_compact: bool = False,
) -> list[InputRichBlockUnion]:
    return format_group_schedule(
        group_display_name(day, group_id),
        day.audiences.get(group_id),
        day.by_group[group_id],
        config,
        mode,
        is_compact,
    )


def group_messages(
    day: DaySchedule,
    for_date: date,
    groups: Iterable[int],
    config: MessagesConfig,
    mode: SubgroupMode = SubgroupMode.ALL,
    is_compact: bool = False,
) -> list[tuple[list[InputRichBlockUnion], InlineKeyboardMarkup | None]]:
    messages = []
    for group_id in groups:
        if group_id not in day.by_group:
            continue
        markup = subgroup_markup(group_id, for_date, mode) if group_id in day.split else None
        messages.append((
            build_broadcast_blocks(
                for_date, [_part(day, group_id, config, mode, is_compact)], config
            ),
            markup,
        ))
    return messages


def group_content(
    day: DaySchedule,
    for_date: date,
    group_id: int,
    mode: SubgroupMode,
    config: MessagesConfig,
    is_compact: bool = False,
) -> tuple[list[InputRichBlockUnion], InlineKeyboardMarkup | None] | None:
    if group_id not in day.by_group:
        return None
    blocks = build_broadcast_blocks(
        for_date, [_part(day, group_id, config, mode, is_compact)], config
    )
    markup = (
        subgroup_markup(group_id, for_date, mode) if group_id in day.split else None
    )
    return blocks, markup


def preview(
    day: DaySchedule,
    for_date: date,
    config: MessagesConfig,
    group_id: int | None = None,
    mode: SubgroupMode = SubgroupMode.ALL,
    is_compact: bool = False,
) -> SchedulePreview | None:
    group_ids = [group_id] if group_id is not None else sorted(day.by_group)
    group_ids = [g for g in group_ids if g in day.by_group]
    if not group_ids:
        return None
    return SchedulePreview(
        blocks=build_broadcast_blocks(
            for_date,
            [
                _part(day, gid, config, mode, is_compact)
                for gid in group_ids
            ],
            config,
        ),
        groups=len(group_ids),
        lessons=sum(len(day.by_group[gid]) for gid in group_ids),
    )


def channel_blocks(
    day: DaySchedule,
    for_date: date,
    config: MessagesConfig,
    is_compact: bool = False,
) -> list[InputRichBlockUnion]:
    parts = []
    for gid, group_entries in sorted(day.by_group.items()):
        label = group_display_name(day, gid)
        num, sep, alias = label.partition(" — ")
        summary: RichTextUnion = (
            [f"{num}{sep}", RichTextItalic(text=alias)]
            if sep and alias
            else [label]
        )
        if gid in day.updated_groups:
            summary = [*summary, " 🔄"]
        parts.append((
            summary,
            format_group_schedule_body(
                day.audiences.get(gid), group_entries, config,
                is_compact=is_compact,
            ),
        ))
    return build_channel_blocks(for_date, parts, config)
