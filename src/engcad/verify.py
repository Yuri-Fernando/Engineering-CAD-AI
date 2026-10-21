"""Verificação pós-escrita (readback independente) contra invariantes calculados pelo validador."""

from __future__ import annotations

from collections import Counter

from pydantic import BaseModel, ConfigDict, Field

from .diff import signature
from .ir import EngineeringIR
from .plan import ActionPlan
from .validate import SimulationResult


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    ok: bool
    detail: str = ""


class VerificationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str
    checks: list[Check] = Field(default_factory=list)
    output_sha256: str | None = None
    readback_counts: dict[str, int] = Field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "VERIFIED"


def verify_readback(base: EngineeringIR, out: EngineeringIR, plan: ActionPlan, sim: SimulationResult,
                    current_source_sha: str) -> VerificationReport:
    inv = plan.invariants
    checks: list[Check] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append(Check(name=name, ok=bool(ok), detail=detail))

    add("source_unchanged", current_source_sha == plan.expected_source_sha256,
        f"sha fonte agora={current_source_sha[:12]} esperado={plan.expected_source_sha256[:12]}")
    add("output_is_new_file", out.source.file_sha256 != base.source.file_sha256)
    add("units_unchanged", out.drawing.insunits == base.drawing.insunits and out.drawing.mm_per_unit == base.drawing.mm_per_unit,
        f"{base.drawing.units_original} -> {out.drawing.units_original}")
    if inv is None:
        add("invariants_present", False, "plano sem invariantes calculados")
        return VerificationReport(status="FAILED", checks=checks, output_sha256=out.source.file_sha256)

    lost = [h for h in inv.preserved_handles if out.entity(h) is None or signature(out.entity(h)) != signature(base.entity(h))]
    add("existing_entities_preserved", not lost, f"{len(inv.preserved_handles)} preservadas; divergentes={lost[:10]}")
    still = [h for h in inv.removed_handles if out.entity(h) is not None]
    add("removed_entities_absent", not still, f"ainda presentes={still}")
    predicted = {e.handle: e for e in sim.predicted_entities}
    wrong_moves = [h for h in inv.moved_handles if out.entity(h) is None or signature(out.entity(h)) != signature(predicted[h])]
    add("moved_entities_at_target", not wrong_moves, f"divergentes={wrong_moves}")
    base_handles = {e.handle for e in base.entities}
    added_out = Counter(signature(e) for e in out.entities if e.handle not in base_handles)
    added_pred = Counter(signature(e) for e in sim.predicted_entities if e.handle.startswith("NEW-"))
    add("added_entities_match_plan", added_out == added_pred,
        f"adicionadas no arquivo={sum(added_out.values())} previstas={sum(added_pred.values())}")
    counts = dict(out.geometry.entity_counts)
    add("entity_counts_match", counts == inv.expected_counts_after, f"lido={counts} esperado={inv.expected_counts_after}")
    new_unsupported = [u for u in out.quality.unsupported if u["handle"] not in base_handles]
    add("no_unsupported_entities_introduced", not new_unsupported, str(new_unsupported))
    status = "VERIFIED" if all(c.ok for c in checks) else "FAILED"
    return VerificationReport(status=status, checks=checks, output_sha256=out.source.file_sha256, readback_counts=counts)
