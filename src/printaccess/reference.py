"""Pictures of the object that is being printed, so that the AI model knows what it should see. No windows.

For prints of this app the sliced file is kept and drawn: complete, and as it should look after the current layer.
For all other prints the printer has the preview picture of the slicer. Without both there is no picture.
"""
import os
import re
import shutil
import threading
import zipfile
from pathlib import Path

from . import render, slicing, toolpath
from .printer.start import remote_name
from .printer.upload import UploadError

COMPLETE = "drawing of the complete object from four directions: front left, back right, front, top " \
           "(blue: object, orange: supports that are removed later)"
UNTIL_NOW = "drawing of what should be there after the current layer, seen from the front left " \
            "(same colours)"
PREVIEW = "preview picture of the complete object from the slicer"


def folder():
    return Path(os.environ["LOCALAPPDATA"]) / "3DPrintAccess" / "printing"


def keep(file, plate=1):
    """Remember the file of the print that starts now. The folder for sliced files is overwritten by the next one."""
    try:
        folder().mkdir(parents=True, exist_ok=True)
        target = folder() / remote_name(file)
        if file.resolve() != target.resolve():
            shutil.copyfile(file, target)
        (folder() / "plate.txt").write_text(str(plate), encoding="ascii")
        for other in folder().glob("*.gcode.3mf"):
            if other != target:
                other.unlink()
    except OSError:
        pass     # then the description has to do without the drawing


def _plate(file):
    match = re.search(r"plate_(\d+)\.gcode", file)
    return int(match.group(1)) if match else 1


class Finder:
    """Remembers what belongs to the current print. Used by background threads."""

    def __init__(self):
        self._lock = threading.Lock()
        self._key = None
        self._path, self._sheet, self._preview = None, None, None

    def _load(self, connection, status):
        self._path = self._sheet = self._preview = None
        local = folder() / f"{status.job}.gcode.3mf"
        kept = folder() / "plate.txt"
        try:
            # The same name does not have to be the same file.
            plate = int(kept.read_text(encoding="ascii")) if kept.exists() else 1
            if (re.fullmatch(r"[\w-]+", status.job) and local.exists()
                    and slicing.layers(local, plate) == status.layers):
                self._path = toolpath.read(local, plate)
                if len(self._path.segments):
                    self._sheet = render.draw(self._path)
                    return
        except (OSError, KeyError, ValueError, MemoryError, zipfile.BadZipFile, slicing.SliceError,
                toolpath.TooLarge):
            pass
        self._path = None
        if status.job and hasattr(connection, "preview"):
            names = [f"{status.job}.gcode.3mf", f"{status.job}.3mf"]
            own = status.file.rpartition("/")[2]
            if own.endswith(".3mf") and own not in names:
                names.insert(0, own)
            # A name with a line break would be a second command.
            names = [name for name in names if name.isprintable()]
            try:
                self._preview = connection.preview(names, _plate(status.file))
            except UploadError:
                pass

    def pictures(self, connection, status):
        """[(what it is, array or PNG)], possibly empty. Blocks for some seconds, the first time for each print."""
        if status.state not in ("RUNNING", "PAUSE"):     # otherwise the printer still reports the previous job
            return []
        with self._lock:
            key = id(connection), status.job, status.layers
            if key != self._key:
                self._load(connection, status)
                self._key = key
            if self._path is None:
                return [(PREVIEW, self._preview)] if self._preview else []
            result = [(COMPLETE, self._sheet)]
            done = self._path.until(status.layer or 0)
            if len(done.segments):
                result.append((UNTIL_NOW, render.draw(done, (render.CORNER_FRONT,), bounds=self._path.bounds())))
            return result
