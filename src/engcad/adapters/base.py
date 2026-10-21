"""Protocolo de adaptador CAD por capacidade.

Nenhum adaptador expõe ``execute_command``, AutoLISP, Python ou shell arbitrário. Cada um declara as
capacidades que realmente implementa; o serviço recusa operações fora delas.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from ..ir import EngineeringIR, Entity
from ..plan import ActionPlan
from ..validate import SimulationResult, simulate
from ..verify import VerificationReport, verify_readback

CAPABILITIES = ("read_document", "list_entities", "simulate", "apply_approved_plan", "verify_output")


@runtime_checkable
class CadAdapter(Protocol):
    name: str
    capabilities: frozenset[str]
    file_suffix: str

    def read_document(self, path: Path) -> EngineeringIR: ...

    def list_entities(self, ir: EngineeringIR, *, layer: str | None = None, dxftype: str | None = None) -> list[Entity]: ...

    def simulate(self, ir: EngineeringIR, plan: ActionPlan) -> SimulationResult: ...

    def apply_approved_plan(self, source: Path, plan: ActionPlan, staging_output: Path) -> Path: ...

    def verify_output(self, base: EngineeringIR, output: Path, plan: ActionPlan, sim: SimulationResult,
                      current_source_sha: str) -> VerificationReport: ...


class AdapterMixin:
    """Implementações comuns (puras, sobre o IR) reaproveitadas pelos adaptadores."""

    def list_entities(self, ir: EngineeringIR, *, layer: str | None = None, dxftype: str | None = None) -> list[Entity]:
        return [e for e in ir.entities if (layer is None or e.layer == layer) and (dxftype is None or e.dxftype == dxftype.upper())]

    def simulate(self, ir: EngineeringIR, plan: ActionPlan) -> SimulationResult:
        return simulate(ir, plan.operations)

    def verify_output(self, base: EngineeringIR, output: Path, plan: ActionPlan, sim: SimulationResult,
                      current_source_sha: str) -> VerificationReport:
        out_ir = self.read_document(output)  # readback independente: reabre o arquivo gravado
        return verify_readback(base, out_ir, plan, sim, current_source_sha)
