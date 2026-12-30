"""Draw a 3D object as a picture for an AI model. Only numpy: no graphics card, no windows.

Surfaces are turned into points that lie closer together than the pixels. For every pixel the point nearest to the
viewer wins.
"""
import math
from dataclasses import dataclass

import numpy as np

MAX_POINTS = 5_000_000      # more only costs time and memory; larger objects get a coarser picture
CHUNK = 400_000
LIGHT = np.array([0.35, -0.55, 0.76])
PART, SUPPORT = (70, 130, 200), (235, 150, 60)
# (degrees around the object, degrees above the plate); 0 looks from the front
CORNER_FRONT, CORNER_BACK, FRONT, TOP = (-35, 30), (145, 30), (0, 0), (0, 90)
SHEET = (CORNER_FRONT, CORNER_BACK, FRONT, TOP)     # upper left, upper right, lower left, lower right


@dataclass(frozen=True)
class Mesh:
    """Triangles (count, 3 corners, 3 coordinates) in one colour."""
    triangles: np.ndarray
    colour: tuple = PART

    def chunks(self):
        for start in range(0, len(self.triangles), CHUNK):
            yield self.triangles[start:start + CHUNK], self.colour, None

    def bounds(self):
        corners = self.triangles.reshape(-1, 3)
        return corners.min(axis=0), corners.max(axis=0)


def _sides(triangles):
    """Corner opposite to the longest side, and the two sides that start there."""
    sides = np.linalg.norm(triangles - np.roll(triangles, -1, axis=1), axis=2)    # side i: corner i to i + 1
    first = (np.argmax(sides, axis=1) + 2) % 3
    rows = np.arange(len(triangles))
    origin = triangles[rows, first]
    return origin, triangles[rows, (first + 1) % 3] - origin, triangles[rows, (first + 2) % 3] - origin


def _points(triangles, spacing, normals=None):
    """Yield (points, normal per point), at most about CHUNK * 4 at a time. normals: replace the real ones."""
    origin, one, two = _sides(triangles.astype(np.float64))
    normal = np.cross(one, two)
    length = np.linalg.norm(normal, axis=1)
    keep = length > 0
    origin, one, two = origin[keep], one[keep], two[keep]
    normal = normal[keep] / length[keep][:, None] if normals is None else normals[keep]
    n = np.maximum(1, np.ceil(np.linalg.norm(one, axis=1) / spacing)).astype(np.intp)
    m = np.maximum(1, np.ceil(np.linalg.norm(two, axis=1) / spacing)).astype(np.intp)
    total = np.cumsum(n * m, dtype=np.int64)
    start = 0
    while start < len(n):
        before = total[start - 1] if start else 0
        end = max(start + 1, int(np.searchsorted(total, before + CHUNK * 4)))
        counts = (n * m)[start:end]
        which = np.repeat(np.arange(start, end), counts)
        index = np.arange(len(which)) - np.repeat(np.cumsum(counts) - counts, counts)
        u, v = (index // m[which] + 0.5) / n[which], (index % m[which] + 0.5) / m[which]
        inside = u + v <= 1
        which, u, v = which[inside], u[inside, None], v[inside, None]
        yield (origin[which] + u * one[which] + v * two[which]).astype(np.float32), normal[which].astype(np.float32)
        start = end


def _axes(view):
    """Directions of right, up and towards the viewer."""
    around, above = map(math.radians, view)
    towards = np.array([math.cos(above) * math.sin(around), -math.cos(above) * math.cos(around), math.sin(above)])
    right = np.array([math.cos(around), math.sin(around), 0.0])
    return right, np.cross(towards, right), towards


class _Canvas:
    def __init__(self, view, low, high, pixels):
        self.right, self.up, self.towards = _axes(view)
        corners = np.array([[x, y, z] for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])])
        across, along = corners @ self.right, corners @ self.up
        self.scale = max(np.ptp(across), np.ptp(along), 1e-6) / (pixels * 0.92)       # mm per pixel
        self.left = (across.min() + across.max()) / 2 - self.scale * pixels / 2
        self.top = (along.min() + along.max()) / 2 + self.scale * pixels / 2
        self.pixels = pixels
        self.depth = np.full(pixels * pixels, -np.inf, dtype=np.float32)
        self.picture = np.full((pixels * pixels, 3), 255, dtype=np.uint8)

    def add(self, points, normals, colour):
        x = ((points @ self.right - self.left) / self.scale).astype(np.intp)
        y = ((self.top - points @ self.up) / self.scale).astype(np.intp)
        index = np.clip(y, 0, self.pixels - 1) * self.pixels + np.clip(x, 0, self.pixels - 1)
        depth = (points @ self.towards).astype(np.float32)
        visible = np.flatnonzero(depth > self.depth[index])
        visible = visible[np.argsort(depth[visible], kind="stable")]     # the last one written is the nearest
        index = index[visible]
        self.depth[index] = depth[visible]
        # Winding is unreliable in real files, so both sides of a surface are equally bright.
        light = 0.35 + 0.65 * np.abs(normals[visible] @ (LIGHT / np.linalg.norm(LIGHT)))
        self.picture[index] = (light[:, None] * np.array(colour)).astype(np.uint8)

    def result(self, size):
        """With dark outlines where something in front ends."""
        depth = self.depth.reshape(self.pixels, self.pixels)
        filled = np.where(np.isfinite(depth), depth, -1e9)
        edge = np.zeros(depth.shape, dtype=bool)
        limit = max(size * 0.03, 4 * self.scale)
        edge[:, 1:] |= np.abs(np.diff(filled, axis=1)) > limit
        edge[1:, :] |= np.abs(np.diff(filled, axis=0)) > limit
        picture = self.picture.reshape(self.pixels, self.pixels, 3)
        picture[edge] = (30, 30, 30)
        return picture


def _area(source):
    total = 0.0
    for triangles, _colour, _normals in source.chunks():
        total += float(np.linalg.norm(np.cross(triangles[:, 1] - triangles[:, 0],
                                               triangles[:, 2] - triangles[:, 0]), axis=1).sum()) / 2
    return total


def draw(source, views=SHEET, pixels=480, bounds=None):
    """Picture as an array (height, width, 3). Four views make a sheet of two by two, one view a single picture.

    bounds: show this part of space, so that a half finished object keeps its place.
    """
    low, high = bounds or source.bounds()
    size = float(np.linalg.norm(np.asarray(high) - np.asarray(low))) or 1.0
    canvases = [_Canvas(view, low, high, pixels) for view in views]
    finest = min(canvas.scale for canvas in canvases) * 0.7
    # The grid of a triangle has twice the points of its area, half of them are dropped.
    spacing = max(finest, math.sqrt(_area(source) / MAX_POINTS))
    if spacing > finest * 1.5:       # gaps would show what is behind
        pixels = max(120, int(pixels * finest * 1.5 / spacing))
        canvases = [_Canvas(view, low, high, pixels) for view in views]
    for triangles, colour, given in source.chunks():
        for points, normals in _points(triangles, spacing, given):
            for canvas in canvases:
                canvas.add(points, normals, colour)
    tiles = [canvas.result(size) for canvas in canvases]
    if len(tiles) == 1:
        return tiles[0]
    return np.vstack([np.hstack(tiles[:2]), np.hstack(tiles[2:4])])
