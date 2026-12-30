"""Texts in German and English. Every visible or spoken text comes from locales/*.json."""
import ctypes
import json
from pathlib import Path

LOCALES = Path(__file__).parent / "locales"
LANGUAGES = ("de", "en")
_LANG_GERMAN = 0x07

_language = "en"
_texts = {}


def load(language):
    return json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8"))


def system_language():
    """German for a German Windows, English for everything else."""
    primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
    return "de" if primary == _LANG_GERMAN else "en"


def set_language(language):
    global _language, _texts
    _texts = load(language)
    _language = language


def language():
    return _language


def number(value):
    """At most one decimal place, with the decimal sign of the language."""
    text = f"{value:.1f}".removesuffix(".0")
    return text.replace(".", ",") if _language == "de" else text


def has(key):
    return key in _texts


def t(key, **values):
    return _texts[key].format(**values)
