"""Plain text for printer codes, read from the files that Bambu Studio installs.

We do not ship these texts. The files in %APPDATA% are newer than the ones in the program folder.
"""
import json
import os
from functools import lru_cache
from pathlib import Path

from .credentials import studio_folder


def folders():
    program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    return (studio_folder() / "hms", program_files / "Bambu Studio" / "resources" / "hms")


@lru_cache(maxsize=None)
def _table(folder, language, device):
    """{code: text} of one file, empty if the file is missing or damaged."""
    try:
        data = json.loads((folder / f"hms_{language}_{device}.json").read_text(encoding="utf-8"))["data"]
        return {entry["ecode"].upper(): entry["intro"]
                for section in ("device_error", "device_hms")
                for entry in data.get(section, {}).get(language, ())
                if entry.get("ecode") and entry.get("intro")}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def lookup(code, language, device, search=None):
    """Text for a code (8 or 16 hex digits) or None.

    Tries the wanted language first, then the other one: a text in the wrong language
    still helps more than a bare number.
    """
    for wanted in (language, "en" if language == "de" else "de"):
        for folder in search or folders():
            text = _table(folder, wanted, device).get(code)
            if text:
                return text
    return None
