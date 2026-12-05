from datetime import datetime
from zoneinfo import ZoneInfo

from timetabler.application.models import DashboardStats
from timetabler.domain.revisions import Revision
from timetabler.presentation.messages import fmt_age, section


def format_admin_stats(
    stats: DashboardStats,
    active_chats: int,
    total_chats: int,
    enabled_channels: int,
    total_channels: int,
    last_revision: Revision | None,
    tz: str,
    heartbeat_alert_seconds: int = 600,
    now: datetime | None = None,
) -> str:
    users = stats.users
    user_rows = [
        f"🟢 активные: {users.active_24h} за 24ч · {users.active_7d} за 7д",
        f"🆕 новые: {users.new_24h} за 24ч · {users.new_7d} за 7д",
    ]
    flags = []
    if users.banned:
        flags.append(f"🔴 {users.banned} забанено")
    if users.notifications_off:
        flags.append(f"🔕 {users.notifications_off} без уведомлений")
    if flags:
        user_rows.append(" · ".join(flags))

    delivery_rows = [
        f"💬 чаты {active_chats}/{total_chats} · 📢 каналы {enabled_channels}/{total_channels}",
        f"📮 ошибки доставки за 7д: {stats.delivery_errors_7d}",
    ]
    if stats.median_latency_seconds is not None:
        delivery_rows.append(
            f"⏱ детект → рассылка: медиана {int(stats.median_latency_seconds)} с"
        )

    system_rows = []
    if stats.poller_age_seconds is not None:
        age = stats.poller_age_seconds
        if age < heartbeat_alert_seconds:
            system_rows.append(f"💓 опрос таблиц: {fmt_age(age)} назад")
        else:
            system_rows.append(f"💔 опрос таблиц: ПРОСТОЙ {fmt_age(age)}!")
    if last_revision is not None:
        moment = (
            last_revision.published_at
            or last_revision.settled_at
            or last_revision.detected_at
        )
        local = moment.astimezone(ZoneInfo(tz)).strftime("%d.%m %H:%M")
        system_rows.append(
            f"📅 ревизия #{last_revision.id} "
            f"на {last_revision.for_date.strftime('%d.%m')} · {local}"
        )

    sections = [
        section(f"👥 Пользователи — {users.total}", user_rows),
        section("📡 Рассылка", delivery_rows),
        section("⚙️ Система", system_rows),
    ]
    if users.top_groups:
        sections.append(
            section(
                "🎓 Топ групп",
                [f"{g} — {n} подписчиков" for g, n in users.top_groups],
            )
        )
    if users.top_active:
        sections.append(
            section(
                "🔥 Топ активных",
                [
                    f"{name} — 🖱 {clicks} · ▶️ {starts}"
                    for name, clicks, starts in users.top_active
                ],
            )
        )
    stamp = ""
    if now is not None:
        stamp_time = now.astimezone(ZoneInfo(tz))
        stamp = f"\n\n<i>Обновлено: {stamp_time.strftime('%d.%m.%Y %H:%M:%S')}</i>"
    return "\n\n".join(part for part in sections if part) + stamp
