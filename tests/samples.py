"""Small made-up files for the tests."""
import json
import struct
import zipfile

from printaccess.profiles import Library

PRINTER = "Bambu Lab A1 mini 0.4 nozzle"


def make_library(folder):
    def write(path, **data):
        file = folder / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data), encoding="utf-8")
    write("system/BBL/machine/a.json", type="machine", name=PRINTER, instantiation="true", nozzle_diameter=["0.4"],
          default_print_profile="Standard", default_filament_profile=["PLA"])
    write("system/BBL/process/a.json", name="A first", instantiation="true", compatible_printers=[PRINTER])
    write("system/BBL/process/b.json", name="Standard", instantiation="true", compatible_printers=[PRINTER],
          layer_height="0.2", sparse_infill_density="15%", wall_loops="2", **{"from": "system"})
    write("system/BBL/filament/a.json", name="PLA", instantiation="true", compatible_printers=[PRINTER])
    return Library(folder)


def make_sliced(file, gcode=None, info="", **settings):
    gcode = gcode or ("; HEADER\n; model printing time: 9m; total estimated time: 1h 15m 31s\n"
                      "; total layer number: 50\n; total filament weight [g] : 2.16\n")
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr("Metadata/plate_1.gcode", gcode)
        archive.writestr("Metadata/plate_1.gcode.md5", "ABC\n")
        archive.writestr("Metadata/slice_info.config", info)
        archive.writestr("Metadata/project_settings.config",
                         json.dumps({"printer_settings_id": PRINTER, "filament_type": ["PETG"], **settings}))
    return file


def box(file, x, y, z):
    """Binary STL of a box, deliberately not at the origin."""
    v = [(a + 100, b - 50, c + 7) for a in (0, x) for b in (0, y) for c in (0, z)]
    faces = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6),
             (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    file.write_bytes(b"\0" * 80 + struct.pack("<I", 12) + b"".join(
        struct.pack("<12fH", 0, 0, 0, *v[a], *v[b], *v[c], 0) for a, b, c in faces))
    return file
