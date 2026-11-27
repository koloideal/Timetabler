from datetime import date, datetime, timezone

from timetabler.domain.schemas import DashboardStats, Revision, UserStats
from timetabler.presentation.admin_dialogs.admin_panel import format_admin_stats


def stats(**kw):
    errors = kw.pop("errors", 3)
    latency = kw.pop("latency", 33.0)
    poller_age = kw.pop("poller_age", 120.0)
    base = dict(
        total=62, banned=2, notifications_off=5,
        new_24h=1, new_7d=6, active_24h=18, active_7d=41,
        top_groups=[("2123", 14), ("2124", 11)],
    )
    base.update(kw)
    return DashboardStats(
        users=UserStats(**base),
        delivery_errors_7d=errors,
        median_latency_seconds=latency,
        poller_age_seconds=poller_age,
    )


def revision():
    return Revision(
        id=59, for_date=date(2026, 11, 28), weekday=5, header=None, content_hash=None,
        group_hashes={}, base_audiences={}, kind="new", changed_groups=[], diff={},
        parent_revision_id=None, status="published", stable_polls=2,
        detected_at=datetime(2026, 11, 27, 11, 25, tzinfo=timezone.utc), settled_at=None, published_at=None,
    )


def test_format_admin_stats_full():
    text = format_admin_stats(stats(), 1, 2, 2, 3, revision(), "Europe/Minsk")
    assert "Пользователи:</b> 62 (🔴 2 забан., 🔕 5 без увед.)" in text
    assert "Активные:</b> 24ч — 18 · 7д — 41" in text
    assert "Новые:</b> 24ч — 1 · 7д — 6" in text
    assert "Чаты:</b> 1/2" in text
    assert "Каналы:</b> 2/3" in text
    assert "2123 — 14 · 2124 — 11" in text
    assert "#59" in text and "28.11" in text
    assert "27.11 14:25" in text  # UTC+3 Минск
    assert "💓" in text and "2 мин" in text
    assert "медиана 33 с" in text
    assert "Ошибки доставки за 7д:</b> 3" in text


def test_format_admin_stats_minimal():
    text = format_admin_stats(
        stats(banned=0, notifications_off=0, top_groups=[], latency=None, poller_age=None),
        0, 0, 0, 0, None, "Europe/Minsk",
    )
    assert "забан" not in text
    assert "Популярные" not in text
    assert "ревизия" not in text
    assert "медиана" not in text
    assert "💓" not in text and "💔" not in text
    assert "Пользователи:</b> 62" in text


def test_format_admin_stats_stale_poller():
    text = format_admin_stats(
        stats(poller_age=4000.0), 0, 0, 0, 0, None, "Europe/Minsk"
    )
    assert "💔" in text and "простой" in text
