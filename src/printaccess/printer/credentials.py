"""Read serial number and access code from the Bambu Studio configuration.

Both are secrets: never log them, show them or put them into error messages.
"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path


class CredentialsError(Exception):
    """args[0] is the key of the text for the user."""


@dataclass(frozen=True)
class Credentials:
    serial: str = field(repr=False)
    access_code: str = field(repr=False)


def studio_folder():
    return Path(os.environ["APPDATA"]) / "BambuStudio"


def studio_program_folder():
    # ProgramW6432 first: for a 32-bit Python "ProgramFiles" is the wrong folder.
    program_files = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files"
    return Path(program_files) / "Bambu Studio"


def load(conf=None):
    """All printers Bambu Studio has an access code for."""
    conf = conf or studio_folder() / "BambuStudio.conf"
    try:
        text = conf.read_text(encoding="utf-8", errors="replace")
        # More text follows the JSON object, so cut from the first to the last brace.
        data = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except FileNotFoundError:
        raise CredentialsError("error.no_studio_config") from None
    except (OSError, ValueError):
        # "from None": the original error could quote parts of the file.
        raise CredentialsError("error.bad_studio_config") from None
    codes = {**(data.get("access_code") or {}), **(data.get("user_access_code") or {})}
    printers = [Credentials(serial, code) for serial, code in codes.items() if code]
    if not printers:
        raise CredentialsError("error.no_access_code")
    return printers
