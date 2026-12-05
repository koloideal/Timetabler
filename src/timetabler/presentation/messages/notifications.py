import html
from datetime import date

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputRichBlockDetails,
    InputRichBlockDivider,
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichBlockUnion,
    RichBlockTableCell,
    RichTextBold,
    RichTextStrikethrough,
    RichTextUnion,
)

from timetabler.presentation.messages.config import MessagesConfig
from timetabler.application.models import (
    BroadcastReport,
    ChatPinDisabledNotice,
    PublishReport,
    RecipientNotice,
    RevisionXlsxDocument,
)
from timetabler.domain.revisions import DiffLine, Revision, RevisionKind
from timetabler.domain.users import User, UserRole
from timetabler.presentation.messages.diff import render_diff_line


def revision_approval_markup(revision_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Одобрить", callback_data=f"rev:approve:{revision_id}")],
            [InlineKeyboardButton(text="❌ Отклонить", callback_data=f"rev:reject:{revision_id}")],
        ]
    )

from timetabler.application.models import FeedbackNotice, NoticeButton


def channel_approval_buttons(chat_id: int) -> list[list[NoticeButton]]:
    return [
        [NoticeButton(text="✅ Одобрить", callback_data=f"chan:approve:{chat_id}")],
        [NoticeButton(text="❌ Отклонить", callback_data=f"chan:decline:{chat_id}")],
    ]


def group_setup_markup(chat_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⚙️ Настроить", callback_data=f"gchat:setup:{chat_id}"),
                InlineKeyboardButton(text="⏭️ Позже", callback_data="gchat:later"),
            ]
        ]
    )


def new_user_text(user: User) -> str:
    username = f"@{user.username}" if user.username else "—"
    role = (
        "преподаватель" if user.role == UserRole.TEACHER
        else "учащийся" if user.role == UserRole.STUDENT
        else "—"
    )
    extra = (
        f"\n<b>Фамилия:</b> {user.self_teacher}" if user.self_teacher
        else f"\n<b>Группа:</b> {user.main_group}" if user.main_group
        else ""
    )
    return (
        "<b>👤 Новый пользователь</b>\n\n"
        f"<b>Username:</b> {username}\n"
        f"<b>ID:</b> {user.user_id}\n"
        f"<b>Роль:</b> {role}{extra}"
    )


def _diff_row(line: DiffLine) -> list[RichBlockTableCell]:
    pos, old_text, new_text = render_diff_line(line)
    old: RichTextUnion = (
        "—" if old_text is None else RichTextStrikethrough(text=old_text)
    )
    new: RichTextUnion = (
        "—" if new_text is None else RichTextBold(text=new_text)
    )
    return [
        RichBlockTableCell(align="left", valign="middle", text=pos),
        RichBlockTableCell(align="left", valign="middle", text=old),
        RichBlockTableCell(align="left", valign="middle", text=new),
    ]


def _diff_table(lines: list[DiffLine]) -> InputRichBlockTable:
    cells = [
        [
            RichBlockTableCell(align="left", valign="middle", text="Пара", is_header=True),
            RichBlockTableCell(align="left", valign="middle", text="Было", is_header=True),
            RichBlockTableCell(align="left", valign="middle", text="Стало", is_header=True),
        ]
    ]
    max_rows = 40
    shown = lines[:max_rows]
    cells += [_diff_row(line) for line in shown]
    if len(lines) > max_rows:
        cells.append([
            RichBlockTableCell(
                align="left", valign="middle",
                text=f"… и ещё {len(lines) - max_rows}", colspan=3,
            )
        ])
    return InputRichBlockTable(
        cells=cells, is_bordered=True, is_striped=True, is_compact=True,
    )


def _field(label: str, value: str) -> InputRichBlockParagraph:
    return InputRichBlockParagraph(text=[RichTextBold(text=label), f" {value}"])


def _diff_blocks(revision: Revision, is_open: bool) -> list[InputRichBlockUnion]:
    blocks: list[InputRichBlockUnion] = []
    max_groups = 10
    groups = sorted(revision.diff)
    for index, group_id in enumerate(groups[:max_groups]):
        blocks.append(
            InputRichBlockDetails(
                summary=f"🎓 Группа {group_id}",
                blocks=[_diff_table(revision.diff[group_id])],
                is_open=is_open or index == 0,
            )
        )
    if len(groups) > max_groups:
        blocks.append(
            InputRichBlockParagraph(
                text=f"… и ещё {len(groups) - max_groups} групп"
            )
        )
    return blocks


def revision_approval_blocks(
    revision: Revision, config: MessagesConfig
) -> list[InputRichBlockUnion]:
    kind = "новое расписание" if revision.kind == RevisionKind.NEW else "правка"
    weekday = config.weekdays_short[revision.weekday]
    changed = ", ".join(str(g) for g in revision.changed_groups) or "—"
    blocks: list[InputRichBlockUnion] = [
        InputRichBlockSectionHeading(text=f"📝 Ревизия #{revision.id}", size=2),
        _field("📅 День:", f"{revision.for_date.strftime('%d.%m.%Y')} ({weekday})"),
        _field("🏷 Тип:", kind),
        _field("🎓 Группы:", changed),
        *_diff_blocks(revision, False),
        InputRichBlockDivider(),
        InputRichBlockParagraph(text=RichTextBold(text="Опубликовать?")),
    ]
    return blocks


def revision_report_blocks(
    report: PublishReport, config: MessagesConfig
) -> list[InputRichBlockUnion]:
    rev = report.revision
    is_new = rev.kind == RevisionKind.NEW
    weekday = config.weekdays_short[rev.weekday]
    groups = (
        f"все {len(rev.changed_groups)}" if is_new
        else ", ".join(str(g) for g in rev.changed_groups) or "—"
    )
    delivered = (
        f"каналов {report.channels[0]}, чатов {report.chats[0]}, юзеров {report.users[0]}"
    )
    blocks: list[InputRichBlockUnion] = [
        InputRichBlockSectionHeading(
            text=f"📤 {'Новое расписание' if is_new else 'Расписание обновлено'} · #{rev.id}",
            size=2,
        ),
        _field("📅 День:", f"{rev.for_date.strftime('%d.%m.%Y')} ({weekday})"),
        _field("🏷 Тип:", "новое расписание" if is_new else "правка"),
        _field("🎓 Группы:", groups),
    ]
    if rev.header:
        blocks.append(_field("📝 Шапка:", shorten(rev.header, 80)))
    blocks.append(
        _field(
            "⏱ Время:",
            f"{report.age_seconds} с от обнаружения до рассылки, рассылка {report.seconds:.1f} с",
        )
    )
    blocks.append(_field("📬 Доставлено:", delivered))
    if report.failed:
        blocks.append(
            _field(
                "⚠️ Ошибок доставки:",
                f"каналов {report.channels[1]}, чатов {report.chats[1]}, юзеров {report.users[1]}",
            )
        )
    if rev.diff and not is_new:
        total_rows = sum(len(lines) for lines in rev.diff.values())
        blocks += _diff_blocks(rev, total_rows <= 12)
    return blocks


def shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def error_text(title: str, details: str = "") -> str:
    head = f"⚠️ <b>{html.escape(shorten(title, 120))}</b>"
    if not details:
        return head
    return f"{head}\n<code>{html.escape(shorten(details, 500))}</code>"


def chat_recipient_notice_text(notice: RecipientNotice) -> str:
    if isinstance(notice, ChatPinDisabledNotice):
        return (
            f"⚠️ <b>Не смог закрепить расписание в «{html.escape(notice.title)}»</b> — закреп выключен.\n\n"
            "Выдайте мне право «Закрепление сообщений» и включите его снова в «💬 Мои чаты»."
        )
    return (
        f"⚠️ <b>Не смог отправить расписание в «{html.escape(notice.title)}»</b> — рассылка выключена.\n\n"
        "Проверьте, что я состою в чате и могу писать, "
        "затем включите её снова в «💬 Мои чаты»."
    )


def hidden_revision_text(for_date: date, marker: str) -> str:
    day = for_date.strftime("%d.%m.%Y")
    return (
        f"🙈 <b>Расписание на {day} скрыто</b>\n\n"
        f"В шапке таблицы: «{html.escape(marker or 'пусто')}». Сообщения в канале, чатах и ЛС удаляю, "
        f"по кнопкам оно недоступно — видно только тебе.\n"
        f"Как только в шапке снова будет {day}, разошлю расписание заново."
    )


def channel_send_failed_text(chat_id: int) -> str:
    return f"⚠️ <b>Не смог отправить расписание в канал <code>{chat_id}</code></b> — канал отключён."


def revision_xlsx_caption(document: RevisionXlsxDocument) -> str:
    return (
        f"📊 <b>Расписание на {document.for_date.strftime('%d.%m.%Y')}</b>\n"
        f"Обновлено: {document.updated_at.strftime('%d.%m в %H:%M')}\n"
        f"Изменение №{document.change_number}"
    )


def broadcast_report_text(report: BroadcastReport) -> str:
    head = "⛔ Рассылка остановлена" if report.cancelled else "📣 Рассылка завершена"
    lines = [
        f"<b>{head}</b> · #{report.job_id}",
        f"<b>Аудитория:</b> {html.escape(report.audience_label)}",
        f"✅ Доставлено: {report.sent} из {report.total}",
    ]
    if report.blocked:
        lines.append(f"🚫 Заблокировали бота / нет доступа: {report.blocked}")
    if report.failed:
        lines.append(f"❌ Ошибки: {report.failed}")
    if report.skipped:
        lines.append(f"⏭ Не отправлено (остановлена): {report.skipped}")
    lines.append(f"⏱ Время: {report.seconds:.0f} с")
    return "\n".join(lines)


def user_help_text() -> str:
    return (
        "<b>ℹ️ Справка</b>\n\n"
        "Я присылаю расписание пар: в личку по вашим подпискам "
        "и в чаты, куда меня добавили. Когда расписание меняется — "
        "приходит обновление.\n\n"
        "<b>Команды</b>\n"
        "/start — главное меню\n"
        "/help — эта справка\n\n"
        "<b>Меню</b>\n"
        "📅 Сегодня / Завтра — расписание на ближайшие учебные дни\n"
        "🔍 Поиск — занятия по группе, преподавателю или аудитории\n"
        "⭐ Подписки — своя группа, наблюдаемые группы и преподаватели\n"
        "💬 Чаты — настройка чатов, где вы админ\n"
        "✉️ Обратная связь — написать автору бота\n"
        "🔔/🔕 Звук рассылки — обновления со звуком или тихие\n"
    )


def creator_help_text() -> str:
    return (
        "👑 <b>Панель создателя</b>\n\n"
        "/admin — открыть панель управления\n\n"
        "<b>Разделы панели</b>\n"
        "👥 Пользователи — список, блокировка\n"
        "📊 Таблицы — привязка Google-таблиц по дням недели\n"
        "🎓 Группы — номера и алиасы учебных групп\n"
        "📅 Расписание — превью по группам и скачивание XLSX\n"
        "💬 Чаты — подключённые групповые чаты\n"
        "📢 Каналы — модерация каналов, отправка расписания\n"
        "⚙️ Настройки — диапазон, ячейка даты, интервал опроса, "
        "подтверждение рассылки\n\n"
        "Бот сам следит за таблицами: новая версия или правка — "
        "уведомление на одобрение (если включено в настройках) "
        "или сразу рассылка."
    )


def group_help_text() -> str:
    return (
        "<b>ℹ️ Справка</b>\n\n"
        "Я присылаю в этот чат расписание выбранных учебных групп "
        "и присылаю обновления при изменениях.\n\n"
        "Настройка — только в личке: админ группы открывает диалог со мной, "
        "жмёт «💬 Мои чаты» в меню и выбирает этот чат — там группы "
        "расписания, закреп и вкл/выкл рассылки."
    )


def hidden_schedule_note() -> str:
    return "🙈 Скрыто от пользователей — в шапке таблицы невалидная дата"


def feedback_header_text(notice: FeedbackNotice) -> str:
    username = f"@{notice.username}" if notice.username else "—"
    groups = ", ".join(map(str, notice.groups)) if notice.groups else "—"
    teachers = ", ".join(notice.teachers) if notice.teachers else "—"
    role_label = (
        "преподаватель" if notice.role == UserRole.TEACHER
        else "учащийся" if notice.role == UserRole.STUDENT
        else "—"
    )
    return (
        "✉️ <b>Обратная связь</b>\n\n"
        f"<b>От:</b> {username} (id <code>{notice.user_id}</code>)\n"
        f"<b>Роль:</b> {role_label}\n"
        f"<b>Группы:</b> {groups}\n"
        f"<b>Преподаватели:</b> {teachers}\n\n"
        "<i>Ответьте reply на это сообщение — пользователь получит ваш ответ.</i>"
    )


def feedback_ban_buttons(user_id: int) -> list[list[NoticeButton]]:
    return [[NoticeButton(text="🔴 Забанить", callback_data=f"fb:ban:{user_id}")]]


def channel_greeting_text() -> str:
    return "✅ Бот подключён — сюда будет приходить расписание."
