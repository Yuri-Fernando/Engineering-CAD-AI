"""Aprovação humana vinculada ao hash do plano e ao SHA da base.

Modo DEMO_LOCAL_HMAC: a assinatura usa uma chave local do workspace (fora do alcance do servidor MCP).
Não é autenticação corporativa — em produção, trocar por identidade real (OIDC/assinatura) e RBAC.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field

from .errors import ApprovalError
from .plan import ActionPlan

APPROVAL_MODE = "DEMO_LOCAL_HMAC — não é autenticação corporativa"
_APPROVER_RE = re.compile(r"^[A-Za-zÀ-ÿ0-9 ._@\-]{2,80}$")


class ApprovalRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str
    plan_hash: str
    base_sha256: str
    approver: str
    reason: str = Field(max_length=500)
    approved_at: str
    mode: str = APPROVAL_MODE
    signature: str


def _payload(plan_id: str, plan_hash: str, base_sha: str, approver: str, approved_at: str) -> bytes:
    return "|".join([plan_id, plan_hash, base_sha, approver, approved_at]).encode("utf-8")


def create_approval(plan: ActionPlan, approver: str, reason: str, key: bytes) -> ApprovalRecord:
    if plan.status != "PROPOSED":
        raise ApprovalError(f"plano em estado {plan.status} não pode ser aprovado", code="INVALID_STATE")
    if not plan.validation or not plan.validation.ok:
        raise ApprovalError("plano não passou na validação determinística", code="PLAN_INVALID")
    if plan.compute_hash() != plan.plan_hash:
        raise ApprovalError("plano foi alterado após ser selado", code="PLAN_TAMPERED")
    if not _APPROVER_RE.match(approver or ""):
        raise ApprovalError("identificação do aprovador inválida", code="INVALID_APPROVER")
    if not reason or not reason.strip():
        raise ApprovalError("motivo da aprovação é obrigatório", code="APPROVAL_REASON_REQUIRED")
    at = datetime.now(timezone.utc).isoformat()
    sig = hmac.new(key, _payload(plan.plan_id, plan.plan_hash, plan.expected_source_sha256, approver, at), hashlib.sha256).hexdigest()
    return ApprovalRecord(plan_id=plan.plan_id, plan_hash=plan.plan_hash, base_sha256=plan.expected_source_sha256,
                          approver=approver, reason=reason.strip(), approved_at=at, signature=sig)


def verify_approval(plan: ActionPlan, record: ApprovalRecord | None, key: bytes) -> None:
    if record is None:
        raise ApprovalError("plano sem aprovação humana registrada")
    current = plan.compute_hash()
    if current != plan.plan_hash or record.plan_hash != current:
        raise ApprovalError("aprovação não corresponde ao plano atual (plano editado)", code="APPROVAL_STALE")
    if record.base_sha256 != plan.expected_source_sha256 or record.plan_id != plan.plan_id:
        raise ApprovalError("aprovação emitida para outra base/plano", code="APPROVAL_MISMATCH")
    expected = hmac.new(key, _payload(record.plan_id, record.plan_hash, record.base_sha256, record.approver, record.approved_at),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, record.signature):
        raise ApprovalError("assinatura da aprovação inválida", code="APPROVAL_FORGED")
