"""Unidades DXF ($INSUNITS) e normalização interna para milímetros."""

from __future__ import annotations

# Códigos $INSUNITS da especificação DXF da Autodesk (subconjunto usado em desenho mecânico).
INSUNITS: dict[int, tuple[str, float | None]] = {
    0: ("unitless", None),
    1: ("in", 25.4),
    2: ("ft", 304.8),
    4: ("mm", 1.0),
    5: ("cm", 10.0),
    6: ("m", 1000.0),
    8: ("microinch", 25.4e-6),
    9: ("mil", 0.0254),
    13: ("um", 0.001),
}


def resolve_units(code: int | None) -> tuple[str, float | None]:
    """Retorna (nome, fator_para_mm). Fator None significa desconhecido — nunca assumir mm."""
    if code is None:
        return ("unitless", None)
    return INSUNITS.get(int(code), (f"insunits:{code}", None))
