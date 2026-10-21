"""API HTTP mínima (FastAPI): documentos, jobs, planos, diff, aprovação demo e execução.

Aprovação via HTTP exige o cabeçalho ``X-EngCad-Approval-Key`` com a chave local do workspace — modo DEMO,
claramente não é autenticação corporativa. Erros de domínio viram JSON com ``error_code`` e status HTTP.
"""

from __future__ import annotations

import base64
import hmac
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import __version__
from .errors import ApprovalError, EngCadError
from .service import EngCadService, _check_id, safe_filename

MAX_UPLOAD_BYTES = 20 * 1024 * 1024


class DocumentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=128)
    content_base64: str = Field(min_length=4, max_length=MAX_UPLOAD_BYTES * 2)


class PlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_id: str = Field(pattern=r"^rev-[0-9a-f]{16}$")
    request: str = Field(min_length=3, max_length=2000)
    planner: str = Field(default="deterministic", pattern=r"^(deterministic|claude)$")


class ApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approver: str = Field(min_length=2, max_length=80)
    reason: str = Field(min_length=1, max_length=500)


class ExecuteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def create_app(workspace: str | Path) -> FastAPI:
    svc = EngCadService(workspace)
    app = FastAPI(title="Engineering-CAD-AI", version=__version__)
    jobs_dir = svc.ws.path("jobs")

    def save_job(job: dict) -> None:
        svc.ws.write_json(jobs_dir / f"{job['job_id']}.json", job)

    @app.exception_handler(EngCadError)
    async def _domain_error(_: Request, exc: EngCadError):
        return JSONResponse(status_code=exc.http_status, content=exc.to_dict())

    @app.get("/health/live")
    def live():
        return {"status": "ok", "version": __version__}

    def _process(job_id: str, tmp: Path, filename: str) -> None:
        job = svc.ws.read_json(jobs_dir / f"{job_id}.json")
        job["state"] = "RUNNING"
        save_job(job)
        try:
            ir = svc.ingest_file(tmp, filename=filename)
            job.update(state="COMPLETED", revision_id=ir.revision_id, needs_review=ir.quality.needs_review)
        except EngCadError as exc:
            job.update(state="FAILED", error_code=exc.code, error=str(exc))
        finally:
            tmp.unlink(missing_ok=True)
            job["updated_at"] = datetime.now(timezone.utc).isoformat()
            save_job(job)

    @app.post("/v1/documents", status_code=202)
    def post_document(body: DocumentIn, background: BackgroundTasks):
        name = safe_filename(body.filename, svc.adapter.file_suffix)
        try:
            data = base64.b64decode(body.content_base64, validate=True)
        except Exception as exc:
            raise EngCadError("conteúdo base64 inválido", code="INVALID_PAYLOAD") from exc
        if len(data) > MAX_UPLOAD_BYTES:
            raise EngCadError("arquivo acima do limite", code="FILE_TOO_LARGE")
        job_id = uuid.uuid4().hex
        tmp = svc.ws.path("tmp", f"{job_id}{svc.adapter.file_suffix}")
        tmp.write_bytes(data)
        save_job({"job_id": job_id, "state": "QUEUED", "filename": name, "created_at": datetime.now(timezone.utc).isoformat()})
        background.add_task(_process, job_id, tmp, name)
        return {"job_id": job_id, "state": "QUEUED"}

    @app.get("/v1/jobs/{job_id}")
    def get_job(job_id: str):
        return svc.ws.read_json(jobs_dir / f"{_check_id(job_id, 'job_id')}.json")

    @app.get("/v1/documents/{revision_id}/engineering-ir")
    def get_ir(revision_id: str):
        return svc.get_ir(revision_id).model_dump(mode="json")

    @app.post("/v1/cad/plans", status_code=201)
    def post_plan(body: PlanIn):
        return svc.propose(body.revision_id, body.request, planner=body.planner).model_dump(mode="json")

    @app.get("/v1/cad/plans/{plan_id}")
    def get_plan(plan_id: str):
        return svc.get_plan(plan_id).model_dump(mode="json")

    @app.get("/v1/cad/plans/{plan_id}/diff")
    def get_diff(plan_id: str):
        sim, _ = svc.preview(plan_id)
        return sim.model_dump(mode="json", exclude={"predicted_entities"})

    @app.post("/v1/cad/plans/{plan_id}/approve")
    def approve(plan_id: str, body: ApproveIn, x_engcad_approval_key: str | None = Header(default=None)):
        expected = svc.ws.approval_key.hex()
        if not x_engcad_approval_key or not hmac.compare_digest(x_engcad_approval_key, expected):
            raise ApprovalError("aprovação exige a chave local do aprovador humano (modo demo)", code="APPROVER_NOT_AUTHENTICATED")
        return svc.approve(plan_id, body.approver, body.reason).model_dump(mode="json", exclude={"signature"})

    @app.post("/v1/cad/plans/{plan_id}/execute")
    def execute(plan_id: str, body: ExecuteIn):
        return svc.execute(plan_id, expected_source_sha256=body.expected_source_sha256).model_dump(mode="json")

    @app.get("/v1/audit")
    def audit(limit: int = 100):
        return svc.ws.audit_events()[-max(1, min(limit, 1000)):]

    app.state.service = svc
    return app

