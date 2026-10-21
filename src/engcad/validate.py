"""Validador determinístico + simulação do estado pós-plano (sem escrever arquivo).

Regras fixas, em mm, aplicadas sobre o Engineering IR. Texto do plano (intent, preconditions) não é
verificação; os campos calculados aqui é que valem.
"""

from __future__ import annotations

import copy

from pydantic import BaseModel, ConfigDict, Field

from .diff import EntityDiff, diff_by_handle
from .geometry import circle_inside_polygon, circles_collide, is_finite, point_in_polygon
from .ir import EngineeringIR, Entity
from .plan import (
    ActionPlan,
    AddCircle,
    AddLine,
    AddText,
    DeleteEntity,
    Invariants,
    Issue,
    MoveEntity,
    ValidationReport,
)

DEFAULT_CLEARANCE_MM = 0.1
MOVABLE = {"LINE", "CIRCLE", "ARC", "LWPOLYLINE", "TEXT", "MTEXT"}


class SimulationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    before_counts: dict[str, int]
    after_counts: dict[str, int]
    diff: EntityDiff
    predicted_entities: list[Entity] = Field(default_factory=list)


def _translate(e: Entity, dx: float, dy: float) -> Entity:
    g = copy.deepcopy(e.geometry)
    for key in ("center", "start", "end", "insert"):
        if key in g:
            g[key] = [round(g[key][0] + dx, 9), round(g[key][1] + dy, 9)]
    if "points" in g:
        g["points"] = [[round(x + dx, 9), round(y + dy, 9)] for x, y in g["points"]]
    return e.model_copy(update={"geometry": g})


def _counts(entities: list[Entity]) -> dict[str, int]:
    out: dict[str, int] = {}
    for e in entities:
        out[e.dxftype] = out.get(e.dxftype, 0) + 1
    return out


def simulate(ir: EngineeringIR, plan_ops: list) -> SimulationResult:
    entities = [e.model_copy(deep=True) for e in ir.entities]
    by_handle = {e.handle: i for i, e in enumerate(entities)}
    new_index = 0
    removed: set[str] = set()
    for op in plan_ops:
        if isinstance(op, AddCircle):
            new_index += 1
            entities.append(Entity(handle=f"NEW-{new_index}", dxftype="CIRCLE", layer=op.layer, supported=True,
                                   source_anchor="plan", geometry={"center": [float(op.center_mm[0]), float(op.center_mm[1])],
                                                                   "radius": round(op.diameter_mm / 2, 9)}))
        elif isinstance(op, AddLine):
            new_index += 1
            entities.append(Entity(handle=f"NEW-{new_index}", dxftype="LINE", layer=op.layer, supported=True, source_anchor="plan",
                                   geometry={"start": list(map(float, op.start_mm)), "end": list(map(float, op.end_mm))}))
        elif isinstance(op, AddText):
            new_index += 1
            entities.append(Entity(handle=f"NEW-{new_index}", dxftype="TEXT", layer=op.layer, supported=True, source_anchor="plan",
                                   geometry={"insert": list(map(float, op.insert_mm)), "height": float(op.height_mm),
                                             "text": op.text, "rotation": 0.0}))
        elif isinstance(op, MoveEntity) and op.handle in by_handle:
            i = by_handle[op.handle]
            entities[i] = _translate(entities[i], op.dx_mm, op.dy_mm)
        elif isinstance(op, DeleteEntity):
            removed.add(op.handle)
    entities = [e for e in entities if e.handle not in removed]
    return SimulationResult(before_counts=_counts(ir.entities), after_counts=_counts(entities),
                            diff=diff_by_handle(ir.entities, entities), predicted_entities=entities)


def validate_plan(ir: EngineeringIR, plan: ActionPlan, *, clearance_mm: float = DEFAULT_CLEARANCE_MM) -> tuple[ValidationReport, Invariants | None, SimulationResult]:
    errors: list[Issue] = []
    warnings: list[Issue] = []
    ops = plan.operations

    if plan.expected_source_sha256 != ir.source.file_sha256:
        errors.append(Issue(code="STALE_BASE", message="plano não corresponde ao SHA atual da fonte"))
    if ir.drawing.mm_per_unit is None:
        errors.append(Issue(code="UNITS_UNKNOWN", message=f"unidade do desenho desconhecida ({ir.drawing.units_original}); não há como converter mm"))
    if not ops:
        errors.append(Issue(code="EMPTY_PLAN", message="plano sem operações"))

    boundary = ir.boundary()
    boundary_entity = ir.entity(boundary.source_entity_handle) if boundary else None
    poly = boundary_entity.geometry["points"] if boundary_entity else None
    layers = set(ir.geometry.layers)

    touched: dict[str, int] = {}
    for i, op in enumerate(ops):
        handle = getattr(op, "handle", None)
        if handle is not None:
            if handle in touched:
                errors.append(Issue(code="CONFLICTING_OPERATIONS", message=f"handle {handle} alterado por mais de uma operação", op_index=i))
            touched[handle] = i
            ent = ir.entity(handle)
            if ent is None:
                errors.append(Issue(code="ENTITY_NOT_FOUND", message=f"handle {handle} não existe na revisão", op_index=i))
                continue
            if boundary and handle == boundary.source_entity_handle:
                errors.append(Issue(code="PROTECTED_ENTITY", message="contorno externo não pode ser movido/removido por plano", op_index=i))
            if isinstance(op, MoveEntity) and ent.dxftype not in MOVABLE:
                errors.append(Issue(code="MOVE_NOT_SUPPORTED", message=f"{ent.dxftype} não é movível no MVP", op_index=i))
        layer = getattr(op, "layer", None)
        if layer is not None and layer not in layers:
            errors.append(Issue(code="LAYER_NOT_FOUND", message=f"layer '{layer}' não existe; criar layer exige plano explícito", op_index=i))
        if isinstance(op, AddLine) and poly is not None:
            for p in (op.start_mm, op.end_mm):
                if not point_in_polygon(p, poly):
                    errors.append(Issue(code="OUTSIDE_BOUNDARY", message="extremidade da linha fora do contorno", op_index=i))
                    break
        if isinstance(op, AddText):
            warnings.append(Issue(code="TEXT_ADDED", message="texto adicionado é anotação; não altera geometria", op_index=i))

    sim = simulate(ir, ops)
    base_handles = {e.handle for e in ir.entities}
    if poly is None and any(isinstance(op, (AddCircle, MoveEntity)) for op in ops):
        errors.append(Issue(code="MISSING_BOUNDARY", message="sem contorno externo identificável para validar posição"))
    elif poly is not None:
        changed = {e.handle for e in sim.predicted_entities if e.handle not in base_handles} | {op.handle for op in ops if isinstance(op, MoveEntity)}
        circles = [e for e in sim.predicted_entities if e.dxftype == "CIRCLE" and point_in_polygon(e.geometry["center"], poly)]
        for e in sim.predicted_entities:
            if e.handle not in changed or e.dxftype != "CIRCLE":
                continue
            c, r = e.geometry["center"], e.geometry["radius"]
            if not is_finite(c[0], c[1], r):
                errors.append(Issue(code="INVALID_NUMBERS", message=f"geometria não finita em {e.handle}"))
                continue
            if not circle_inside_polygon(c, r, poly, clearance_mm):
                errors.append(Issue(code="OUTSIDE_BOUNDARY", message=f"círculo {e.handle} fora ou tocando o contorno (folga {clearance_mm} mm)"))
            for other in circles:
                if other.handle == e.handle:
                    continue
                if circles_collide(c, r, other.geometry["center"], other.geometry["radius"], clearance_mm):
                    errors.append(Issue(code="HOLE_COLLISION", message=f"círculo {e.handle} colide com {other.handle} (folga {clearance_mm} mm)"))

    if ir.quality.needs_review:
        warnings.append(Issue(code="SOURCE_NEEDS_REVIEW", message="fonte com pendências de qualidade: " + ";".join(ir.quality.warnings)))

    report = ValidationReport(ok=not errors, errors=errors, warnings=warnings)
    invariants = None
    if report.ok:
        moved = sorted(op.handle for op in ops if isinstance(op, MoveEntity))
        deleted = sorted(op.handle for op in ops if isinstance(op, DeleteEntity))
        invariants = Invariants(
            preserved_handles=sorted(h for h in base_handles if h not in set(moved) | set(deleted)),
            removed_handles=deleted, moved_handles=moved,
            expected_added=sum(isinstance(op, (AddCircle, AddLine, AddText)) for op in ops),
            expected_counts_after=sim.after_counts,
        )
    return report, invariants, sim


def risk_for(plan: ActionPlan) -> str:
    kinds = {op.op for op in plan.operations}
    if "delete_entity" in kinds:
        return "high"
    if kinds & {"add_circle", "move_entity"}:
        return "medium"
    return "low"


def preconditions_for(plan: ActionPlan) -> list[str]:
    items = ["source_sha256_matches_plan", "units_known_and_unchanged", "approval_bound_to_plan_hash_and_base_sha"]
    if any(op.op in {"add_circle", "move_entity"} for op in plan.operations):
        items += ["within_outer_boundary_with_clearance", "no_overlap_with_existing_holes"]
    if any(hasattr(op, "layer") for op in plan.operations):
        items.append("target_layer_exists")
    return items
