from functools import cache
from pathlib import Path

import yaml


@cache
def settings(section):
    path = Path(__file__).resolve().parent / "configs" / f"{section}.yaml"
    with path.open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)
