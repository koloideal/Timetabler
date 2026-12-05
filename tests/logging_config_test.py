import json
from pathlib import Path


def test_logging_config_has_dedicated_event_stream_without_duplicates() -> None:
    config = json.loads(Path("secret_data/logger-config.json").read_text())
    assert config["root"]["level"] == "WARNING"
    events = config["loggers"]["events"]
    assert events["level"] == "INFO"
    assert events["propagate"] is False
    assert sorted(events["handlers"]) == ["file", "stderr"]


def test_file_logging_is_rotated_and_detailed() -> None:
    config = json.loads(Path("secret_data/logger-config.json").read_text())
    file_handler = config["handlers"]["file"]
    assert file_handler["class"] == "logging.handlers.RotatingFileHandler"
    assert file_handler["maxBytes"] >= 5_000_000
    assert file_handler["backupCount"] >= 3
    assert "%(name)s" in config["formatters"]["detailed"]["format"]


def test_postgres_dsn_escapes_credentials() -> None:
    from timetabler.infrastructure.config.models import PostgresConfig

    config = PostgresConfig(
        host="db", port=5432, user="user@example", password="p@ss/word", name="timetabler"
    )
    assert config.dsn == (
        "postgresql+asyncpg://user%40example:p%40ss%2Fword@db:5432/timetabler"
    )


def test_secret_config_fields_are_not_exposed_in_repr() -> None:
    from timetabler.infrastructure.config.models import BotConfig, PostgresConfig

    postgres = PostgresConfig("db", 5432, "user", "super-secret-password", "db")
    bot = BotConfig("super-secret-token", 1)
    assert "super-secret-password" not in repr(postgres)
    assert "super-secret-token" not in repr(bot)
