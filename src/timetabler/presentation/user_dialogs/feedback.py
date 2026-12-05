import re

from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.api.entities import ChatEvent
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.widgets.kbd import SwitchTo
from aiogram_dialog.widgets.text import Const
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.administration.feedback import FeedbackService
from timetabler.application.config import CreatorConfig
from timetabler.application.ports.repositories import UserLookupRepository
from timetabler.domain.users import UserRole
from timetabler.presentation.telegram import TelegramNotifier
from timetabler.presentation.user_dialogs.states import UserMenuSG


@inject
async def on_feedback_input(
    message: ChatEvent,
    widget: MessageInput,
    manager: DialogManager,
    user_service: FromDishka[UserLookupRepository],
    notifier: FromDishka[TelegramNotifier],
    config: FromDishka[CreatorConfig],
    feedback_service: FromDishka[FeedbackService],
) -> None:
    if not isinstance(message, Message):
        return
    sender = message.from_user
    if sender is None:
        return
    user = await user_service.get_by_id(sender.id)
    username = f"@{sender.username}" if sender.username else "—"
    groups = ", ".join(map(str, user.groups)) if user and user.groups else "—"
    teachers = ", ".join(user.teachers) if user and user.teachers else "—"
    role_label = (
        "преподаватель" if user is not None and user.role == UserRole.TEACHER
        else "учащийся" if user is not None and user.role == UserRole.STUDENT
        else "—"
    )
    header = (
        "✉️ <b>Обратная связь</b>\n\n"
        f"<b>От:</b> {username} (id <code>{sender.id}</code>)\n"
        f"<b>Роль:</b> {role_label}\n"
        f"<b>Группы:</b> {groups}\n"
        f"<b>Преподаватели:</b> {teachers}\n\n"
        "<i>Ответьте reply на это сообщение — пользователь получит ваш ответ.</i>"
    )
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="🔴 Забанить", callback_data=f"fb:ban:{sender.id}"
            )]
        ]
    )
    try:
        copied = await message.copy_to(config.creator_id)
        await feedback_service.record_copy(copied.message_id, sender.id, message.message_id)
        await notifier.notify_creator(
            header, reply_markup=markup, reply_to_message_id=copied.message_id
        )
    except TelegramAPIError:
        await message.answer("❌ Не удалось отправить — попробуйте позже.")
        return
    await message.answer("✅ Сообщение отправлено автору. Спасибо!")
    await manager.switch_to(UserMenuSG.main)


def resolve_feedback_target(replied: Message) -> int | None:
    text = replied.text or ""
    if "Обратная связь" in text and (m := re.search(r"\(id (\d+)\)", text)):
        return int(m.group(1))
    return None

def build_feedback_windows() -> list[Window]:
    return [
        Window(
            Const(
                "<b>✉️ Обратная связь</b>\n\n"
                "💬 <b>Напишите сообщение автору бота</b> — предложение, "
                "ошибка в расписании, вопрос. Текст, фото, файл — что угодно.\n\n"
                "<i>Сообщение уйдёт автору напрямую.</i>"
            ),
            MessageInput(on_feedback_input),
            SwitchTo(Const("◀️ Назад"), id="feedback_back", state=UserMenuSG.main),
            state=UserMenuSG.feedback,
        ),
    ]
