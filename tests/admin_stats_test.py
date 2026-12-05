from datetime import UTC, date, datetime

from timetabler.application.models import DashboardStats, UserStats
from timetabler.domain.revisions import Revision
from timetabler.presentation.messages.admin_stats import format_admin_stats


def stats(**kw) -> DashboardStats:
    errors = kw.pop("errors", 3)
    latency = kw.pop("latency", 33.0)
    poller_age = kw.pop("poller_age", 120.0)
    base = dict(
        total=62, banned=2, notifications_off=5,
        new_24h=1, new_7d=6, active_24h=18, active_7d=41,
        top_groups=[(2123, 14), (2124, 11)],
    )
    base.update(kw)
    return DashboardStats(
        users=UserStats(**base),
        delivery_errors_7d=errors,
        median_latency_seconds=latency,
        poller_age_seconds=poller_age,
    )


def revision() -> Revision:
    return Revision(
        id=59, for_date=date(2026, 11, 28), weekday=5, header=None, content_hash=None,
        group_hashes={}, base_audiences={}, kind="new", changed_groups=[], diff={},
        parent_revision_id=None, status="published", stable_polls=2,
        detected_at=datetime(2026, 11, 27, 11, 25, tzinfo=UTC), settled_at=None, published_at=None,
    )


def test_format_admin_stats_full() -> None:
    text = format_admin_stats(stats(), 1, 2, 2, 3, revision(), "Europe/Minsk")
    # секции с заголовками и древовидными отступами, одна метрика на строку
    assert "<b>👥 Пользователи — 62</b>" in text
    assert "🟢 активные: 18 за 24ч · 41 за 7д" in text
    assert "🆕 новые: 1 за 24ч · 6 за 7д" in text
    assert "2 забанено" in text and "5 без уведомлений" in text
    assert "<b>📡 Рассылка</b>" in text
    assert "чаты 1/2" in text and "каналы 2/3" in text
    assert "ошибки доставки за 7д: 3" in text
    assert "детект → рассылка: медиана 33 с" in text
    assert "<b>⚙️ Система</b>" in text
    assert "💓" in text and "2 мин назад" in text
    assert "#59" in text and "28.11" in text
    assert "27.11 14:25" in text  # UTC+3 Минск
    assert "<b>🎓 Топ групп</b>" in text
    assert "2123 — 14 подписчиков" in text and "2124 — 11 подписчиков" in text
    # последняя строка секции закрывается уголком
    lines = text.splitlines()
    assert any(l.startswith("└") for l in lines)
    assert any(l.startswith("├") for l in lines)


def test_format_admin_stats_minimal() -> None:
    text = format_admin_stats(
        stats(banned=0, notifications_off=0, top_groups=[], latency=None, poller_age=None),
        0, 0, 0, 0, None, "Europe/Minsk",
    )
    assert "забан" not in text
    assert "Топ групп" not in text
    assert "ревизия" not in text
    assert "медиана" not in text
    assert "💓" not in text and "💔" not in text
    assert "<b>👥 Пользователи — 62</b>" in text
    # секция системы без единой строки не показывается вовсе
    assert "⚙️" not in text


def test_format_admin_stats_stale_poller() -> None:
    text = format_admin_stats(
        stats(poller_age=4000.0), 0, 0, 0, 0, None, "Europe/Minsk"
    )
    assert "💔" in text and "ПРОСТОЙ" in text
