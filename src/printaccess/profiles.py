"""Profiles of the installed Bambu Studio: find them, resolve inheritance. Never writes there.

Own profiles are called by their file name, system profiles by their "name" field;
the other name works as a second name.
"""
import json
import threading
from dataclasses import dataclass
from pathlib import Path

from .printer.credentials import studio_folder

KINDS = ("machine", "process", "filament")


class ProfileError(Exception):
    """args[0] is the profile name."""


@dataclass(frozen=True)
class Material:
    label: str
    type: str
    id: str
    hot: int                 # temperature for unloading and purging
    low: int
    high: int


# Only used if the profiles of Bambu Studio cannot be read
FALLBACK_MATERIALS = (Material("PLA", "PLA", "GFL99", 220, 190, 240),
                      Material("PETG", "PETG", "GFG99", 240, 220, 260))


def first(value):
    """Profile values are text or a list with one entry per extruder."""
    return value[0] if isinstance(value, list) and value else value


class Library:
    def __init__(self, folder=None):
        self._folder = Path(folder or studio_folder())
        self._cache = {}
        self._lock = threading.Lock()   # loaded in the background and used by the windows

    def _index(self, kind):
        """({name: profile}, [(name, profile, own), ...])"""
        with self._lock:
            if kind not in self._cache:
                names, profiles = {}, []
                sources = [(folder, True) for folder in sorted(self._folder.glob(f"user/*/{kind}"))]
                sources.append((self._folder / "system" / "BBL" / kind, False))
                for folder, own in sources:
                    for file in sorted(folder.rglob("*.json")):
                        try:
                            data = json.loads(file.read_text(encoding="utf-8"))
                        except (OSError, ValueError):
                            continue   # one damaged file must not hide all others
                        if not isinstance(data, dict) or not (own or data.get("name")):
                            continue   # helper files such as filament_id_map.json
                        main, second = (file.stem, data.get("name")) if own else (data["name"], file.stem)
                        if main in names:
                            continue
                        profiles.append((main, data, own))
                        for name in (main, second):
                            if name:
                                names.setdefault(name, data)
                self._cache[kind] = names, profiles
            return self._cache[kind]

    def preload(self):
        for kind in KINDS:
            self._index(kind)

    def get(self, kind, name):
        try:
            return self._index(kind)[0][name]
        except KeyError:
            raise ProfileError(name) from None

    def flat(self, kind, name):
        """Complete profile: the command line of Bambu Studio does not resolve inheritance."""
        chain, seen = [], set()
        while name and name not in seen:
            seen.add(name)
            data = self.get(kind, name)
            chain.append(data)
            name = data.get("inherits")
        result = {}
        for data in reversed(chain):
            result.update(data)
        return result

    def system_ancestor(self, kind, name):
        """Nearest selectable system profile in the chain. Bambu Studio checks compatibility with it."""
        seen = set()
        while name and name not in seen:
            seen.add(name)
            data = self.get(kind, name)
            if str(data.get("from", "")).lower() == "system" and data.get("instantiation") == "true":
                return name
            name = data.get("inherits")
        return None

    def names(self, kind, printer=None):
        """Selectable profiles as (own, system); with printer only the ones that fit."""
        own_names, system_names = [], []
        for name, data, own in self._index(kind)[1]:
            if data.get("type", kind) != kind or (not own and data.get("instantiation") != "true"):
                continue
            if printer:
                try:
                    if printer not in self.flat(kind, name).get("compatible_printers", ()):
                        continue
                except ProfileError:
                    continue   # parent profile is missing
            (own_names if own else system_names).append(name)
        return sorted(own_names, key=str.lower), sorted(system_names, key=str.lower)

    def printer_name(self, model_id, nozzle="0.4"):
        """Machine profile for the model id that a printer announces, or None."""
        for name, data, _own in self._index("machine")[1]:
            if data.get("type") == "machine_model" and data.get("model_id") == model_id:
                profile = f"{name} {nozzle} nozzle"
                return profile if profile in self._index("machine")[0] else None
        return None

    def model_name(self, model_id):
        """Name of the printer model that a printer announces, or None."""
        for name, data, _own in self._index("machine")[1]:
            if model_id and data.get("type") == "machine_model" and data.get("model_id") == model_id:
                return name
        return None

    def materials(self, printer):
        """Generic filaments that fit the printer, with their temperatures."""
        result = []
        for name in self.names("filament", printer)[1] if printer else ():
            if not name.startswith("Generic "):
                continue
            data = self.flat("filament", name)
            try:
                result.append(Material(
                    name.removeprefix("Generic ").split(" @")[0], first(data["filament_type"]), data["filament_id"],
                    *(int(first(data[key])) for key in ("nozzle_temperature", "nozzle_temperature_range_low",
                                                        "nozzle_temperature_range_high"))))
            except (KeyError, ValueError, TypeError):
                continue
        return tuple(result) or FALLBACK_MATERIALS
