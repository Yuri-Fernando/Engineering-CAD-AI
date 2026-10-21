"""CAD Action Plan v1 — operações tipadas, fechadas por allowlist, com hash do plano e da base.

Nenhuma operação carrega código executável. Campos textuais (intent, preconditions) são relatório;
quem decide é o validador determinístico (``engcad.validate``).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal, Union

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, field_validator

PLAN_SCHEMA_VERSION = "cad-action-plan/1.0.0"
LAYER_RE = r"^[A-Za-z0-9_\-]{1,64}$"
HANDLE_RE = r"^[0-9A-Fa-f]{1,16}$"
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

PlanState = Literal[
    "PROPOSED", "NEEDS_CLARIFICATION", "REJECTED", "APPROVED", "EXECUTING", "COMPLETED", "FAILED",
]


def _finite_point(v: tuple[float, float]) -> tuple[float, float]:
    if not all(math.isfinite(c) for c in v):
        raise ValueError("coordenada não finita")
    return v


Point2 = Annotated[tuple[float, float], AfterValidator(_finite_point)]


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AddCircle(_Op):
    op: Literal["add_circle"] = "add_circle"
    center_mm: Point2
    diameter_mm: float = Field(gt=0, lt=1e6, allow_inf_nan=False)
    layer: str = Field(pattern=LAYER_RE)


class AddLine(_Op):
    op: Literal["add_line"] = "add_line"
    start_mm: Point2
    end_mm: Point2
    layer: str = Field(pattern=LAYER_RE)


class AddText(_Op):
    op: Literal["add_text"] = "add_text"
    text: str = Field(min_length=1, max_length=200)
    insert_mm: Point2
    height_mm: float = Field(gt=0, le=100, allow_inf_nan=False)
    layer: str = Field(pattern=LAYER_RE)

    @field_validator("text")
    @classmethod
    def _no_control_chars(cls, v: str) -> str:
        if _CONTROL.search(v):
            raise ValueError("texto com caracteres de controle")
        return v


class MoveEntity(_Op):
    op: Literal["move_entity"] = "move_entity"
    handle: str = Field(pattern=HANDLE_RE)
    dx_mm: float = Field(allow_inf_nan=False)
    dy_mm: float = Field(allow_inf_nan=False)


class DeleteEntity(_Op):
    op: Literal["delete_entity"] = "delete_entity"
    handle: str = Field(pattern=HANDLE_RE)


Operation = Annotated[Union[AddCircle, AddLine, AddText, MoveEntity, DeleteEntity], Field(discriminator="op")]
OPERATIONS_ADAPTER = TypeAdapter(list[Operation])
ALLOWED_OPS = ("add_circle", "add_line", "add_text", "move_entity", "delete_entity")


class Issue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    message: str
    op_index: int | None = None


class ValidationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: bool
    errors: list[Issue] = Field(default_factory=list)
    warnings: list[Issue] = Field(default_factory=list)


class Invariants(BaseModel):
    """Calculado pelo validador a partir da base e das operações — não vem do LLM."""

    model_config = ConfigDict(extra="forbid")
    source_unchanged: bool = True
    units_unchanged: bool = True
    preserved_handles: list[str]
    removed_handles: list[str]
    moved_handles: list[str]
    expected_added: int
    expected_counts_after: dict[str, int]


class PlannerInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["deterministic", "claude", "manual"]
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


class ActionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_schema_version: Literal["cad-action-plan/1.0.0"] = PLAN_SCHEMA_VERSION
    plan_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    document_revision_id: str
    source_filename: str
    expected_source_sha256: str
    units: Literal["mm"] = "mm"
    intent: str = Field(max_length=2000)
    operations: list[Operation] = Field(default_factory=list, max_length=20)
    clarifications: list[str] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)
    invariants: Invariants | None = None
    validation: ValidationReport | None = None
    risk_level: Literal["low", "medium", "high"] = "medium"
    status: PlanState = "PROPOSED"
    planner: PlannerInfo = Field(default_factory=lambda: PlannerInfo(kind="deterministic"))
    plan_hash: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def compute_hash(self) -> str:
        """Hash sobre o que define o efeito do plano. Qualquer edição invalida aprovações anteriores."""
        payload = {
            "schema": self.plan_schema_version,
            "plan_id": self.plan_id,
            "revision": self.document_revision_id,
            "base_sha256": self.expected_source_sha256,
            "operations": [op.model_dump(mode="json") for op in self.operations],
            "invariants": self.invariants.model_dump(mode="json") if self.invariants else None,
        }
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def seal(self) -> "ActionPlan":
        self.plan_hash = self.compute_hash()
        return self
