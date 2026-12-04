import json
from pathlib import Path


def test_logging_config_has_dedicated_event_stream_without_duplicates():
    config = json.loads(Path("secret_data/logger-config.json").read_text())
    assert config["root"]["level"] == "WARNING"
    events = config["loggers"]["events"]
    assert events["level"] == "INFO"
    assert events["propagate"] is False
    assert sorted(events["handlers"]) == ["file", "stderr"]


def test_file_logging_is_rotated_and_detailed():
    config = json.loads(Path("secret_data/logger-config.json").read_text())
    file_handler = config["handlers"]["file"]
    assert file_handler["class"] == "logging.handlers.RotatingFileHandler"
    assert file_handler["maxBytes"] >= 5_000_000
    assert file_handler["backupCount"] >= 3
    assert "%(name)s" in config["formatters"]["detailed"]["format"]
