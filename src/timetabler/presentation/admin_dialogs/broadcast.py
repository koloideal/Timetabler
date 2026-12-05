import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, cast
from zoneinfo import ZoneInfo

from aiogram import F
from aiogram.fsm.state import State
from aiogram.types import CallbackQuery, Message
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.widgets.kbd import Button, ManagedMultiselect, Multiselect, Row, ScrollingGroup, SwitchTo
from aiogram_dialog.widgets.text import Const, Format
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.config import RevisionsConfig, CreatorConfig
from timetabler.application.mass_broadcast.audience import (
    Audience,
    AudienceMode,
    AudienceService,
    AudienceSpec,
)
from timetabler.application.mass_broadcast.service import MassBroadcastService
from timetabler.application.mass_broadcast.state import BroadcastJob
from timetabler.presentation.messages import fmt_age, section


def _mode_titles() -> dict[AudienceMode, str]:
    return {
        AudienceMode.ALL: "🌐 Все",
        AudienceMode.COURSES: "📚 По курсам",
        AudienceMode.SPECIALTIES: "🎓 По специальностям",
        AudienceMode.GROUPS: "👥 По группам",
        AudienceMode.MIN_GROUPS: "🔢 Больше N групп",
    }


def _pick_hints() -> dict[AudienceMode, str]:
    return {
        AudienceMode.COURSES: "Выберите курсы:",
        AudienceMode.SPECIALTIES: "Выберите специальности:",
        AudienceMode.GROUPS: "Выберите группы:",
    }


def _spec(manager: DialogManager) -> AudienceSpec:
    data = manager.dialog_data
    return AudienceSpec(
        mode=AudienceMode(data.get("bc_mode", AudienceMode.ALL)),
        values=list(data.get("bc_values", [])),
        include_chats=bool(data.get("bc_chats", True)),
    )


async def _label(spec: AudienceSpec, audience_service: AudienceService) -> str:
    chats = "с чатами" if spec.include_chats else "без чатов"
    if spec.mode == AudienceMode.ALL:
        return f"все ({chats})"
    if spec.mode == AudienceMode.MIN_GROUPS:
        n = spec.values[0] if spec.values else "?"
        return f"больше {n} групп в подписках ({chats})"
    names = dict((v, n) for n, v in await audience_service.options(spec.mode))
    picked = ", ".join(
        v if spec.mode == AudienceMode.GROUPS else names.get(v, v) for v in spec.values
    )
    kind = {AudienceMode.COURSES: "курсы", AudienceMode.SPECIALTIES: "специальности", AudienceMode.GROUPS: "группы"}[spec.mode]
    return f"{kind}: {picked} ({chats})"


def _is_creator(manager: DialogManager, config: CreatorConfig) -> bool:
    user = manager.middleware_data.get("event_from_user")
    return bool(user and user.id == config.creator_id)


def _job_text(job: BroadcastJob, tz: str) -> str:
    local_tz = ZoneInfo(tz)
    now = datetime.now(UTC)
    end = job.finished_at or now
    seconds = int((end - job.started_at).total_seconds())
    head = f"<b>📣 Рассылка #{job.id}</b>"
    if job.running and not job.sending:
        run_at = job.scheduled_for or now
        local = run_at.astimezone(local_tz)
        left = max(int((run_at - now).total_seconds()), 0)
        return "\n\n".join([
            f"{head} · 🕐 запланирована на {local.strftime('%d.%m в %H:%M')}",
            f"<b>Аудитория:</b> {job.label}",
            section("📊 Очередь", [
                f"получателей: {job.total}",
                f"до запуска: {fmt_age(left)}",
            ]),
        ])
    pct = int(job.done / job.total * 100) if job.total else 100
    bar = "▓" * (pct // 10) + "░" * (10 - pct // 10)
    if job.running:
        state = "🟢 идёт"
    elif job.cancelled:
        state = "⛔ остановлена"
    else:
        state = "✅ завершена"
    rows = [
        f"{bar} {pct}% · {job.done}/{job.total}",
        f"✅ доставлено: {job.sent}",
        f"🚫 заблокировали: {job.blocked}",
        f"❌ ошибки: {job.failed}",
    ]
    skipped = job.total - job.done
    if skipped:
        rows.append(f"⏭ не отправлено: {skipped}")
    rows.append(f"⏱ время: {fmt_age(seconds)}")
    return "\n\n".join([
        f"{head} · {state}",
        f"<b>Аудитория:</b> {job.label}",
        section("📊 Прогресс", rows),
    ])


class _BroadcastSG(Protocol):
    main: State
    bc_menu: State
    bc_pick: State
    bc_min_input: State
    bc_compose: State
    bc_confirm: State
    bc_status: State
    bc_schedule: State


def build_broadcast_windows(sg: _BroadcastSG) -> list[Window]:
    def mode_handler(
        mode: str,
    ) -> Callable[
        [CallbackQuery, Button, DialogManager], Awaitable[None]
    ]:
        async def handler(
            call: CallbackQuery, button: Button, manager: DialogManager
        ) -> None:
            manager.dialog_data["bc_mode"] = mode
            manager.dialog_data["bc_values"] = list[int]()
            if mode == AudienceMode.ALL:
                await manager.switch_to(sg.bc_compose)
                return
            if mode == AudienceMode.MIN_GROUPS:
                await manager.switch_to(sg.bc_min_input)
                return
            ms_reset = cast(ManagedMultiselect[str], manager.find("bc_pick_ms"))
            await ms_reset.widget.reset_checked(manager.event, manager)
            await manager.switch_to(sg.bc_pick)

        return handler

    async def on_toggle_chats(
        call: CallbackQuery, button: Button, manager: DialogManager
    ) -> None:
        manager.dialog_data["bc_chats"] = not manager.dialog_data.get("bc_chats", True)

    @inject
    async def get_menu_data(
        dialog_manager: DialogManager,
        mass_service: FromDishka[MassBroadcastService],
        **kwargs: Any,
    ) -> dict[str, Any]:
        include = bool(dialog_manager.dialog_data.get("bc_chats", True))
        job = mass_service.latest()
        return {
            "chats_btn": "💬 Групповые чаты: ✅ вкл" if include else "💬 Групповые чаты: ⬜ выкл",
            "has_job": job is not None,
            "job_btn": (
                f"📊 Рассылка #{job.id}: {job.done}/{job.total}" if job else ""
            ),
        }

    @inject
    async def get_pick_data(
        dialog_manager: DialogManager,
        audience_service: FromDishka[AudienceService],
        **kwargs: Any,
    ) -> dict[str, Any]:
        mode = dialog_manager.dialog_data.get("bc_mode", AudienceMode.GROUPS)
        options = await audience_service.options(mode)
        return {
            "pick_hint": _pick_hints().get(mode, "Выберите:"),
            "options": options,
            "has_options": bool(options),
            "is_courses": mode == AudienceMode.COURSES,
        }

    async def on_pick_next(
        call: CallbackQuery, button: Button, manager: DialogManager
    ) -> None:
        ms = cast(ManagedMultiselect[str], manager.find("bc_pick_ms"))
        checked = [str(v) for v in ms.get_checked()]
        if not checked:
            await call.answer("❌ Выберите хотя бы один пункт", show_alert=True)
            return
        manager.dialog_data["bc_values"] = checked
        await manager.switch_to(sg.bc_compose)

    async def on_min_groups_input(
        message: Message,
        widget: MessageInput,
        manager: DialogManager,
    ) -> None:
        text = (message.text or "").strip()
        if not text.isdigit():
            await message.answer("❌ Введите целое число, например 3")
            return
        manager.dialog_data["bc_values"] = [text]
        await manager.switch_to(sg.bc_compose)

    async def get_min_input_data(
        dialog_manager: DialogManager, **kwargs: Any
    ) -> dict[str, Any]:
        return {
            "include_chats": bool(
                dialog_manager.dialog_data.get("bc_chats", True)
            )
        }

    @inject
    async def get_audience_data(
        dialog_manager: DialogManager,
        audience_service: FromDishka[AudienceService],
        **kwargs: Any,
    ) -> dict[str, Any]:
        spec = _spec(dialog_manager)
        audience = await audience_service.resolve(spec)
        return {
            "audience": await _label(spec, audience_service),
            "users": len(audience.user_ids),
            "chats": len(audience.chat_ids),
            "can_start": audience.total > 0,
        }

    @inject
    async def on_compose(
        message: Message,
        widget: MessageInput,
        manager: DialogManager,
        config: FromDishka[CreatorConfig],
    ) -> None:
        if not _is_creator(manager, config):
            return
        if message.media_group_id:
            if manager.dialog_data.get("bc_album") != message.media_group_id:
                manager.dialog_data["bc_album"] = message.media_group_id
                manager.dialog_data["bc_src_msgs"] = list[int]()
            cast(list[int], manager.dialog_data["bc_src_msgs"]).append(
                message.message_id
            )
            manager.dialog_data["bc_src_chat"] = message.chat.id
            await manager.switch_to(sg.bc_confirm)
            return
        manager.dialog_data["bc_src_chat"] = message.chat.id
        manager.dialog_data["bc_src_msgs"] = [message.message_id]
        manager.dialog_data.pop("bc_album", None)
        await manager.switch_to(sg.bc_confirm)

    @inject
    async def on_start(
        call: CallbackQuery,
        button: Button,
        manager: DialogManager,
        config: FromDishka[CreatorConfig],
        audience_service: FromDishka[AudienceService],
        mass_service: FromDishka[MassBroadcastService],
    ) -> None:
        if not _is_creator(manager, config):
            return
        data = manager.dialog_data
        if not data.get("bc_src_msgs"):
            await call.answer("❌ Сначала пришлите сообщение", show_alert=True)
            await manager.switch_to(sg.bc_compose)
            return
        if mass_service.active() is not None:
            await call.answer("⏳ Уже идёт другая рассылка", show_alert=True)
            return
        spec = _spec(manager)
        audience: Audience = await audience_service.resolve(spec)
        if audience.total == 0:
            await call.answer("❌ Нет получателей", show_alert=True)
            return
        job = mass_service.start(
            audience, data["bc_src_chat"], list(data["bc_src_msgs"]),
            await _label(spec, audience_service),
        )
        data["bc_job_id"] = job.id
        await call.answer("🚀 Рассылка запущена")
        await manager.switch_to(sg.bc_status)

    @inject
    async def on_schedule_input(
        message: Message,
        widget: MessageInput,
        manager: DialogManager,
        config: FromDishka[CreatorConfig],
        audience_service: FromDishka[AudienceService],
        mass_service: FromDishka[MassBroadcastService],
        revisions_config: FromDishka[RevisionsConfig],
    ) -> None:
        if not _is_creator(manager, config):
            return
        data = manager.dialog_data
        if not data.get("bc_src_msgs"):
            await message.answer("❌ Сначала пришлите сообщение для рассылки")
            await manager.switch_to(sg.bc_compose)
            return
        text = (message.text or "").strip()
        match = re.fullmatch(r"(\d{1,2})[:.](\d{2})", text)
        if not match or int(match.group(1)) > 23 or int(match.group(2)) > 59:
            await message.answer("❌ Время в формате ЧЧ:ММ, например 19:00")
            return
        tz = ZoneInfo(revisions_config.update_timezone)
        now = datetime.now(tz)
        run_at = now.replace(
            hour=int(match.group(1)), minute=int(match.group(2)),
            second=0, microsecond=0,
        )
        if run_at <= now:
            run_at += timedelta(days=1)
        if mass_service.active() is not None or mass_service.scheduled() is not None:
            await message.answer("⏳ Уже идёт или запланирована другая рассылка")
            await manager.switch_to(sg.bc_menu)
            return
        spec = _spec(manager)
        audience: Audience = await audience_service.resolve(spec)
        if audience.total == 0:
            await message.answer("❌ Нет получателей")
            await manager.switch_to(sg.bc_menu)
            return
        job = mass_service.schedule(
            audience, data["bc_src_chat"], list(data["bc_src_msgs"]),
            await _label(spec, audience_service), run_at.astimezone(UTC),
        )
        data["bc_job_id"] = job.id
        await message.answer(
            f"🕐 Рассылка запланирована на {run_at.strftime('%d.%m в %H:%M')}"
        )
        await manager.switch_to(sg.bc_status)

    @inject
    async def get_status_data(
        dialog_manager: DialogManager,
        mass_service: FromDishka[MassBroadcastService],
        revisions_config: FromDishka[RevisionsConfig],
        **kwargs: Any,
    ) -> dict[str, Any]:
        job_id = dialog_manager.dialog_data.get("bc_job_id")
        job = mass_service.get(job_id) if job_id else None
        job = job or mass_service.latest()
        if job is None:
            return {"status_text": "Рассылок ещё не было", "can_stop": False}
        tz = revisions_config.update_timezone
        return {"status_text": _job_text(job, tz), "can_stop": job.running}

    @inject
    async def on_stop(
        call: CallbackQuery,
        button: Button,
        manager: DialogManager,
        mass_service: FromDishka[MassBroadcastService],
    ) -> None:
        job = mass_service.latest()
        if job is not None and mass_service.cancel(job.id):
            await call.answer("⛔ Останавливаю…")
        else:
            await call.answer("Рассылка уже завершена")

    async def on_status_open(
        call: CallbackQuery, button: Button, manager: DialogManager
    ) -> None:
        manager.dialog_data.pop("bc_job_id", None)
        await manager.switch_to(sg.bc_status)

    async def on_refresh(
        call: CallbackQuery, button: Button, manager: DialogManager
    ) -> None:
        await call.answer("🔄")

    mode_titles = _mode_titles()
    return [
        Window(
            Const(
                "<b>📣 Рассылка</b>\n\n"
                "Выберите аудиторию — бот скопирует ваше сообщение "
                "(любого типа) в личку и групповые чаты. Каналы не затрагиваются."
            ),
            Row(
                Button(Const(mode_titles[AudienceMode.ALL]), id="bc_all", on_click=mode_handler(AudienceMode.ALL)),
                Button(Const(mode_titles[AudienceMode.COURSES]), id="bc_courses", on_click=mode_handler(AudienceMode.COURSES)),
            ),
            Button(Const(mode_titles[AudienceMode.SPECIALTIES]), id="bc_specs", on_click=mode_handler(AudienceMode.SPECIALTIES)),
            Row(
                Button(Const(mode_titles[AudienceMode.GROUPS]), id="bc_groups", on_click=mode_handler(AudienceMode.GROUPS)),
                Button(Const(mode_titles[AudienceMode.MIN_GROUPS]), id="bc_min", on_click=mode_handler(AudienceMode.MIN_GROUPS)),
            ),
            Button(Format("{chats_btn}"), id="bc_chats", on_click=on_toggle_chats),
            Button(Format("{job_btn}"), id="bc_job", on_click=on_status_open, when=F["has_job"]),
            SwitchTo(Const("◀️ Назад"), id="bc_back_main", state=sg.main),
            state=sg.bc_menu,
            getter=get_menu_data,
        ),
        Window(
            Format("<b>📣 Рассылка</b>\n\n{pick_hint}", when=F["has_options"]),
            Const("<b>📣 Рассылка</b>\n\nПока нет данных для выбора.", when=~F["has_options"]),
            ScrollingGroup(
                Multiselect(
                    Format("✅ {item[0]}"),
                    Format("⬜ {item[0]}"),
                    id="bc_pick_ms",
                    item_id_getter=lambda x: x[1],
                    items="options",
                    type_factory=str,
                ),
                id="bc_pick_scroll",
                width=2,
                height=8,
                hide_on_single_page=True,
                when=F["is_courses"],
            ),
            ScrollingGroup(
                Multiselect(
                    Format("✅ {item[0]}"),
                    Format("⬜ {item[0]}"),
                    id="bc_pick_ms",
                    item_id_getter=lambda x: x[1],
                    items="options",
                    type_factory=str,
                ),
                id="bc_pick_scroll_wide",
                width=3,
                height=8,
                hide_on_single_page=True,
                when=~F["is_courses"],
            ),
            Button(Const("➡️ Далее"), id="bc_pick_next", on_click=on_pick_next, when=F["has_options"]),
            SwitchTo(Const("◀️ Назад"), id="bc_pick_back", state=sg.bc_menu),
            state=sg.bc_pick,
            getter=get_pick_data,
        ),
        Window(
            Const(
                "<b>📣 Рассылка · больше N групп</b>\n\n"
                "💬 <b>Введите число N</b> — сообщение уйдёт юзерам, у которых "
                "в подписках больше N групп (своя группа тоже считается)."
            ),
            Const(
                " Групповые чаты — с больше чем N группами в настройках.",
                when=F["include_chats"],
            ),
            Const(
                " Групповые чаты выключены в меню рассылки — не получат.",
                when=~F["include_chats"],
            ),
            Const(
                "\n\n<i>Например: 2 — всем, у кого 3+ группы в подписках.</i>"
            ),
            MessageInput(on_min_groups_input, content_types=["text"]),
            SwitchTo(Const("◀️ Назад"), id="bc_min_back", state=sg.bc_menu),
            state=sg.bc_min_input,
            getter=get_min_input_data,
        ),
        Window(
            Format(
                "<b>📣 Рассылка</b>\n\n"
                "<b>Аудитория:</b> {audience}\n"
                "<b>Получатели:</b> 👤 {users} · 💬 {chats}\n\n"
                "✍️ <b>Пришлите сообщение для рассылки</b> — текст, фото, видео, "
                "файл, стикер, голосовое или альбом. Оно уйдёт как есть.\n"
                "<i>Не удаляйте его до конца рассылки.</i>"
            ),
            MessageInput(on_compose),
            SwitchTo(Const("◀️ Назад"), id="bc_compose_back", state=sg.bc_menu),
            state=sg.bc_compose,
            getter=get_audience_data,
        ),
        Window(
            Format(
                "<b>📣 Подтверждение</b>\n\n"
                "<b>Аудитория:</b> {audience}\n"
                "<b>Получатели:</b> 👤 {users} · 💬 {chats}\n\n"
                "Ваше сообщение выше будет скопировано получателям. Запустить?"
            ),
            Button(Const("🚀 Запустить"), id="bc_start", on_click=on_start, when=F["can_start"]),
            SwitchTo(Const("🕐 Запланировать"), id="bc_schedule_btn", state=sg.bc_schedule, when=F["can_start"]),
            SwitchTo(Const("✏️ Другое сообщение"), id="bc_redo", state=sg.bc_compose),
            SwitchTo(Const("❌ Отмена"), id="bc_cancel", state=sg.bc_menu),
            state=sg.bc_confirm,
            getter=get_audience_data,
        ),
        Window(
            Format(
                "<b>🕐 Отложенная рассылка</b>\n\n"
                "<b>Аудитория:</b> {audience}\n"
                "<b>Получатели:</b> 👤 {users} · 💬 {chats}\n\n"
                "💬 <b>Введите время отправки в формате ЧЧ:ММ</b> (например 19:00).\n"
                "<i>Если время сегодня уже прошло — уйдёт завтра. "
                "Рассылка хранится в памяти: рестарт бота её отменит.</i>"
            ),
            MessageInput(on_schedule_input, content_types=["text"]),
            SwitchTo(Const("◀️ Назад"), id="bc_schedule_back", state=sg.bc_confirm),
            state=sg.bc_schedule,
            getter=get_audience_data,
        ),
        Window(
            Format("{status_text}"),
            Button(Const("🔄 Обновить"), id="bc_refresh", on_click=on_refresh),
            Button(Const("⛔ Остановить"), id="bc_stop", on_click=on_stop, when=F["can_stop"]),
            SwitchTo(Const("◀️ В админку"), id="bc_status_back", state=sg.main),
            state=sg.bc_status,
            getter=get_status_data,
        ),
    ]
