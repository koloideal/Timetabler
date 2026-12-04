import json
import logging.config
from pathlib import Path


def setup_logging(path_to_config: str) -> None:
    config = json.loads(Path(path_to_config).read_bytes())
    for handler in config.get("handlers", {}).values():
        filename = handler.get("filename")
        if filename:
            Path(filename).parent.mkdir(parents=True, exist_ok=True)
    logging.config.dictConfig(config)
