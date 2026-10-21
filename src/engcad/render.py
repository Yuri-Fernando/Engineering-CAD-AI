"""Preview SVG antes/depois (sem dependência gráfica). Verde = adicionado, vermelho = removido,
laranja = movido (tracejado = posição antiga). Texto do desenho é escapado — é dado, não markup."""

from __future__ import annotations

import html
import math

from .ir import Entity
from .validate import SimulationResult

COLORS = {"base": "#6b7280", "added": "#0a8a0a", "removed": "#c0392b", "moved": "#c8742a"}


def _points(e: Entity) -> list[list[float]]:
    g = e.geometry
    if "center" in g and "radius" in g:
        c, r = g["center"], g["radius"]
        return [[c[0] - r, c[1] - r], [c[0] + r, c[1] + r]]
    pts = [g[k] for k in ("start", "end", "insert") if k in g]
    return pts + list(g.get("points", []))


def _shape(e: Entity, color: str, dashed: bool, flip) -> str:
    g = e.geometry
    dash = ' stroke-dasharray="2,1.5"' if dashed else ""
    style = f'fill="none" stroke="{color}" stroke-width="0.6"{dash}'
    if e.dxftype == "CIRCLE":
        x, y = flip(g["center"])
        return f'<circle cx="{x:.4f}" cy="{y:.4f}" r="{g["radius"]:.4f}" {style}/>'
    if e.dxftype == "ARC":
        c, r = g["center"], g["radius"]
        a0, a1 = math.radians(g["start_angle"]), math.radians(g["end_angle"])
        x0, y0 = flip([c[0] + r * math.cos(a0), c[1] + r * math.sin(a0)])
        x1, y1 = flip([c[0] + r * math.cos(a1), c[1] + r * math.sin(a1)])
        large = 1 if ((g["end_angle"] - g["start_angle"]) % 360) > 180 else 0
        return f'<path d="M{x0:.4f},{y0:.4f} A{r:.4f},{r:.4f} 0 {large} 0 {x1:.4f},{y1:.4f}" {style}/>'
    if e.dxftype == "LINE":
        (x0, y0), (x1, y1) = flip(g["start"]), flip(g["end"])
        return f'<line x1="{x0:.4f}" y1="{y0:.4f}" x2="{x1:.4f}" y2="{y1:.4f}" {style}/>'
    if e.dxftype == "LWPOLYLINE":
        pts = " ".join(f"{x:.4f},{y:.4f}" for x, y in (flip(p) for p in g["points"]))
        tag = "polygon" if g.get("closed") else "polyline"
        return f'<{tag} points="{pts}" {style}/>'
    if e.dxftype in {"TEXT", "MTEXT"} and "insert" in g:
        x, y = flip(g["insert"])
        size = g.get("height") or g.get("char_height") or 2.5
        return f'<text x="{x:.4f}" y="{y:.4f}" font-size="{size:.3f}" fill="{color}" font-family="monospace">{html.escape(str(g.get("text", ""))[:120])}</text>'
    return ""


def render_preview_svg(base_entities: list[Entity], sim: SimulationResult, title: str = "") -> str:
    added = {d["handle"] for d in sim.diff.added}
    removed = {d["handle"] for d in sim.diff.removed}
    moved = {m.handle for m in sim.diff.modified}
    predicted = {e.handle: e for e in sim.predicted_entities}
    everything = list(base_entities) + [predicted[h] for h in added | moved]
    pts = [p for e in everything for p in _points(e)]
    if not pts:
        pts = [[0.0, 0.0], [1.0, 1.0]]
    x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)
    x1, y1 = max(p[0] for p in pts), max(p[1] for p in pts)
    m = max(x1 - x0, y1 - y0) * 0.06 + 1
    w, h = (x1 - x0) + 2 * m, (y1 - y0) + 2 * m

    def flip(p):
        return (p[0] - x0 + m, (y1 - p[1]) + m)

    parts = []
    for e in base_entities:
        if e.handle in removed:
            parts.append(_shape(e, COLORS["removed"], True, flip))
        elif e.handle in moved:
            parts.append(_shape(e, COLORS["moved"], True, flip))
        elif e.dxftype != "DIMENSION":
            parts.append(_shape(e, COLORS["base"], False, flip))
    for hdl in moved:
        parts.append(_shape(predicted[hdl], COLORS["moved"], False, flip))
    for hdl in added:
        parts.append(_shape(predicted[hdl], COLORS["added"], False, flip))
    caption = html.escape(title)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.3f} {h + 6:.3f}" width="{w * 5:.0f}" height="{(h + 6) * 5:.0f}">'
            f'<rect width="100%" height="100%" fill="#ffffff"/>{"".join(p for p in parts if p)}'
            f'<text x="1" y="{h + 4:.3f}" font-size="2.6" font-family="sans-serif" fill="#111">{caption} '
            f'(+{len(added)} / -{len(removed)} / ~{len(moved)}) R&amp;D — NOT FOR MANUFACTURE</text></svg>')
