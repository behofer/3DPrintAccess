"""Remember the last choices. Contains nothing secret."""
import json
import os
from pathlib import Path


def _file():
    return Path(os.environ["APPDATA"]) / "3DPrintAccess" / "settings.json"


def load():
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(**changes):
    try:
        _file().parent.mkdir(parents=True, exist_ok=True)
        _file().write_text(json.dumps({**load(), **changes}, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass   # only convenience
