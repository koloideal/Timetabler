import tomllib

from adaptix import Retort

from timetabler.infrastructure.config.models import Config


def load_config(config_path: str) -> Config:
    with open(config_path, "rb") as config_file:
        return Retort().load(tomllib.load(config_file), Config)
