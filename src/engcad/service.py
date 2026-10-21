"""Serviço de orquestração: intake -> IR -> plano -> preview -> aprovação -> escrita copy-on-write -> readback.

Estado durável em disco (workspace), trilha de auditoria append-only em ``audit.jsonl``. Os passos são
determinísticos; o planner LLM é opcional e só propõe.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .adapters.base import CadAdapter
from .adapters.ezdxf_adapter import EzdxfAdapter
from .approval import ApprovalRecord, create_approval, verify_approval
from .diff import EntityDiff, diff_by_geometry
from .errors import (
    ApprovalError,
    EngCadError,
    NotFoundError,
    PlanValidationError,
    StaleBaseError,
    UnsafeNameError,
    VerificationError,
)
from .intent import parse_intent
from .ir import EngineeringIR
from .parser_dxf import sha256_file
from .plan import ActionPlan, PlannerInfo
from .render import render_preview_svg
from .report import ChangeManifest, render_markdown
from .validate import SimulationResult, preconditions_for, risk_for, validate_plan

_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\- ]{0,120}$")
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_ID_RE = re.compile(r"^[A-Za-z0-9\-]{1,64}$")

TRANSITIONS = {
    "PROPOSED": {"APPROVED", "REJECTED"},
    "NEEDS_CLARIFICATION": set(),
    "REJECTED": set(),
    "APPROVED": {"EXECUTING", "FAILED"},
    "EXECUTING": {"COMPLETED", "FAILED"},
    "COMPLETED": set(),
    "FAILED": set(),
}


def safe_filename(name: str, suffix: str) -> str:
    """Aceita só nome simples (sem diretório, sem '..', sem caracteres de shell) com a extensão esperada."""
    if not isinstance(name, str) or "\x00" in name or "/" in name or "\\" in name or ".." in name:
        raise UnsafeNameError("nome de arquivo inseguro")
    if not _SAFE_NAME.match(name) or not name.lower().endswith(suffix.lower()):
        raise UnsafeNameError(f"nome de arquivo fora do padrão permitido (*{suffix})")
    if name.split(".")[0].upper() in _WINDOWS_RESERVED:
        raise UnsafeNameError("nome reservado do Windows")
    return name


def _check_id(value: str, what: str) -> str:
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise NotFoundError(f"{what} inválido")
    return value


class Workspace:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        for sub in ("sources", "ir", "plans", "approvals", "outputs", "jobs", "inbox", "tmp", ".engcad"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        key_file = self.root / ".engcad" / "approval.key"
        if not key_file.exists():
            key_file.write_bytes(secrets.token_bytes(32))
        self._key_file = key_file

    @property
    def approval_key(self) -> bytes:
        return self._key_file.read_bytes()

    def path(self, *parts: str) -> Path:
        p = self.root.joinpath(*parts).resolve()
        if self.root not in p.parents and p != self.root:
            raise UnsafeNameError("caminho fora do workspace")
        return p

    def write_json(self, rel: Path, data: dict) -> None:
        tmp = rel.with_suffix(rel.suffix + f".{uuid.uuid4().hex[:6]}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, rel)

    def read_json(self, rel: Path) -> dict:
        if not rel.is_file():
            raise NotFoundError(rel.name)
        return json.loads(rel.read_text(encoding="utf-8"))

    def audit(self, event: str, **data) -> None:
        rec = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **data}
        with open(self.root / "audit.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def audit_events(self) -> list[dict]:
        f = self.root / "audit.jsonl"
        if not f.exists():
            return []
        return [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]


class EngCadService:
    def __init__(self, workspace: Workspace | str | Path, adapter: CadAdapter | None = None, llm_planner=None):
        self.ws = workspace if isinstance(workspace, Workspace) else Workspace(workspace)
        self.adapter = adapter or EzdxfAdapter()
        self.llm_planner = llm_planner

    # ---------- intake ----------
    def ingest_file(self, path: str | Path, filename: str | None = None, parent_revision_id: str | None = None) -> EngineeringIR:
        path = Path(path)
        name = safe_filename(filename or path.name, self.adapter.file_suffix)
        if not path.is_file():
            raise NotFoundError(name)
        sha = sha256_file(path)
        rev = f"rev-{sha[:16]}"
        dest = self.ws.path("sources", rev, name)
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
            os.chmod(dest, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)  # fonte imutável
        ir = self.adapter.read_document(dest)
        if parent_revision_id:
            ir.lineage = ir.lineage.model_copy(update={"parent_revision_id": parent_revision_id})
        self.ws.write_json(self.ws.path("ir", f"{ir.revision_id}.json"), ir.model_dump(mode="json"))
        self.ws.audit("document_ingested", revision_id=ir.revision_id, filename=name, sha256=sha,
                      warnings=ir.quality.warnings, needs_review=ir.quality.needs_review)
        return ir

    def ingest_bytes(self, data: bytes, filename: str) -> EngineeringIR:
        name = safe_filename(filename, self.adapter.file_suffix)
        tmp = self.ws.path("tmp", f"{uuid.uuid4().hex}{self.adapter.file_suffix}")
        tmp.write_bytes(data)
        try:
            return self.ingest_file(tmp, filename=name)
        finally:
            tmp.unlink(missing_ok=True)

    def ingest_from_inbox(self, filename: str) -> EngineeringIR:
        name = safe_filename(filename, self.adapter.file_suffix)
        return self.ingest_file(self.ws.path("inbox", name), filename=name)

    def get_ir(self, revision_id: str) -> EngineeringIR:
        _check_id(revision_id, "revision_id")
        return EngineeringIR.model_validate(self.ws.read_json(self.ws.path("ir", f"{revision_id}.json")))

    def list_revisions(self) -> list[str]:
        return sorted(p.stem for p in self.ws.path("ir").glob("rev-*.json"))

    def source_path(self, revision_id: str) -> Path:
        _check_id(revision_id, "revision_id")
        files = list(self.ws.path("sources", revision_id).glob(f"*{self.adapter.file_suffix}"))
        if len(files) != 1:
            raise NotFoundError(f"fonte da revisão {revision_id}")
        return files[0]

    # ---------- planos ----------
    def _save_plan(self, plan: ActionPlan) -> None:
        self.ws.write_json(self.ws.path("plans", f"{plan.plan_id}.json"), plan.model_dump(mode="json"))

    def get_plan(self, plan_id: str) -> ActionPlan:
        _check_id(plan_id, "plan_id")
        return ActionPlan.model_validate(self.ws.read_json(self.ws.path("plans", f"{plan_id}.json")))

    def _transition(self, plan: ActionPlan, new: str) -> None:
        if new not in TRANSITIONS[plan.status]:
            raise EngCadError(f"transição inválida {plan.status} -> {new}", code="INVALID_STATE", details={"from": plan.status, "to": new})
        plan.status = new

    def propose(self, revision_id: str, request: str, planner: str = "deterministic") -> ActionPlan:
        ir = self.get_ir(revision_id)
        resolutions: list[str] = []
        if planner == "claude":
            if self.llm_planner is None:
                from .llm import ClaudePlanner
                self.llm_planner = ClaudePlanner()
            proposal = self.llm_planner.propose(request, ir)
            ops, clar = proposal.operations, proposal.clarifications
            info = PlannerInfo(kind="claude", model=proposal.model, input_tokens=proposal.input_tokens, output_tokens=proposal.output_tokens)
        elif planner == "deterministic":
            res = parse_intent(request, ir)
            ops, clar, resolutions = res.operations, res.clarifications, res.resolutions
            info = PlannerInfo(kind="deterministic")
        else:
            raise EngCadError(f"planner desconhecido: {planner}", code="UNKNOWN_PLANNER")
        plan = ActionPlan(document_revision_id=ir.revision_id, source_filename=ir.source.filename,
                          expected_source_sha256=ir.source.file_sha256, intent=request[:2000], operations=ops,
                          clarifications=clar, planner=info)
        if clar or not ops:
            plan.status = "NEEDS_CLARIFICATION"
            if not clar:
                plan.clarifications = ["nenhuma operação proposta"]
        else:
            report, invariants, _ = validate_plan(ir, plan)
            plan.validation, plan.invariants = report, invariants
            plan.status = "PROPOSED" if report.ok else "REJECTED"
            plan.risk_level = risk_for(plan)
            plan.preconditions = preconditions_for(plan)
        plan.seal()
        self._save_plan(plan)
        self.ws.audit("plan_proposed", plan_id=plan.plan_id, revision_id=ir.revision_id, status=plan.status,
                      planner=info.model_dump(), operations=[o.model_dump(mode="json") for o in plan.operations],
                      clarifications=plan.clarifications, resolutions=resolutions,
                      errors=[e.code for e in plan.validation.errors] if plan.validation else [])
        return plan

    def preview(self, plan_id: str) -> tuple[SimulationResult, Path]:
        plan = self.get_plan(plan_id)
        if not plan.operations:
            raise PlanValidationError("plano sem operações para pré-visualizar", code="EMPTY_PLAN")
        ir = self.get_ir(plan.document_revision_id)
        sim = self.adapter.simulate(ir, plan)
        out = self.ws.path("outputs", plan.plan_id)
        out.mkdir(parents=True, exist_ok=True)
        svg = out / "preview.svg"
        svg.write_text(render_preview_svg(ir.entities, sim, title=f"plano {plan.plan_id[:8]} — {plan.status}"), encoding="utf-8")
        self.ws.write_json(out / "simulation.json", sim.model_dump(mode="json", exclude={"predicted_entities"}))
        self.ws.audit("plan_previewed", plan_id=plan.plan_id, added=len(sim.diff.added), removed=len(sim.diff.removed),
                      modified=len(sim.diff.modified))
        return sim, svg

    def request_approval(self, plan_id: str, note: str = "") -> dict:
        plan = self.get_plan(plan_id)
        self.ws.audit("approval_requested", plan_id=plan.plan_id, plan_hash=plan.plan_hash, note=note[:500])
        return {"plan_id": plan.plan_id, "status": plan.status, "plan_hash": plan.plan_hash,
                "next_step": "um humano precisa aprovar fora do agente: engcad approve <plan_id> --approver ... --reason ..."}

    def approve(self, plan_id: str, approver: str, reason: str) -> ApprovalRecord:
        plan = self.get_plan(plan_id)
        record = create_approval(plan, approver, reason, self.ws.approval_key)
        self.ws.write_json(self.ws.path("approvals", f"{plan.plan_id}.json"), record.model_dump(mode="json"))
        self._transition(plan, "APPROVED")
        self._save_plan(plan)
        self.ws.audit("plan_approved", plan_id=plan.plan_id, plan_hash=plan.plan_hash, approver=approver, mode=record.mode)
        return record

    def get_approval(self, plan_id: str) -> ApprovalRecord | None:
        f = self.ws.path("approvals", f"{_check_id(plan_id, 'plan_id')}.json")
        return ApprovalRecord.model_validate(self.ws.read_json(f)) if f.exists() else None

    # ---------- execução ----------
    def execute(self, plan_id: str, expected_source_sha256: str | None = None) -> ChangeManifest:
        plan = self.get_plan(plan_id)
        if plan.status == "COMPLETED":
            raise EngCadError("plano já executado", code="PLAN_ALREADY_EXECUTED", details={"plan_id": plan_id})
        if plan.status != "APPROVED":
            raise ApprovalError(f"plano em estado {plan.status}; execução exige aprovação humana")
        approval = self.get_approval(plan_id)
        verify_approval(plan, approval, self.ws.approval_key)
        if expected_source_sha256 is not None and expected_source_sha256 != plan.expected_source_sha256:
            raise StaleBaseError("etag/sha informado não corresponde ao plano aprovado")
        src = self.source_path(plan.document_revision_id)
        current = sha256_file(src)
        if current != plan.expected_source_sha256:
            raise StaleBaseError("fonte mudou depois da aprovação", details={"expected": plan.expected_source_sha256, "current": current})

        base = self.adapter.read_document(src)  # re-parse: não confiar no IR em cache (TOCTOU)
        report, invariants, sim = validate_plan(base, plan)
        if not report.ok or invariants != plan.invariants:
            self._transition(plan, "FAILED")
            self._save_plan(plan)
            raise PlanValidationError("revalidação antes da escrita falhou", code="REVALIDATION_FAILED",
                                      details={"errors": [e.model_dump() for e in report.errors]})
        out_dir = self.ws.path("outputs", plan.plan_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(plan.source_filename).stem
        final = out_dir / f"{stem}__{plan.plan_id[:8]}{self.adapter.file_suffix}"
        staging = out_dir / f".staging{self.adapter.file_suffix}"
        if final.exists():
            raise EngCadError("saída já existe; nada é sobrescrito", code="OUTPUT_EXISTS", details={"file": final.name})
        self._transition(plan, "EXECUTING")
        self._save_plan(plan)
        self.ws.audit("plan_executing", plan_id=plan_id, adapter=self.adapter.name)
        try:
            self.adapter.apply_approved_plan(src, plan, staging)
            verification = self.adapter.verify_output(base, staging, plan, sim, sha256_file(src))
        except Exception:
            staging.unlink(missing_ok=True)
            self._transition(plan, "FAILED")
            self._save_plan(plan)
            raise
        approval_info = dict(approver=approval.approver, approved_at=approval.approved_at, approval_mode=approval.mode)
        if not verification.ok:
            staging.unlink(missing_ok=True)
            self._transition(plan, "FAILED")
            self._save_plan(plan)
            manifest = ChangeManifest(status="FAILED", plan_id=plan.plan_id, plan_hash=plan.plan_hash, intent=plan.intent,
                                      base_revision_id=base.revision_id, base_sha256=base.source.file_sha256,
                                      output_revision_id=None, output_sha256=None, output_file=None, adapter=self.adapter.name,
                                      planner=plan.planner.model_dump(), entity_diff=sim.diff, verification=verification,
                                      counts_before=sim.before_counts, counts_after=verification.readback_counts, **approval_info)
            self.ws.write_json(out_dir / "manifest.json", manifest.model_dump(mode="json"))
            self.ws.audit("plan_failed", plan_id=plan_id, failed_checks=[c.name for c in verification.checks if not c.ok])
            raise VerificationError("verificação por releitura falhou", details={"checks": [c.model_dump() for c in verification.checks if not c.ok]})

        os.replace(staging, final)
        out_ir = self.ingest_file(final, filename=final.name, parent_revision_id=base.revision_id)
        manifest = ChangeManifest(status="VERIFIED", plan_id=plan.plan_id, plan_hash=plan.plan_hash, intent=plan.intent,
                                  base_revision_id=base.revision_id, base_sha256=base.source.file_sha256,
                                  output_revision_id=out_ir.revision_id, output_sha256=out_ir.source.file_sha256,
                                  output_file=str(final.relative_to(self.ws.root)).replace("\\", "/"), adapter=self.adapter.name,
                                  planner=plan.planner.model_dump(), entity_diff=sim.diff, verification=verification,
                                  counts_before=sim.before_counts, counts_after=verification.readback_counts, **approval_info)
        self.ws.write_json(out_dir / "manifest.json", manifest.model_dump(mode="json"))
        (out_dir / "report.md").write_text(render_markdown(manifest), encoding="utf-8")
        self._transition(plan, "COMPLETED")
        self._save_plan(plan)
        self.ws.audit("plan_completed", plan_id=plan_id, output_revision_id=out_ir.revision_id,
                      output_sha256=out_ir.source.file_sha256, base_sha256=base.source.file_sha256)
        return manifest

    def compare(self, revision_a: str, revision_b: str) -> EntityDiff:
        return diff_by_geometry(self.get_ir(revision_a).entities, self.get_ir(revision_b).entities)
