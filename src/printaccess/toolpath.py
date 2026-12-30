"""Read the printed lines from the G-code of a sliced file, so that the object can be drawn with its supports."""
import math
import re
import zipfile
from array import array
from dataclasses import dataclass

import numpy as np

from . import render

SURFACE, WALL, SUPPORT = 0.0, 1.0, 2.0
SHORTEST = 0.4              # mm: shorter pieces of a curve are joined
MAX_SEGMENTS = 2_500_000    # a 32 bit program has little memory
SKIPPED = ("Custom", "Flush", "Prime tower", "Skirt", "Undefined")
BESIDE = ("Custom", "Flush", "Undefined")      # the printer does that next to the plate on purpose
_WORD = re.compile(r"([XYZEIJ])(-?\d*\.?\d+)")


class TooLarge(Exception):
    pass


def _arc(x, y, to_x, to_y, i, j, clockwise):
    """Points on the way, without the start."""
    centre_x, centre_y, radius = x + i, y + j, math.hypot(i, j)
    start, end = math.atan2(y - centre_y, x - centre_x), math.atan2(to_y - centre_y, to_x - centre_x)
    turn = (start - end if clockwise else end - start) % (2 * math.pi) or 2 * math.pi
    steps = min(200, max(1, int(turn * radius / 1.0), int(turn / 0.35)))
    for step in range(1, steps):
        angle = start + (-turn if clockwise else turn) * step / steps
        yield centre_x + radius * math.cos(angle), centre_y + radius * math.sin(angle)
    yield to_x, to_y


@dataclass(frozen=True)
class Toolpath:
    segments: np.ndarray       # (count, 7): x, y, x, y, z, layer height, SURFACE, WALL or SUPPORT
    layers: tuple              # number of segments before the end of every layer
    extent: tuple | None = None   # (x0, y0, x1, y1, z) of everything that gets printed, with brim and prime tower
    blocked: bool = False      # something is printed inside one of the given zones

    def until(self, layer):
        """What is there after this layer."""
        if not self.layers:
            return self
        layer = max(0, min(layer, len(self.layers)))
        return Toolpath(self.segments[:self.layers[layer - 1] if layer else 0], self.layers[:layer])

    def bounds(self):
        s = self.segments
        return (np.array([min(s[:, 0].min(), s[:, 2].min()), min(s[:, 1].min(), s[:, 3].min()), 0.0]),
                np.array([max(s[:, 0].max(), s[:, 2].max()), max(s[:, 1].max(), s[:, 3].max()), s[:, 4].max()]))

    def has_support(self):
        return bool((self.segments[:, 6] == SUPPORT).any())

    def chunks(self):
        """Every line as two crossed ribbons: one lies flat, one stands upright."""
        for start in range(0, len(self.segments), render.CHUNK // 4):
            part = self.segments[start:start + render.CHUNK // 4]
            for kind, colour in ((SURFACE, render.PART), (WALL, render.PART), (SUPPORT, render.SUPPORT)):
                chosen = part[part[:, 6] == kind].astype(np.float32)
                if len(chosen):
                    triangles, sideways = _ribbons(chosen)
                    yield triangles, colour, None if kind == SURFACE else sideways


def _ribbons(s, width=0.45):
    """(triangles, direction in which a wall of these lines looks)"""
    along = s[:, 2:4] - s[:, 0:2]
    length = np.maximum(np.linalg.norm(along, axis=1), 1e-6)[:, None]
    side = np.stack([-along[:, 1], along[:, 0]], axis=1) / length * width / 2
    top, bottom = s[:, 4], s[:, 4] - s[:, 5]

    def corner(xy, z):
        return np.column_stack([xy, z])
    a, b = s[:, 0:2], s[:, 2:4]
    quads = ((corner(a - side, top), corner(a + side, top), corner(b + side, top), corner(b - side, top)),
             (corner(a, bottom), corner(a, top), corner(b, top), corner(b, bottom)))
    triangles = np.concatenate([np.stack(corners, axis=1) for one, two, three, four in quads
                                for corners in ((one, two, three), (one, three, four))])
    return triangles, np.tile(corner(side / width * 2, np.zeros(len(s), np.float32)), (4, 1))


def parse(lines, keep=True, zones=()):
    """Toolpath from the lines of a G-code file. keep=False: only measure, for files of any size.

    zones: rectangles (x0, y0, x1, y1) in which nothing may be printed.
    """
    data, layers = array("f"), []
    x = y = z = 0.0
    height, printing, kind = 0.2, False, SURFACE
    from_x, from_y = x, y          # start of the piece that is being joined
    measured, blocked = False, False
    x0 = y0 = math.inf
    x1 = y1 = top = -math.inf
    for line in lines:
        if line.startswith("G"):
            command, _, rest = line.partition(" ")
            if command not in ("G1", "G0", "G2", "G3"):
                continue
            words = dict(_WORD.findall(rest.partition(";")[0]))
            to_x, to_y = float(words.get("X", x)), float(words.get("Y", y))
            z = float(words.get("Z", z))
            moved = "X" in words or "Y" in words or "I" in words or "J" in words
            if moved and measured and float(words.get("E", 0)) > 0:
                top = z if z > top else top
                x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
                if command in ("G2", "G3"):
                    way = _arc(x, y, to_x, to_y, float(words.get("I", 0)), float(words.get("J", 0)), command == "G2")
                else:
                    way = ((to_x, to_y),)
                for x, y in way:
                    x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
                    if zones and not blocked:
                        blocked = any(a < x < c and b < y < d for a, b, c, d in zones)
                    if printing and abs(x - from_x) + abs(y - from_y) >= SHORTEST:
                        data.extend((from_x, from_y, x, y, z, height, kind))
                        from_x, from_y = x, y
                if len(data) > MAX_SEGMENTS * 7:
                    raise TooLarge
            elif moved:
                from_x, from_y = to_x, to_y
            x, y = to_x, to_y
        elif line.startswith("; "):
            if line.startswith("; FEATURE:"):
                feature = line[10:].strip()
                printing = keep and feature not in SKIPPED
                measured = feature not in BESIDE
                kind = SUPPORT if feature.startswith("Support") else WALL if feature.endswith("wall") else SURFACE
            elif line.startswith("; CHANGE_LAYER"):
                layers.append(len(data) // 7)
            elif line.startswith("; LAYER_HEIGHT:"):
                height = float(line[15:])
    # The marker stands before a layer, so the first one is the end of nothing.
    layers = [*layers[1:], len(data) // 7] if layers else []
    return Toolpath(np.frombuffer(data, dtype=np.float32).reshape(-1, 7) if data else np.empty((0, 7), np.float32),
                    tuple(layers), (x0, y0, x1, y1, top) if x1 >= x0 else None, blocked)


def read(file, plate=1):
    """Toolpath of a sliced file. Raises OSError, KeyError, zipfile.BadZipFile or TooLarge."""
    with zipfile.ZipFile(file) as archive, archive.open(f"Metadata/plate_{plate}.gcode") as stream:
        return parse(line.decode("ascii", "replace") for line in stream)
