"""Read an STL and place copies of it on the plate as a 3MF.

We place the parts ourselves: the automatic arrangement of Bambu Studio refuses large parts
on small plates and puts copies only about 1 mm apart.
"""
import math
import re
import zipfile
from dataclasses import dataclass

import numpy as np

EDGE = 5.0        # free space at the edge of the plate, mm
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


def plate(machine, process):
    """Free space from the complete printer and process profiles."""
    points = [tuple(map(float, point.split("x"))) for point in machine["printable_area"]]
    xs, ys = zip(*points)
    brim = 0.0
    kind = process.get("brim_type", "auto_brim")
    if kind not in ("no_brim", "inner_only"):
        brim = float(process.get("brim_width", 5)) + float(process.get("brim_object_gap", 0))
    loops = int(process.get("skirt_loops", 0))
    skirt = float(process.get("skirt_distance", 0)) + loops * 0.45 if loops else 0.0
    return Plate(min(xs), min(ys), max(xs), max(ys), float(machine["printable_height"]), brim, skirt,
                 brim_optional=kind == "auto_brim")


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


def grid(count, width, depth, area):
    """Centres of the copies, as close to a square as possible."""
    # A brim that may not exist is no reason to refuse a single large part.
    brim = 0 if count == 1 and area.brim_optional else area.brim
    outer_w, outer_d = width + 2 * brim, depth + 2 * brim
    free_w = area.x1 - area.x0 - 2 * area.skirt
    free_d = area.y1 - area.y0 - 2 * area.skirt
    if count > 1:   # a single part may use the whole plate
        free_w, free_d = free_w - 2 * EDGE, free_d - 2 * EDGE
    best = None
    for columns in range(1, count + 1):
        rows = math.ceil(count / columns)
        w, d = columns * (outer_w + GAP) - GAP, rows * (outer_d + GAP) - GAP
        if w <= free_w and d <= free_d and (best is None or max(w, d) < max(best[1:])):
            best = columns, w, d
    if best is None:
        raise ModelError("error.does_not_fit", {
            "count": count, "width": round(outer_w), "depth": round(outer_d),
            "free_width": round(free_w), "free_depth": round(free_d)})
    columns, w, d = best
    left, back = (area.x0 + area.x1 - w) / 2, (area.y0 + area.y1 + d) / 2
    return [(left + outer_w / 2 + (index % columns) * (outer_w + GAP),
             back - outer_d / 2 - (index // columns) * (outer_d + GAP)) for index in range(count)]


def place(source, target, area, count=1, scale=1.0):
    """Write a 3MF with the copies. Returns the size of one part in mm."""
    triangles = read_stl(source) * scale
    corners = triangles.reshape(-1, 3)
    low, high = corners.min(axis=0), corners.max(axis=0)
    size = tuple(float(value) for value in high - low)
    if size[2] > area.height:
        raise ModelError("error.too_high", {"height": round(size[2]), "limit": round(area.height)})
    positions = grid(count, size[0], size[1], area)

    centre = np.array([(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]])
    vertices, index = np.unique(np.round(corners - centre, 5), axis=0, return_inverse=True)
    faces = index.reshape(-1, 3)
    faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
    mesh = "".join(["<mesh><vertices>\n",
                    *(f'<vertex x="{x}" y="{y}" z="{z}"/>\n' for x, y, z in vertices.tolist()),
                    "</vertices><triangles>\n",
                    *(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>\n' for a, b, c in faces.tolist()),
                    "</triangles></mesh>"]).encode()

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _RELS)
        # Written piece by piece: many copies of a large model do not fit into memory.
        with archive.open("3D/3dmodel.model", "w", force_zip64=True) as file:
            file.write(b'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
                       b'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n<resources>\n')
            for number in range(1, count + 1):
                file.write(f'<object id="{number}" name="part_{number}" type="model">'.encode())
                file.write(mesh)
                file.write(b"</object>\n")
            file.write(b"</resources>\n<build>\n")
            for number, (x, y) in enumerate(positions, 1):
                file.write(f'<item objectid="{number}" '
                           f'transform="1 0 0 0 1 0 0 0 1 {x:.3f} {y:.3f} 0"/>\n'.encode())
            file.write(b"</build>\n</model>\n")
    return size


def parts_in_3mf(path):
    """Number of parts on the plate of a 3MF."""
    count, rest = 0, b""
    try:
        with zipfile.ZipFile(path) as archive, archive.open("3D/3dmodel.model") as file:
            while chunk := file.read(1 << 20):
                data = rest + chunk
                rest = data[-5:]
                # the tail is searched again together with the next chunk
                count += len(re.findall(rb"<item\b", data)) - len(re.findall(rb"<item\b", rest))
    except (OSError, KeyError, zipfile.BadZipFile):
        raise ModelError("error.bad_model", {}) from None
    return count or 1
