"""Place the parts of a model on one or more plates and write that as a 3MF for Bambu Studio.

We do this ourselves: the automatic arrangement of Bambu Studio throws the arrangement in the file away, needs a
second plate where one is enough, refuses large parts and puts copies only about 1 mm apart.
"""
import json
import math
import re
import zipfile
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from xml.etree import ElementTree

import numpy as np

from . import model
from .model import ModelError

EDGE = 5.0             # free space at the edge of the plate when there are several parts, mm
MAX_PLATES = 30
_ANGLES = range(0, 360, 5)
_DIRECTIONS = np.array([(math.cos(math.radians(angle)), math.sin(math.radians(angle))) for angle in _ANGLES])
_ITEM = re.compile(rb"<item\b[^>]*>")
_PROJECT = "Metadata/project_settings.config"
_PAUSES = "Metadata/custom_gcode_per_layer.xml"
_HEIGHTS = ("Metadata/layer_heights_profile.txt", "Metadata/layer_config_ranges.xml")   # in mm of the original size


@dataclass(frozen=True)
class Part:
    number: int              # of the item in the file
    identifier: str          # of the object
    reach: np.ndarray        # how far it goes in every one of _DIRECTIONS, seen from (0, 0)
    bottom: float
    top: float

    def bounds(self, angle=0):
        """(x0, y0, x1, y1) after turning by this angle around (0, 0)."""
        def reach(direction):
            return float(self.reach[(direction - angle) % 360 // 5])
        return -reach(180), -reach(270), reach(0), reach(90)


@dataclass(frozen=True)
class Source:
    """What is in a model file."""
    parts: tuple
    plates: tuple            # parts of every plate: tuples of positions in parts
    beside: int = 0          # parts that lie next to the plates, so nobody wants to print them
    project: bool = False    # saved by Bambu Studio


@dataclass(frozen=True)
class Place:
    part: Part
    angle: int
    x: float                 # where (0, 0) of the file goes on the plate
    y: float


@dataclass(frozen=True)
class Plan:
    plates: tuple            # (number of the plate in the source, tuple of places)
    turned: int = 0          # degrees, because it only fits like that
    rearranged: bool = False


def _part(number, identifier, triangles):
    corners = triangles.reshape(-1, 3)
    reach = np.array([(corners[:, 0] * x + corners[:, 1] * y).max() for x, y in _DIRECTIONS])
    return Part(number, identifier, reach, float(corners[:, 2].min()), float(corners[:, 2].max()))


def _listed_plates(path):
    """[[(object id, how manieth with this id)]] for every plate, or None if the file does not say."""
    try:
        with zipfile.ZipFile(path) as archive:
            root = ElementTree.fromstring(archive.read(model.SETTINGS))
    except KeyError:
        return None

    def value(entry, key):
        return next((data.get("value") for data in entry.findall("metadata") if data.get("key") == key), None)
    plates = [[(value(entry, "object_id"), int(value(entry, "instance_id") or 0))
               for entry in plate.findall("model_instance")] for plate in root.findall("plate")]
    return plates if any(plates) else None


def load(path, scale=1.0):
    """Source of an STL or 3MF. Raises ModelError. Remembers the last ones: large files take seconds."""
    try:
        state = path.stat()
    except OSError:
        raise ModelError("error.bad_model", {}) from None
    return _load(path, scale, state.st_mtime_ns, state.st_size)


@lru_cache(maxsize=4)
def _load(path, scale, _time, _size):
    if path.suffix.lower() == ".stl":
        return from_triangles(model.read_stl(path) * scale)
    parts = [_part(number, identifier, triangles * scale) for number, identifier, triangles in model.items_3mf(path)]
    if not parts:
        raise ModelError("error.bad_model", {})
    try:
        with zipfile.ZipFile(path) as archive:
            project = _PROJECT in archive.namelist()
        listed = _listed_plates(path)
    except (OSError, ValueError, ElementTree.ParseError, zipfile.BadZipFile):
        raise ModelError("error.bad_model", {}) from None
    if listed is None:
        return Source(tuple(parts), (tuple(range(len(parts))),), project=project)
    seen, names = Counter(), {}
    for position, part in enumerate(parts):
        names[part.identifier, seen[part.identifier]] = position
        seen[part.identifier] += 1
    plates = [tuple(names[name] for name in plate if name in names) for plate in listed]
    plates = tuple(plate for plate in plates if plate)
    if not plates:
        plates = (tuple(range(len(parts))),)
    return Source(tuple(parts), plates, len(parts) - len(set().union(*plates)), project)


def from_triangles(triangles):
    """Source of a file that model.write_3mf() makes from these triangles."""
    corners = triangles.reshape(-1, 3)
    low, high = corners.min(axis=0), corners.max(axis=0)
    centre = np.array([(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]])
    return Source((_part(0, "1", triangles - centre),), ((0,),))


# --- where the parts go ---

def _free(area, alone):
    """(x0, y0, x1, y1) A single part may use the whole plate."""
    edge = area.skirt + (0 if alone else EDGE)
    return area.x0 + edge, area.y0 + edge, area.x1 - edge, area.y1 - edge


def _blocked(area, x, y, width, depth):
    """Does a rectangle with this centre touch a corner in which the printer cannot print?"""
    return any(x - width / 2 < x1 and x + width / 2 > x0 and y - depth / 2 < y1 and y + depth / 2 > y0
               for x0, y0, x1, y1 in area.excluded)


def _brim(area):
    # The automatic brim is mostly missing, and it is not wider than the space we leave anyway.
    return 0 if area.brim_optional else area.brim


def _centres(columns, rows, width, depth, area):
    """Centres of a grid in the middle of the plate, back left first."""
    middle_x, middle_y = (area.x0 + area.x1) / 2, (area.y0 + area.y1) / 2
    step_x, step_y = width + area.gap, depth + area.gap
    return [(middle_x + (column - (columns - 1) / 2) * step_x, middle_y - (row - (rows - 1) / 2) * step_y)
            for row in range(rows) for column in range(columns)]


def _full_grid(width, depth, area):
    """As many centres as possible. The size includes the brim."""
    x0, y0, x1, y1 = _free(area, alone=False)
    columns = int((x1 - x0 + area.gap + 1e-6) // (width + area.gap))
    rows = int((y1 - y0 + area.gap + 1e-6) // (depth + area.gap))
    return [centre for centre in _centres(columns, rows, width, depth, area)
            if not _blocked(area, *centre, width, depth)]


def grid(count, width, depth, area):
    """Centres of the copies on one plate, as close to a square as possible, or None if they do not fit."""
    alone = count == 1
    outer_w, outer_d = width + 2 * _brim(area), depth + 2 * _brim(area)
    x0, y0, x1, y1 = _free(area, alone)
    best = None
    for columns in range(1, count + 1):
        rows = math.ceil(count / columns)
        w, d = columns * (outer_w + area.gap) - area.gap, rows * (outer_d + area.gap) - area.gap
        if w <= x1 - x0 + 1e-6 and d <= y1 - y0 + 1e-6 and (best is None or max(w, d) < best[0]):
            centres = _centres(columns, rows, outer_w, outer_d, area)[:count]
            if not any(_blocked(area, *centre, outer_w, outer_d) for centre in centres):
                best = max(w, d), centres
    if best:
        return best[1]
    centres = _full_grid(outer_w, outer_d, area)     # around a blocked corner
    return centres[:count] if len(centres) >= count else None


def _group_bounds(parts, angle=0):
    bounds = np.array([part.bounds(angle) for part in parts])
    return (*bounds[:, :2].min(axis=0).tolist(), *bounds[:, 2:].max(axis=0).tolist())


def _size(bounds):
    return bounds[2] - bounds[0], bounds[3] - bounds[1]


def _put(parts, angle, bounds, centre):
    """Places of parts that keep their arrangement, with the middle of all at this point."""
    x, y = centre[0] - (bounds[0] + bounds[2]) / 2, centre[1] - (bounds[1] + bounds[3]) / 2
    return tuple(Place(part, angle, x, y) for part in parts)


def _capacity(parts, area):
    """(copies on one plate, angle). Turned by 90 degrees there may be more."""
    def copies(angle):
        width, depth = _size(_group_bounds(parts, angle))
        brim = _brim(area)
        found = len(_full_grid(width + 2 * brim, depth + 2 * brim, area))
        return found or int(grid(1, width, depth, area) is not None)
    return max(((copies(angle), -angle) for angle in (0, 90)))


def _check_height(parts, area):
    height = max(part.top - min(0.0, part.bottom) for part in parts)
    if height > area.height + 1e-3:
        raise ModelError("error.too_high", {"height": round(height, 1), "limit": round(area.height),
                                            "percent": int(area.height / height * 100)})


def _turned(part, area):
    """Angle at which this part fits alone. A long part may fit from corner to corner."""
    for angle in sorted(range(0, 180, 5), key=lambda angle: min(angle, 180 - angle) if angle % 90 else 0):
        if grid(1, *_size(part.bounds(angle)), area):
            return angle
    x0, y0, x1, y1 = _free(area, alone=True)
    brim = 2 * _brim(area)
    # The best angle for the largest part of it that would fit
    factor, width, depth = max((min((x1 - x0 - brim) / width, (y1 - y0 - brim) / depth), width, depth)
                               for width, depth in (_size(part.bounds(angle)) for angle in range(0, 180, 5)))
    width, depth = _size(part.bounds())
    raise ModelError("error.does_not_fit", {
        "width": round(width), "depth": round(depth), "free_width": round(x1 - x0), "free_depth": round(y1 - y0),
        "percent": max(1, min(99, int(factor * 100)))})


def _pack(parts, area):
    """Every part for itself, in rows, on as many plates as it takes: [[Place]]"""
    brim = _brim(area)
    x0, y0, x1, y1 = _free(area, alone=False)
    small, plates = [], []
    for part in parts:
        width, depth = (side + 2 * brim for side in _size(part.bounds()))
        if width <= x1 - x0 and depth <= y1 - y0:
            small.append((depth, width, part))
        else:      # needs a plate for itself
            angle = _turned(part, area)
            bounds = part.bounds(angle)
            plates.append(list(_put([part], angle, bounds, grid(1, *_size(bounds), area)[0])))
    rows = []      # of every plate that is being filled: [plate, x, y, depth of the row]
    for depth, width, part in sorted(small, key=lambda entry: -entry[0]):
        for state in [*rows, None]:
            if state is None:
                state = [[], x0, y0, 0.0]
                rows.append(state)
                plates.append(state[0])
            spot = _spot(state, width, depth, (x0, y0, x1, y1), area)
            if spot:
                state[0].append(*_put([part], 0, part.bounds(), spot))
                break
        else:
            raise ModelError("error.does_not_fit", {
                "width": round(width), "depth": round(depth), "free_width": round(x1 - x0),
                "free_depth": round(y1 - y0), "percent": 99})
    return plates


def _spot(state, width, depth, free, area):
    """Next centre in the rows of this plate or None. Remembers what is used."""
    _plate, x, y, row = state
    x0, _y0, x1, y1 = free
    while y + depth <= y1 + 1e-6:
        while x + width <= x1 + 1e-6:
            centre = x + width / 2, y + depth / 2
            if not _blocked(area, *centre, width, depth):
                state[1:] = [x + width + area.gap, y, max(row, depth)]
                return centre
            x += 1.0
        if not row:
            y += 1.0       # nothing in this row because of a blocked corner
        else:
            y += row + area.gap
        x, row = x0, 0.0
    return None


def capacity(source, area):
    """How many copies of everything fit on one plate. Raises ModelError if there is not even room for one."""
    _check_height(source.parts, area)
    found = min(_capacity([source.parts[number] for number in plate], area)[0] for plate in source.plates)
    if not found:
        plan(source, area)      # explains the reason
    return max(1, found)


def plan(source, area, count=1):
    """Where every part goes. Raises ModelError."""
    _check_height([source.parts[number] for plate in source.plates for number in plate], area)
    plates, turned, rearranged = [], 0, False
    for number, positions in enumerate(source.plates, 1):
        parts = [source.parts[position] for position in positions]
        room, angle = _capacity(parts, area)
        if room:
            left = count
            angle = 0 if grid(min(count, room), *_size(_group_bounds(parts)), area) else -angle
            bounds = _group_bounds(parts, angle)
            while left > 0:
                centres = grid(min(left, room), *_size(bounds), area)
                plates.append((number, tuple(place for centre in centres
                                             for place in _put(parts, angle, bounds, centre))))
                left -= room
        else:
            packed = _pack(parts * count, area)
            plates += [(number, tuple(places)) for places in packed]
            rearranged = rearranged or len(parts) > 1
            turned = turned or next((place.angle for places in packed for place in places if place.angle), 0)
        if len(plates) > MAX_PLATES:
            raise ModelError("error.too_many_plates", {"limit": MAX_PLATES})
    return Plan(tuple(plates), turned, rearranged)


# --- writing ---

def _origin(index, count, area):
    """Bambu Studio puts the plates next to each other, with a gap of a fifth."""
    columns = math.ceil(math.sqrt(count))
    return ((index % columns) * (area.x1 - area.x0) * 1.2, -(index // columns) * (area.y1 - area.y0) * 1.2)


def _item(tag, place, origin, unit, lift, scale):
    """The <item> of the file with another position."""
    turn, shift = model.matrix((re.search(rb'\btransform="([^"]*)"', tag) or [b"", b""])[1].decode())
    angle = math.radians(place.angle)
    spin = np.array([[math.cos(angle), math.sin(angle), 0], [-math.sin(angle), math.cos(angle), 0], [0, 0, 1]])
    turn, shift = turn @ spin * scale, shift @ spin * scale
    shift = shift + np.array([place.x + origin[0], place.y + origin[1], lift]) / unit
    numbers = " ".join(f"{value:.9g}" for value in (*turn.ravel(), *shift))
    kept = b" ".join(re.findall(rb'(?:objectid|[\w]+:path)="[^"]*"', tag)).decode()
    return f'<item {kept} transform="{numbers}" printable="1"/>'


def _with_plates(settings, plates):
    """model_settings.config with our plates and everything for the first filament. (text, had it more colours?)"""
    text = settings.decode("utf-8")
    text = re.sub(r"<assemble>.*?</assemble>\s*|<plate>.*?</plate>\s*", "", text, flags=re.S)
    colours = {value for value in re.findall(r'key="extruder" value="(\d+)"', text) if value != "0"}
    text = re.sub(r'(key="extruder" value=")\d+"', r'\g<1>1"', text)
    seen, blocks = Counter(), []
    for number, (_source, places) in enumerate(plates, 1):
        entries = []
        for place in places:
            name = place.part.identifier
            entries.append(f'<model_instance><metadata key="object_id" value="{name}"/>'
                           f'<metadata key="instance_id" value="{seen[name]}"/></model_instance>')
            seen[name] += 1
        blocks.append(f'<plate><metadata key="plater_id" value="{number}"/><metadata key="locked" value="false"/>'
                      f'{"".join(entries)}</plate>')
    return text.replace("</config>", "".join(blocks) + "</config>"), len(colours) > 1


def _pauses(data, plates, scale):
    """Pauses and own G-code of the source for our plates. Without its filament changes: we print with one."""
    text = data.decode("utf-8")
    text = re.sub(r'<layer\b[^>]*\btype="[02]"[^>]*/>\s*', "", text)
    text = re.sub(r'\btop_z="([\d.]+)"', lambda found: f'top_z="{float(found[1]) * scale:.4f}"', text)
    blocks = {int(number): block for block, number in
              re.findall(r'(<plate>\s*<plate_info id="(\d+)"\s*/>.*?</plate>)', text, re.S)}
    ours = "".join(re.sub(r'<plate_info id="\d+"', f'<plate_info id="{number}"', blocks[source])
                   for number, (source, _places) in enumerate(plates, 1) if source in blocks)
    head = text[:text.index("<plate>")] if "<plate>" in text else text
    return head + ours + "</custom_gcodes_per_layer>" if blocks else text


def write(path, target, source, chosen, machine, scale=1.0):
    """Copy the 3MF with the parts in their new places. True if the source uses several colours."""
    whole, plates = model.printable(machine), chosen.plates
    colours = False
    try:
        with zipfile.ZipFile(path) as old, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as new:
            names = old.namelist()
            for name in names:
                if name.startswith("Auxiliaries/") or name.lower().endswith((".png", ".webp", ".jpg", ".gcode", ".md5")):
                    continue
                if scale != 1 and name in _HEIGHTS:
                    continue
                if name.lower().endswith(".model"):
                    data = old.read(name)
                    if b" paint_color=" in data:
                        colours, data = True, re.sub(rb' paint_color="[^"]*"', b"", data)
                    if name == model.MAIN:
                        data = _with_items(data, source, plates, whole, scale)
                elif name == model.SETTINGS:
                    data, several = _with_plates(old.read(name), plates)
                    colours = colours or several
                elif name == _PROJECT:
                    # Bambu Studio would move the parts if the file was made for another plate.
                    data = json.loads(old.read(name))
                    data.update(printable_area=machine["printable_area"], printable_height=machine["printable_height"],
                                bed_exclude_area=machine.get("bed_exclude_area") or [])
                    data = json.dumps(data)
                elif name == _PAUSES:
                    data = _pauses(old.read(name), plates, scale)
                else:
                    data = old.read(name)
                new.writestr(name, data)
            if model.SETTINGS not in names:
                objects = "".join(f'<object id="{name}"><metadata key="extruder" value="1"/></object>'
                                  for name in dict.fromkeys(part.identifier for part in source.parts))
                empty = f'<?xml version="1.0" encoding="UTF-8"?>\n<config>{objects}</config>'
                new.writestr(model.SETTINGS, _with_plates(empty.encode(), plates)[0])
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        raise ModelError("error.bad_model", {}) from None
    except MemoryError:
        raise ModelError("error.too_detailed", {}) from None
    return colours


def _with_items(data, source, plates, whole, scale):
    start, end = data.rindex(b"<build"), data.rindex(b"</build>")
    tags = _ITEM.findall(data, start)
    unit = model.unit(data[:4000])
    items = []
    for index, (_source, places) in enumerate(plates):
        origin = _origin(index, len(plates), whole)
        # Projects of Bambu Studio may let a part start below the plate on purpose, others just do not care.
        items += [_item(tags[place.part.number], place, origin, unit, 0 if source.project else -place.part.bottom,
                        scale)
                  for place in places]
    return data[:data.index(b">", start) + 1] + "".join(items).encode() + data[end:]
