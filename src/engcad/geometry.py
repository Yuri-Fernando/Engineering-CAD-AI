"""Geometria 2D determinística usada pelo validador (sem LLM, sem tolerância implícita)."""

from __future__ import annotations

import math
from typing import Iterable, Sequence

Point = Sequence[float]


def polygon_area(points: Sequence[Point]) -> float:
    total = 0.0
    for (x1, y1), (x2, y2) in zip(points, list(points[1:]) + [points[0]]):
        total += x1 * y2 - x2 * y1
    return abs(total) / 2.0


def point_in_polygon(p: Point, polygon: Sequence[Point]) -> bool:
    """Ray casting. Pontos exatamente na aresta contam como fora (fronteira não é interior)."""
    x, y = p
    if min_distance_to_edges(p, polygon) == 0.0:
        return False
    inside = False
    n = len(polygon)
    for i in range(n):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            x_cross = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < x_cross:
                inside = not inside
    return inside


def distance_point_segment(p: Point, a: Point, b: Point) -> float:
    px, py = p
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def min_distance_to_edges(p: Point, polygon: Sequence[Point]) -> float:
    n = len(polygon)
    return min(distance_point_segment(p, polygon[i], polygon[(i + 1) % n]) for i in range(n))


def circle_inside_polygon(center: Point, radius: float, polygon: Sequence[Point], clearance: float = 0.0) -> bool:
    return point_in_polygon(center, polygon) and min_distance_to_edges(center, polygon) > radius + clearance


def circles_collide(c1: Point, r1: float, c2: Point, r2: float, clearance: float = 0.0) -> bool:
    return math.dist(c1, c2) < r1 + r2 + clearance


def bbox_of(points: Iterable[Point]) -> list[float] | None:
    pts = list(points)
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]


def is_finite(*values: float) -> bool:
    return all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)
