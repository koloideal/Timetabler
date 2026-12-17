from collections.abc import Iterator
from typing import Any

from aiogram_dialog.widgets.kbd import Button, Select

from timetabler.application.config import SheetsSettingsConfig
from timetabler.application.models import SheetsSettings
from timetabler.presentation.admin_dialogs.settings import (
    build_settings_windows,
    display_setting_value,
    setting_card_copy,
    validate_setting_value,
)
from timetabler.presentation.admin_dialogs.states import AdminPanelSG
from timetabler.presentation.messages.formatting import humanize_seconds


def _walk(widget: Any) -> Iterator[Any]:
    yield widget
    for child in getattr(widget, "buttons", ()) or ():
        yield from _walk(child)

def _cfg() -> SheetsSettingsConfig:
    return SheetsSettingsConfig()


def _settings() -> SheetsSettings:
    return SheetsSettings(
        schedule_range="A1:I200",
        date_cell="A1",
        poll_interval_seconds=180,
        lookahead_poll_seconds=3600,
        require_confirmation=True,
    )


def test_humanize_seconds_picks_largest_clean_units() -> None:
    assert humanize_seconds(45) == "45 сек"
    assert humanize_seconds(180) == "3 мин"
    assert humanize_seconds(3600) == "1 ч"
    assert humanize_seconds(5400) == "1 ч 30 мин"
    assert humanize_seconds(90) == "1 мин 30 сек"


def test_validate_range_normalizes_to_uppercase() -> None:
    cfg = _cfg()
    assert validate_setting_value(cfg.schedule_range_key, "a2:j150", cfg) == ("A2:J150", None)


def test_validate_range_rejects_sheet_name_and_single_cell() -> None:
    cfg = _cfg()
    _, err1 = validate_setting_value(cfg.schedule_range_key, "Лист1!A1:I100", cfg)
    _, err2 = validate_setting_value(cfg.schedule_range_key, "A1", cfg)
    assert err1 is not None
    assert err2 is not None


def test_validate_cell_normalizes_and_rejects_range() -> None:
    cfg = _cfg()
    assert validate_setting_value(cfg.date_cell_key, "b7", cfg) == ("B7", None)
    _, err = validate_setting_value(cfg.date_cell_key, "A1:B2", cfg)
    assert err is not None


def test_validate_interval_enforces_minimum_and_strips_leading_zeros() -> None:
    cfg = _cfg()
    assert validate_setting_value(cfg.poll_interval_key, "0180", cfg) == ("180", None)
    _, err_small = validate_setting_value(cfg.poll_interval_key, "5", cfg)
    _, err_nan = validate_setting_value(cfg.poll_interval_key, "три минуты", cfg)
    assert err_small is not None
    assert err_nan is not None
    value, _ = validate_setting_value(
        cfg.poll_interval_key, str(cfg.min_poll_interval_seconds), cfg
    )
    assert value == str(cfg.min_poll_interval_seconds)


def test_validate_lookahead_uses_interval_rules() -> None:
    cfg = _cfg()
    assert validate_setting_value(cfg.lookahead_poll_key, "3600", cfg) == ("3600", None)


def test_validate_unknown_key_is_error() -> None:
    cfg = _cfg()
    value, err = validate_setting_value("no.such.key", "1", cfg)
    assert value is None
    assert err is not None


def test_card_copy_gives_presets_only_to_intervals() -> None:
    cfg = _cfg()
    assert setting_card_copy(cfg.poll_interval_key, cfg).presets
    assert setting_card_copy(cfg.lookahead_poll_key, cfg).presets
    assert not setting_card_copy(cfg.confirmation_key, cfg).presets
    assert not setting_card_copy(cfg.schedule_range_key, cfg).presets


def test_display_value_humanizes_intervals_and_toggle() -> None:
    cfg = _cfg()
    settings = _settings()
    assert display_setting_value(cfg.poll_interval_key, settings, cfg) == "3 мин"
    assert display_setting_value(cfg.lookahead_poll_key, settings, cfg) == "1 ч"
    assert display_setting_value(cfg.confirmation_key, settings, cfg) == "вкл"
    assert display_setting_value(cfg.schedule_range_key, settings, cfg) == "A1:I200"
    disabled = SheetsSettings("A1:I200", "A1", 180, 3600, False)
    assert display_setting_value(cfg.confirmation_key, disabled, cfg) == "выкл"


def test_settings_windows_cover_list_card_and_input_states() -> None:
    windows = build_settings_windows()
    states = {w.get_state() for w in windows}
    assert AdminPanelSG.sheets_settings in states
    assert AdminPanelSG.setting_card in states
    assert AdminPanelSG.setting_input in states


def test_card_window_has_kind_conditional_widgets() -> None:
    windows = build_settings_windows()
    card = next(w for w in windows if w.get_state() == AdminPanelSG.setting_card)
    widgets = list(_walk(card.keyboard))
    by_id = {getattr(w, "widget_id", None): w for w in widgets}
    assert isinstance(by_id.get("setting_preset"), Select)
    assert isinstance(by_id.get("setting_toggle"), Button)
    assert isinstance(by_id.get("setting_edit"), Button)


def test_input_window_has_no_preset_widgets() -> None:
    windows = build_settings_windows()
    inp = next(w for w in windows if w.get_state() == AdminPanelSG.setting_input)
    ids = {getattr(w, "widget_id", None) for w in _walk(inp.keyboard)}
    assert "setting_preset" not in ids
    assert "back_input" in ids




def test_anomaly_review_setting_validation_allows_zero_and_rejects_too_large() -> None:
    cfg = _cfg()
    assert validate_setting_value(cfg.anomaly_review_key, "0", cfg) == ("0", None)
    assert validate_setting_value(cfg.anomaly_review_key, "0600", cfg) == ("600", None)
    _, err = validate_setting_value(
        cfg.anomaly_review_key, str(cfg.max_anomaly_review_seconds + 1), cfg
    )
    assert err is not None


def test_anomaly_review_setting_is_interval_card_with_presets() -> None:
    cfg = _cfg()
    copy = setting_card_copy(cfg.anomaly_review_key, cfg)
    assert copy.presets
    assert display_setting_value(cfg.anomaly_review_key, _settings(), cfg) == "10 мин"


def test_ordered_settings_include_anomaly_review_before_confirmation() -> None:
    from timetabler.presentation.admin_dialogs.settings import ordered_setting_keys
    cfg = _cfg()
    keys = ordered_setting_keys(cfg)
    assert keys.index(cfg.anomaly_review_key) < keys.index(cfg.confirmation_key)
