"""Read 3D models (STL and 3MF) and the size of the plate."""
import re
import zipfile
from dataclasses import dataclass
from xml.etree import ElementTree

import numpy as np

from .profiles import first

GAP = 5.0         # between two copies, mm

_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
</Types>"""
_RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>"""


class ModelError(Exception):
    """args: key of the text, values for the text"""


@dataclass(frozen=True)
class Plate:
    x0: float
    y0: float
    x1: float
    y1: float
    height: float
    brim: float = 0.0      # around every part
    skirt: float = 0.0     # around all parts
    brim_optional: bool = False   # automatic brim: at most this wide, often none at all
    excluded: tuple = ()   # (x0, y0, x1, y1): corners in which the printer cannot print
    gap: float = GAP


def _box(points):
    xs, ys = zip(*(map(float, point.split("x")) for point in points))
    return min(xs), min(ys), max(xs), max(ys)


def _boxes(value):
    """Every four points are one rectangle."""
    points = [point for point in value or () if "x" in point]
    return tuple(_box(points[start:start + 4]) for start in range(0, len(points) - 3, 4))


def printable(machine):
    """Everything the printer can reach, from a complete printer profile or the settings of a sliced file."""
    area = _box(machine["printable_area"])
    boxes = [box for box in _boxes(machine.get("bed_exclude_area")) if box[2] > box[0] and box[3] > box[1]]
    return Plate(*area, float(machine["printable_height"]), excluded=tuple(boxes))


def plate(machine, process):
    """Free space for parts, from the complete printer and process profiles."""
    area = printable(machine)
    # With two nozzles each one reaches only a part of the plate. We do not know which one will print.
    reach = [_box(points.split(",")) for points in machine.get("extruder_printable_area") or () if "x" in points]
    x0, y0, x1, y1 = zip((area.x0, area.y0, area.x1, area.y1), *reach)
    brim = 0.0
    kind = process.get("brim_type", "auto_brim")
    if kind not in ("no_brim", "inner_only"):
        brim = float(process.get("brim_width", 5)) + float(process.get("brim_object_gap", 0))
    loops = int(process.get("skirt_loops", 0))
    skirt = float(process.get("skirt_distance", 0)) + loops * 0.45 if loops else 0.0
    # One part after the other: the print head must fit in between.
    gap = GAP
    if process.get("print_sequence") == "by object":
        gap = max(GAP, float(first(machine.get("extruder_clearance_max_radius")) or 75))
    return Plate(max(x0), max(y0), min(x1), min(y1), area.height, brim, skirt, kind == "auto_brim",
                 area.excluded, gap)


def read_stl(path):
    """Array of triangles: (count, 3 corners, 3 coordinates)"""
    data = path.read_bytes()
    count = int.from_bytes(data[80:84], "little")
    if count and len(data) >= 84 + 50 * count and (len(data) == 84 + 50 * count or not data.startswith(b"solid")):
        record = np.dtype([("normal", "<f4", 3), ("corners", "<f4", (3, 3)), ("attribute", "<u2")])
        triangles = np.frombuffer(data, record, count, 84)["corners"].astype(float)
    else:
        numbers = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
        try:
            triangles = np.array(numbers, dtype=float).reshape(-1, 3, 3)
        except ValueError:
            raise ModelError("error.bad_model", {}) from None
    if not len(triangles) or not np.isfinite(triangles).all():
        raise ModelError("error.bad_model", {})
    return triangles


def write_3mf(triangles, target):
    """3MF with one part: centred at the origin, standing on the plate."""
    corners = triangles.reshape(-1, 3)
    low, high = corners.min(axis=0), corners.max(axis=0)
    centre = np.array([(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]])
    vertices, index = np.unique(np.round(corners - centre, 5), axis=0, return_inverse=True)
    faces = index.reshape(-1, 3)
    faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _RELS)
        archive.writestr(MAIN, "".join([
            '<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
            'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n<resources>\n'
            '<object id="1" name="part" type="model"><mesh><vertices>\n',
            *(f'<vertex x="{x}" y="{y}" z="{z}"/>\n' for x, y, z in vertices.tolist()),
            "</vertices><triangles>\n",
            *(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>\n' for a, b, c in faces.tolist()),
            '</triangles></mesh></object>\n</resources>\n<build>\n<item objectid="1"/>\n</build>\n</model>\n']))


_CORE = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
_PATH = "{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}path"
MAIN = "3D/3dmodel.model"
SETTINGS = "Metadata/model_settings.config"      # written by Bambu Studio: names, kinds of parts, plates
MAX_TRIANGLES = 6_000_000       # a 32 bit program has little memory
_UNITS = {"micron": 0.001, "millimeter": 1.0, "centimeter": 10.0, "inch": 25.4, "foot": 304.8, "meter": 1000.0}


def unit(head):
    """Millimetres of one unit, from the beginning of a model file."""
    found = re.search(rb'<model\b[^>]*\bunit="(\w+)"', head)
    return _UNITS.get(found[1].decode(), 1.0) if found else 1.0


def matrix(text):
    """(3 x 3, shift) for row vectors, as the 3MF format defines it."""
    if not text:
        return np.eye(3), np.zeros(3)
    numbers = np.array(text.split(), dtype=float).reshape(4, 3)
    return numbers[:3], numbers[3]


def _read_model(stream):
    """({object id: (triangles or None, [(file or None, id, transform)])}, [build items], unit)"""
    objects, items, unit, number = {}, [], 1.0, -1
    vertices, faces, parts = [], [], []
    for event, element in ElementTree.iterparse(stream, events=("start", "end")):
        tag = element.tag.removeprefix(_CORE)
        if event == "start":
            if tag == "model":
                unit = _UNITS.get(element.get("unit", "millimeter"), 1.0)
            continue
        if tag == "vertex":
            vertices.append((float(element.get("x")), float(element.get("y")), float(element.get("z"))))
        elif tag == "triangle":
            faces.append((int(element.get("v1")), int(element.get("v2")), int(element.get("v3"))))
        elif tag == "component":
            parts.append((element.get(_PATH), element.get("objectid"), matrix(element.get("transform"))))
        elif tag == "object":
            mesh = np.array(vertices)[np.array(faces)] if faces and element.get("type", "model") == "model" else None
            objects[element.get("id")] = mesh, parts
            vertices, faces, parts = [], [], []
        elif tag == "item":
            number += 1
            if element.get("printable", "1") != "0":
                items.append((number, element.get(_PATH), element.get("objectid"), matrix(element.get("transform"))))
        if tag in ("vertex", "triangle", "vertices", "triangles", "mesh", "object"):
            element.clear()
    return objects, items, unit


def _helpers(archive):
    """{(object id, part id)} of parts that are not printed: modifiers, holes, places for and against supports."""
    try:
        root = ElementTree.fromstring(archive.read(SETTINGS))
    except KeyError:
        return set()      # not saved by Bambu Studio
    return {(entry.get("id"), part.get("id")) for entry in root.iter("object") for part in entry.iter("part")
            if part.get("subtype", "normal_part") != "normal_part"}


def items_3mf(path):
    """Yields (number of the item in the file, object id, triangles in mm in place) for everything that gets printed."""
    files = {}

    def load(archive, name):
        name = name.lstrip("/")
        if name not in files:
            with archive.open(name) as stream:
                files[name] = _read_model(stream)
        return files[name]

    def collect(archive, name, identifier, skipped=(), depth=0):
        if depth > 10:      # an object that contains itself
            raise ValueError
        mesh, parts = load(archive, name)[0][identifier]
        if mesh is not None:
            yield mesh
        for other, part, (turn, shift) in parts:
            if part not in skipped:
                for triangles in collect(archive, other or name, part, (), depth + 1):
                    yield triangles @ turn + shift
    try:
        with zipfile.ZipFile(path) as archive:
            _objects, items, unit = load(archive, MAIN)
            helpers = _helpers(archive)
            for number, other, identifier, (turn, shift) in items:
                skipped = {part for owner, part in helpers if owner == identifier}
                found = [(triangles @ turn + shift) * unit
                         for triangles in collect(archive, other or MAIN, identifier, skipped)]
                if found:
                    triangles = np.concatenate(found)
                    if not np.isfinite(triangles).all():
                        raise ValueError
                    yield number, identifier, triangles
    except (OSError, KeyError, ValueError, IndexError, TypeError, ElementTree.ParseError, zipfile.BadZipFile):
        raise ModelError("error.bad_model", {}) from None
    except MemoryError:
        raise ModelError("error.too_detailed", {}) from None


def read_3mf(path):
    """Triangles of everything on the plates, in place, like read_stl()."""
    result, total = [], 0
    for _number, _identifier, triangles in items_3mf(path):
        total += len(triangles)
        if total > MAX_TRIANGLES:
            raise ModelError("error.too_detailed", {})
        result.append(triangles)
    if not result:
        raise ModelError("error.bad_model", {})
    return np.concatenate(result)


def read(path):
    return read_stl(path) if path.suffix.lower() == ".stl" else read_3mf(path)
