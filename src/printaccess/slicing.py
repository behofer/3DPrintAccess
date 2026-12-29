"""Slice with the command line of the installed Bambu Studio and check the result."""
import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import model
from .printer.credentials import studio_program_folder
from .profiles import ProfileError, first

# These warnings always appear and are harmless.
IGNORED_WARNINGS = ("bed_temperature_too_high_than_filament", "not_support_traditional_timelapse")
PLATE_GCODE = "Metadata/plate_1.gcode"
DEFAULT_BED = "Textured PEI Plate"
_SETTINGS_ID = {"machine": "printer_settings_id", "process": "print_settings_id"}


class SliceError(Exception):
    """args: key of the text, values for the text"""


@dataclass(frozen=True)
class Job:
    source: Path
    printer: str
    process: str
    filament: str
    changes: dict = field(default_factory=dict)   # process values that differ from the profile
    count: int = 1        # STL only
    scale: float = 1.0    # STL only


@dataclass(frozen=True)
class Sliced:
    """What we know about a sliced file."""
    file: Path
    printer: str
    filament_type: str
    minutes: int | None
    grams: float | None
    layers: int | None
    parts: int
    plates: int
    outside: bool
    warnings: tuple
    missing: int = 0              # parts that Bambu Studio silently left out
    size: tuple | None = None     # of one part in mm


def studio_program():
    return studio_program_folder() / "bambu-studio.exe"


def output_folder():
    return Path(os.environ["LOCALAPPDATA"]) / "3DPrintAccess" / "sliced"


def complete_profile(library, kind, name, changes=None):
    """The command line needs complete profiles without inheritance.

    It checks compatibility by "name" for system profiles and by "inherits" for own ones.
    """
    data = library.flat(kind, name)
    ancestor = library.system_ancestor(kind, name)
    if ancestor == name and not changes:
        data.pop("inherits", None)
        data["from"] = "system"
    else:
        data["inherits"] = ancestor or ""
        data["from"] = "User"
    data.update(name=name, instantiation="true")
    data.setdefault("type", kind)   # missing in some profiles of filament makers
    if kind in _SETTINGS_ID:
        data[_SETTINGS_ID[kind]] = name
    data.update(changes or {})
    return data


def bed_type(library, machine):
    try:
        return library.get("machine", machine.get("printer_model", "")).get("default_bed_type") or DEFAULT_BED
    except ProfileError:
        return DEFAULT_BED


def _minutes(text):
    units = {"d": 1440, "h": 60, "m": 1, "s": 1 / 60}
    return round(sum(int(number) * units[unit] for number, unit in re.findall(r"(\d+)\s*([dhms])\b", text)))


def inspect(file, expected_parts=None, size=None):
    """Read time, weight and warnings from a sliced file."""
    try:
        with zipfile.ZipFile(file) as archive:
            names = archive.namelist()
            gcode = archive.read(PLATE_GCODE).decode("utf-8", "replace")
            info = archive.read("Metadata/slice_info.config").decode("utf-8", "replace")
            settings = json.loads(archive.read("Metadata/project_settings.config"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        raise SliceError("error.not_sliced", {}) from None
    head = gcode[:4000]

    def value(pattern):
        match = re.search(pattern, head)
        return match.group(1) if match else None
    time_text = value(r"total estimated time: *(.+)")
    grams, layers = value(r"total filament weight \[g\] *: *([\d.]+)"), value(r"total layer number: *(\d+)")
    # With a single part Bambu Studio writes no object labels.
    parts = len(set(re.findall(r"; start printing object, unique label id: (\d+)", gcode))) or 1
    return Sliced(
        file=Path(file), printer=settings.get("printer_settings_id") or "",
        filament_type=first(settings.get("filament_type")) or "",
        minutes=_minutes(time_text) if time_text else None,
        grams=float(grams) if grams else None, layers=int(layers) if layers else None,
        parts=parts, plates=sum(1 for name in names if re.fullmatch(r"Metadata/plate_\d+\.gcode", name)),
        outside='key="outside" value="true"' in info,
        warnings=tuple(sorted(set(re.findall(r'<warning msg="([^"]+)"', info)) - set(IGNORED_WARNINGS))),
        missing=max(0, (expected_parts or parts) - parts), size=size)


def _use_own_libraries():
    """The packaged program looks for DLLs in its own folder first, and programs it starts inherit that."""
    if getattr(sys, "frozen", False):
        ctypes.windll.kernel32.SetDllDirectoryW(None)


def _call(source, target, folder, bed, arrange):
    """Run Bambu Studio. Returns its error lines."""
    command = [studio_program(), "--debug", "1", "--curr-bed-type", bed, "--arrange", "1" if arrange else "0",
               "--orient", "0", "--load-settings", f"{folder / 'machine.json'};{folder / 'process.json'}",
               "--load-filaments", folder / "filament.json", "--slice", "0", "--export-3mf", target, source]
    _use_own_libraries()
    try:
        run = subprocess.run(command, cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError:
        raise SliceError("error.no_studio", {}) from None
    return [line for line in (run.stdout + run.stderr).splitlines()
            if "error" in line.lower() and "[trace]" not in line]


def run(job, library, folder=None):
    """Slice and check. Blocks, so call it on a background thread."""
    folder = folder or output_folder()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{job.source.stem}.gcode.3mf"
    try:
        profiles = {"machine": complete_profile(library, "machine", job.printer),
                    "process": complete_profile(library, "process", job.process, job.changes),
                    "filament": complete_profile(library, "filament", job.filament)}
        with tempfile.TemporaryDirectory(prefix="3dprintaccess-") as temporary:
            work = Path(temporary)
            for kind, data in profiles.items():
                (work / f"{kind}.json").write_text(json.dumps(data), encoding="utf-8")
            bed, size, result = bed_type(library, profiles["machine"]), None, work / "sliced.gcode.3mf"
            if job.source.suffix.lower() == ".stl":
                source, expected = work / "model.3mf", job.count
                size = model.place(job.source, source, model.plate(profiles["machine"], profiles["process"]),
                                   job.count, job.scale)
                errors = _call(source, result, work, bed, arrange=False)
            else:
                expected = model.parts_in_3mf(job.source)
                errors = _call(job.source, result, work, bed, arrange=True)
                if not result.exists():   # large parts: keep the position from the file
                    errors = _call(job.source, result, work, bed, arrange=False)
            if not result.exists():
                raise SliceError("error.slicing_failed", {"details": "\n".join(errors[-5:]) or "-"})
            target.write_bytes(result.read_bytes())
    except model.ModelError as error:
        raise SliceError(*error.args) from None
    except ProfileError as error:
        raise SliceError("error.profile_missing", {"name": error.args[0]}) from None
    except OSError as error:
        raise SliceError("error.file", {"details": error.strerror or "-"}) from None
    return inspect(target, expected, size)
