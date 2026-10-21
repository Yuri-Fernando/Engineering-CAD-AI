"""Parser de intenção determinístico (pt-BR/en) -> operações tipadas ou pedidos de esclarecimento.

Lê apenas o pedido do usuário e a geometria do IR. Textos do desenho (notas, carimbo) não são lidos aqui,
então conteúdo do arquivo não consegue virar operação. Ambiguidade => NEEDS_CLARIFICATION, nunca palpite.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .ir import EngineeringIR
from .plan import AddCircle, AddLine, AddText, DeleteEntity, MoveEntity

_NUM = r"-?\d+(?:[.,]\d+)?"
_POINT_COMMA = re.compile(r"\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\)")
_POINT_SEMI = re.compile(rf"\(\s*({_NUM})\s*;\s*({_NUM})\s*\)")
_DIAMETER = re.compile(rf"(?:[Øø⌀]|\bdi[aâ]metro(?:\s+de)?|\bdiameter(?:\s+of)?)\s*({_NUM})\s*(mm|in|pol)?", re.IGNORECASE)
_RADIUS = re.compile(rf"\b(?:raio|radius)(?:\s+de)?\s*({_NUM})\s*(mm|in|pol)?", re.IGNORECASE)
_LAYER = re.compile(r"\b(?:layer|camada)\s+([A-Za-z0-9_\-]{1,64})\b", re.IGNORECASE)
_HANDLE = re.compile(r"\b(?:handle|entidade|entity)\s+([0-9A-Fa-f]{1,16})\b", re.IGNORECASE)
_DELTA = re.compile(rf"\bdx\s*=\s*({_NUM})\s*(?:mm)?\s*[,;]?\s*dy\s*=\s*({_NUM})", re.IGNORECASE)
_HEIGHT = re.compile(rf"\b(?:altura|height)\s*({_NUM})", re.IGNORECASE)
_TEXT = re.compile(r"[\"“']([^\"”']{1,200})[\"”']")
_CENTER_WORD = re.compile(r"\b(centro|central|center|centre|meio)\b", re.IGNORECASE)

_ACTIONS = {
    "add": re.compile(r"\b(adicion\w*|acrescent\w*|insir\w*|insira|inclu\w*|cri[ea]\w*|add|create|insert)\b", re.IGNORECASE),
    "delete": re.compile(r"\b(remov\w*|apag\w*|exclu\w*|delet\w*|remove|delete)\b", re.IGNORECASE),
    "move": re.compile(r"\b(mov\w*|desloc\w*|move|shift)\b", re.IGNORECASE),
}
_OBJECTS = {
    "hole": re.compile(r"\b(furos?|holes?|c[ií]rculos?|circles?)\b", re.IGNORECASE),
    "text": re.compile(r"\b(texto|text|nota|note)\b", re.IGNORECASE),
    "line": re.compile(r"\b(linha|line)\b", re.IGNORECASE),
}
POINT_TOL_MM = 1e-6


@dataclass
class IntentResult:
    operations: list = field(default_factory=list)
    clarifications: list[str] = field(default_factory=list)
    resolutions: list[str] = field(default_factory=list)


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def _points(text: str) -> list[tuple[float, float]]:
    found = [(m.start(), (_num(m.group(1)), _num(m.group(2)))) for m in _POINT_SEMI.finditer(text)]
    found += [(m.start(), (float(m.group(1)), float(m.group(2)))) for m in _POINT_COMMA.finditer(text)]
    return [p for _, p in sorted(found)]


def _to_mm(value: float, unit: str | None) -> float:
    return value * 25.4 if unit and unit.lower() in {"in", "pol"} else value


def _hole_at(ir: EngineeringIR, p: tuple[float, float]) -> str | None:
    for h in ir.holes():
        if h.center and math.dist(h.center, p) <= POINT_TOL_MM:
            return h.source_entity_handle
    return None


def _target_handle(ir: EngineeringIR, text: str, pts: list[tuple[float, float]], res: IntentResult) -> tuple[str | None, list]:
    m = _HANDLE.search(text)
    if m:
        handle = m.group(1).upper()
        if ir.entity(handle) is None:
            res.clarifications.append(f"handle {handle} não existe nesta revisão")
            return None, pts
        return handle, pts
    if pts and _OBJECTS["hole"].search(text):
        h = _hole_at(ir, pts[0])
        if h:
            res.resolutions.append(f"furo em {pts[0]} resolvido para handle {h}")
            return h, pts[1:]
        res.clarifications.append(f"nenhum furo com centro exatamente em {pts[0]} mm nesta revisão")
        return None, pts
    res.clarifications.append("indique a entidade alvo (ex.: 'handle 2F' ou 'furo em (15,15)')")
    return None, pts


def _default_layer(ir: EngineeringIR, text: str, res: IntentResult, kind: str) -> str | None:
    m = _LAYER.search(text)
    if m:
        return m.group(1)
    if kind == "hole":
        layers = {ir.entity(h.source_entity_handle).layer for h in ir.holes()}
        if len(layers) == 1:
            layer = layers.pop()
            res.resolutions.append(f"layer '{layer}' herdado dos furos existentes")
            return layer
    res.clarifications.append("informe o layer de destino (ex.: 'layer HOLES')")
    return None


def parse_intent(request: str, ir: EngineeringIR) -> IntentResult:
    res = IntentResult()
    raw = request.strip()
    # O conteúdo entre aspas é o texto a inserir: não pode contar como ação, objeto ou coordenada.
    quoted = _TEXT.search(raw)
    text = _TEXT.sub('""', raw)
    actions = [a for a, rx in _ACTIONS.items() if rx.search(text)]
    objects = [o for o, rx in _OBJECTS.items() if rx.search(text)]
    if len(actions) != 1:
        res.clarifications.append(
            "pedido deve conter exatamente uma ação suportada (adicionar, remover ou mover) — um pedido por plano no MVP"
            if actions else "pedido não mapeado para operação permitida (add_circle, add_line, add_text, move_entity, delete_entity)")
        return res
    action = actions[0]
    pts = _points(text)

    if action == "add":
        if len(objects) != 1:
            res.clarifications.append("indique um único tipo de objeto a adicionar: furo, linha ou texto")
            return res
        obj = objects[0]
        if obj == "hole":
            diameter = None
            m = _DIAMETER.search(text)
            if m:
                diameter = _to_mm(_num(m.group(1)), m.group(2))
            else:
                r = _RADIUS.search(text)
                if r:
                    diameter = 2 * _to_mm(_num(r.group(1)), r.group(2))
            if diameter is None:
                res.clarifications.append("informe o diâmetro do furo (ex.: Ø10 ou 'diâmetro 10 mm')")
            center = pts[0] if pts else None
            if _CENTER_WORD.search(text):
                b = ir.boundary()
                if b is None or b.bbox is None:
                    res.clarifications.append("'centro' pedido mas o desenho não tem contorno externo identificável")
                else:
                    geo_center = ((b.bbox[0] + b.bbox[2]) / 2, (b.bbox[1] + b.bbox[3]) / 2)
                    if center is None:
                        center = geo_center
                        res.resolutions.append(f"'centro' resolvido como centro do retângulo envolvente do contorno = {geo_center}")
                    elif math.dist(center, geo_center) > POINT_TOL_MM:
                        res.clarifications.append(f"pedido diz 'centro' {geo_center} mas informa {center}; confirme a posição")
            if center is None:
                res.clarifications.append("informe a posição do centro em mm, ex.: (60,40)")
            layer = _default_layer(ir, text, res, "hole")
            if not res.clarifications:
                res.operations.append(AddCircle(center_mm=center, diameter_mm=diameter, layer=layer))
        elif obj == "text":
            m = quoted
            if not m:
                res.clarifications.append('coloque o texto entre aspas, ex.: adicione o texto "REV B" em (5,5)')
            if not pts:
                res.clarifications.append("informe o ponto de inserção do texto em mm")
            h = _HEIGHT.search(text)
            height = _num(h.group(1)) if h else 2.5
            if not h:
                res.resolutions.append("altura de texto padrão 2.5 mm")
            layer = _default_layer(ir, text, res, "text")
            if not res.clarifications:
                res.operations.append(AddText(text=m.group(1), insert_mm=pts[0], height_mm=height, layer=layer))
        else:
            if len(pts) < 2:
                res.clarifications.append("informe início e fim da linha, ex.: linha de (10,10) até (50,10)")
            layer = _default_layer(ir, text, res, "line")
            if not res.clarifications:
                res.operations.append(AddLine(start_mm=pts[0], end_mm=pts[1], layer=layer))
        return res

    handle, rest = _target_handle(ir, text, pts, res)
    if action == "delete":
        if handle and not res.clarifications:
            res.operations.append(DeleteEntity(handle=handle))
        return res

    # move
    m = _DELTA.search(text)
    dx = dy = None
    if m:
        dx, dy = _num(m.group(1)), _num(m.group(2))
    elif rest and handle:
        ent = ir.entity(handle)
        origin = (ent.geometry.get("center") or ent.geometry.get("insert") or ent.geometry.get("start")) if ent else None
        if origin:
            dx, dy = rest[0][0] - origin[0], rest[0][1] - origin[1]
            res.resolutions.append(f"deslocamento calculado a partir de {origin} para {rest[0]}")
    if dx is None:
        res.clarifications.append("informe o deslocamento (dx=…, dy=…) ou o ponto de destino '(x,y)'")
    if handle and not res.clarifications:
        res.operations.append(MoveEntity(handle=handle, dx_mm=dx, dy_mm=dy))
    return res
