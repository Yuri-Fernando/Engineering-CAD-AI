"""Diff semântico de entidades (por handle na mesma linhagem; por geometria entre arquivos independentes)."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .ir import Entity


def _round(v: Any) -> Any:
    if isinstance(v, float):
        return round(v, 6) + 0.0  # +0.0 normaliza -0.0
    if isinstance(v, (list, tuple)):
        return [_round(x) for x in v]
    if isinstance(v, dict):
        return {k: _round(x) for k, x in sorted(v.items())}
    return v


def signature(e: Entity) -> str:
    """Assinatura geométrica estável (tipo, layer, geometria arredondada a 1e-6 mm)."""
    return json.dumps({"t": e.dxftype, "l": e.layer, "g": _round(e.geometry)}, sort_keys=True, ensure_ascii=False)


class Modified(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handle: str
    before: dict[str, Any]
    after: dict[str, Any]


class EntityDiff(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str
    added: list[dict[str, Any]] = Field(default_factory=list)
    removed: list[dict[str, Any]] = Field(default_factory=list)
    modified: list[Modified] = Field(default_factory=list)
    unchanged: int = 0

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.removed or self.modified)


def _brief(e: Entity) -> dict[str, Any]:
    return {"handle": e.handle, "dxftype": e.dxftype, "layer": e.layer, "geometry": e.geometry}


def diff_by_handle(before: list[Entity], after: list[Entity]) -> EntityDiff:
    b = {e.handle: e for e in before}
    a = {e.handle: e for e in after}
    out = EntityDiff(mode="by_handle")
    for h, e in a.items():
        if h not in b:
            out.added.append(_brief(e))
        elif signature(e) != signature(b[h]):
            out.modified.append(Modified(handle=h, before=b[h].geometry, after=e.geometry))
        else:
            out.unchanged += 1
    out.removed = [_brief(e) for h, e in b.items() if h not in a]
    return out


def diff_by_geometry(before: list[Entity], after: list[Entity]) -> EntityDiff:
    """Comparação entre revisões geradas de forma independente (handles não são comparáveis)."""
    sb = Counter(signature(e) for e in before)
    sa = Counter(signature(e) for e in after)
    out = EntityDiff(mode="by_geometry")
    for e in after:
        s = signature(e)
        if sa[s] > sb.get(s, 0):
            out.added.append(_brief(e))
            sa[s] -= 1
    sa = Counter(signature(e) for e in after)
    for e in before:
        s = signature(e)
        if sb[s] > sa.get(s, 0):
            out.removed.append(_brief(e))
            sb[s] -= 1
    out.unchanged = len(after) - len(out.added)
    return out
