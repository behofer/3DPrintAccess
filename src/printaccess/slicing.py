"""Slice with the command line of the installed Bambu Studio and check the result."""
import ctypes
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import layout, model, options, toolpath
from .printer.credentials import studio_program_folder
from .profiles import ProfileError, first

# These warnings always appear and are harmless.
IGNORED_WARNINGS = ("bed_temperature_too_high_than_filament", "not_support_traditional_timelapse")
_PLATE = re.compile(r"Metadata/plate_(\d+)\.gcode")
DEFAULT_BED = "Textured PEI Plate"
_TOO_NEW = re.compile(r"File Version ([\d.]+) not supported by current cli version")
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
    count: int = 1        # copies of everything in the file
    scale: float = 1.0
    filament_changes: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Sliced:
    """What we know about one plate of a sliced file."""
    file: Path
    printer: str
    filament_type: str
    minutes: int | None
    grams: float | None
    layers: int | None
    parts: int
    outside: bool                 # says Bambu Studio
    warnings: tuple
    plate: int = 1
    plates: int = 1               # in the whole file
    extent: tuple | None = None   # (x0, y0, x1, y1, height) of everything that gets printed
    area: model.Plate | None = None   # what the printer can reach for which this was sliced
    blocked: bool = False         # prints into a corner that the printer needs for itself
    filaments: int = 1            # more than one: the print changes between them
    missing: int = 0              # parts that Bambu Studio silently left out
    size: tuple | None = None     # of one part in mm
    ignored: tuple = ()           # (kind, key) of changed values that Bambu Studio did not use
    newer: str | None = None      # version of Bambu Studio that saved the model, if it is newer than the installed one
    beside: int = 0               # parts that lie next to the plates in the model file
    turned: int = 0               # degrees, because it only fits like that
    rearranged: bool = False      # the arrangement in the file does not fit on this plate
    one_colour: bool = False      # the model has several colours, we print it with one filament


def overhang(extent, area):
    """{side: mm} how far a print goes beyond what the printer can reach. Sides: left, right, front, back, top."""
    if extent is None or area is None:
        return {}
    x0, y0, x1, y1, height = extent
    beyond = {"left": area.x0 - x0, "right": x1 - area.x1, "front": area.y0 - y0, "back": y1 - area.y1,
              "top": height - area.height}
    return {side: round(value, 1) for side, value in beyond.items() if value > 0.05}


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


def _parts(gcode):
    # With a single part Bambu Studio writes no object labels.
    return len(set(re.findall(rb"; start printing object, unique label id: (\d+)", gcode))) or 1


def _head_value(head, pattern):
    match = re.search(pattern, head)
    return match.group(1) if match else None


def _layers(head):
    layers = _head_value(head, r"total layer number: *(\d+)")
    return int(layers) if layers else None


def layers(file, plate=1):
    """Number of layers of a sliced plate. Quick."""
    with zipfile.ZipFile(file) as archive, archive.open(f"Metadata/plate_{plate}.gcode") as stream:
        return _layers(stream.read(4000).decode("utf-8", "replace"))


def inspect(file, expected=None, job=None, **known):
    """[Sliced] for every plate: reads time, weight, limits and warnings from a sliced file.

    expected: number of parts on every plate. job: check that its changes have really been used.
    known: more values for Sliced.
    """
    try:
        with zipfile.ZipFile(file) as archive:
            plates = sorted(int(found[1]) for name in archive.namelist() if (found := _PLATE.fullmatch(name)))
            if not plates:
                raise KeyError
            info = archive.read("Metadata/slice_info.config").decode("utf-8", "replace")
            settings = json.loads(archive.read("Metadata/project_settings.config"))
            try:
                area = model.printable(settings)
            except (KeyError, ValueError, TypeError):
                area = None
            # Bambu Studio silently replaces values it does not know and leaves out settings of other versions.
            ignored = [(kind, key) for kind, changes in (("process", job.changes), ("filament", job.filament_changes))
                       for key, wanted in changes.items() if not options.same(settings.get(key, ""), wanted)
                       ] if job else []
            blocks = {_head_value(block, r'key="index" value="(\d+)"'): block
                      for block in re.findall(r"<plate>.*?</plate>", info, re.S)}
            common = dict(file=Path(file), printer=settings.get("printer_settings_id") or "",
                          filament_type=first(settings.get("filament_type")) or "", plates=len(plates), area=area,
                          ignored=tuple(ignored), **known)
            return [_plate(archive.read(f"Metadata/plate_{plate}.gcode"), blocks.get(str(plate), info),
                           expected[index] if expected and index < len(expected) else 0, area, plate, common)
                    for index, plate in enumerate(plates)]
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        raise SliceError("error.not_sliced", {}) from None


def _plate(gcode, info, expected, area, plate, common):
    head = gcode[:4000].decode("utf-8", "replace")
    time_text = _head_value(head, r"total estimated time: *(.+)")
    grams = _head_value(head, r"total filament weight \[g\] *: *([\d.]+)")
    parts, filaments = _parts(gcode), len(set(re.findall(rb"^M620 S(\d+)A", gcode, re.M)))
    path = toolpath.parse((line.decode("ascii", "replace") for line in io.BytesIO(gcode)), keep=False,
                          zones=area.excluded if area else ())
    return Sliced(
        minutes=_minutes(time_text) if time_text else None, grams=float(grams) if grams else None,
        layers=_layers(head), parts=parts, plate=plate, outside='key="outside" value="true"' in info,
        warnings=tuple(sorted(set(re.findall(r'<warning msg="([^"]+)"', info)) - set(IGNORED_WARNINGS))),
        missing=max(0, expected - parts), extent=path.extent, blocked=path.blocked, filaments=max(1, filaments), **common)


def _use_own_libraries():
    """The packaged program looks for DLLs in its own folder first, and programs it starts inherit that."""
    if getattr(sys, "frozen", False):
        ctypes.windll.kernel32.SetDllDirectoryW(None)


def _call(source, target, folder, bed, newer=None):
    """Run Bambu Studio. Returns its error lines."""
    command = [studio_program(), "--debug", "1", "--curr-bed-type", bed, "--arrange", "0",
               "--orient", "0", "--load-settings", f"{folder / 'machine.json'};{folder / 'process.json'}",
               "--load-filaments", folder / "filament.json", "--slice", "0", "--export-3mf", target,
               *(["--allow-newer-file"] if newer else []), source]
    _use_own_libraries()
    try:
        run = subprocess.run(command, cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError:
        raise SliceError("error.no_studio", {}) from None
    return [line for line in (run.stdout + run.stderr).splitlines()
            if "error" in line.lower() and "[trace]" not in line]


def room(job, library):
    """How many copies of the model fit on one plate. Blocks for some seconds with large models."""
    try:
        area = model.plate(complete_profile(library, "machine", job.printer),
                           complete_profile(library, "process", job.process, job.changes))
        return layout.capacity(layout.load(job.source, job.scale), area)
    except model.ModelError as error:
        raise SliceError(*error.args) from None
    except ProfileError as error:
        raise SliceError("error.profile_missing", {"name": error.args[0]}) from None
    except OSError as error:
        raise SliceError("error.file", {"details": error.strerror or "-"}) from None


def _prepare(job, target, profiles):
    """Write the model as it will be printed. (parts on every plate, values for Sliced)"""
    area = model.plate(profiles["machine"], profiles["process"])
    source, original = layout.load(job.source, job.scale), job.source
    chosen = layout.plan(source, area, job.count)
    known, scale = {}, job.scale
    if job.source.suffix.lower() == ".stl":
        original = target.with_name("original.3mf")
        triangles = model.read_stl(job.source) * job.scale
        model.write_3mf(triangles, original)
        scale = 1.0
        known["size"] = tuple(float(value) for value in np.ptp(triangles.reshape(-1, 3), axis=0))
    colours = layout.write(original, target, source, chosen, profiles["machine"], scale)
    return [len(places) for _number, places in chosen.plates], dict(
        known, beside=source.beside, turned=chosen.turned, rearranged=chosen.rearranged, one_colour=colours)


def run(job, library, folder=None):
    """Slice and check: [Sliced] for every plate. Blocks, so call it on a background thread."""
    folder = folder or output_folder()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{job.source.stem}.gcode.3mf"
    try:
        profiles = {"machine": complete_profile(library, "machine", job.printer),
                    "process": complete_profile(library, "process", job.process, job.changes),
                    "filament": complete_profile(library, "filament", job.filament, job.filament_changes)}
        with tempfile.TemporaryDirectory(prefix="3dprintaccess-") as temporary:
            work = Path(temporary)
            for kind, data in profiles.items():
                (work / f"{kind}.json").write_text(json.dumps(data), encoding="utf-8")
            source, result, newer = work / "model.3mf", work / "sliced.gcode.3mf", None
            expected, known = _prepare(job, source, profiles)
            bed = bed_type(library, profiles["machine"])
            errors = _call(source, result, work, bed)
            refused = None if result.exists() else _TOO_NEW.search("\n".join(errors))
            if refused:   # mostly it works anyway; the user gets a warning with the result
                newer = refused.group(1)
                errors = _call(source, result, work, bed, newer)
            if not result.exists():
                raise SliceError("error.slicing_failed", {"details": "\n".join(errors[-5:]) or "-"})
            shutil.copyfile(result, target)
    except model.ModelError as error:
        raise SliceError(*error.args) from None
    except ProfileError as error:
        raise SliceError("error.profile_missing", {"name": error.args[0]}) from None
    except OSError as error:
        raise SliceError("error.file", {"details": error.strerror or "-"}) from None
    return inspect(target, expected, job, newer=newer, **known)
