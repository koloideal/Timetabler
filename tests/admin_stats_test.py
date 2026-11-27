from datetime import date, datetime, timezone

from timetabler.domain.schemas import Revision, UserStats
from timetabler.presentation.admin_dialogs.admin_panel import format_admin_stats


def stats(**kw):
    base = dict(
        total=62, banned=2, notifications_off=5,
        new_24h=1, new_7d=6, active_24h=18, active_7d=41,
        top_groups=[("2123", 14), ("2124", 11)],
    )
    base.update(kw)
    return UserStats(**base)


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


def test_format_admin_stats_minimal():
    text = format_admin_stats(
        stats(banned=0, notifications_off=0, top_groups=[]), 0, 0, 0, 0, None, "Europe/Minsk"
    )
    assert "забан" not in text
    assert "Популярные" not in text
    assert "ревизия" not in text
    assert "Пользователи:</b> 62" in text
