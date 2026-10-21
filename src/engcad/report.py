"""Manifest de alteração CAD e relatório Markdown (rastreabilidade ponta a ponta)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field

from . import NOT_FOR_MANUFACTURE, __version__
from .diff import EntityDiff
from .verify import VerificationReport


class ChangeManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    change_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    status: str
    plan_id: str
    plan_hash: str
    intent: str
    base_revision_id: str
    base_sha256: str
    output_revision_id: str | None
    output_sha256: str | None
    output_file: str | None
    approver: str
    approved_at: str
    approval_mode: str
    adapter: str
    planner: dict
    entity_diff: EntityDiff
    verification: VerificationReport
    counts_before: dict[str, int]
    counts_after: dict[str, int]
    label: str = NOT_FOR_MANUFACTURE
    generator: str = f"engcad {__version__}"
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


def render_markdown(m: ChangeManifest) -> str:
    lines = [
        f"# Relatório de alteração CAD — {m.status}",
        "",
        f"> {m.label}",
        "",
        "| Campo | Valor |",
        "|---|---|",
        f"| Pedido | {m.intent} |",
        f"| Plano | `{m.plan_id}` (hash `{m.plan_hash[:16]}…`) |",
        f"| Base | `{m.base_revision_id}` sha256 `{m.base_sha256[:16]}…` |",
        f"| Saída | `{m.output_file}` sha256 `{(m.output_sha256 or '-')[:16]}…` |",
        f"| Aprovação | {m.approver} em {m.approved_at} ({m.approval_mode}) |",
        f"| Adaptador / planner | {m.adapter} / {m.planner.get('kind')} {m.planner.get('model') or ''} |",
        f"| Entidades antes → depois | {m.counts_before} → {m.counts_after} |",
        "",
        "## Diff de entidades",
        f"- adicionadas: {len(m.entity_diff.added)}; removidas: {len(m.entity_diff.removed)}; "
        f"modificadas: {len(m.entity_diff.modified)}; inalteradas: {m.entity_diff.unchanged}",
        "",
        "## Verificação por releitura (readback)",
        "| Check | OK | Detalhe |",
        "|---|---|---|",
    ]
    lines += [f"| {c.name} | {'PASS' if c.ok else 'FAIL'} | {c.detail} |" for c in m.verification.checks]
    lines += ["", f"_Gerado por {m.generator} em {m.created_at}._", ""]
    return "\n".join(lines)
