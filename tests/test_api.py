from __future__ import annotations

import base64

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from engcad.api import create_app  # noqa: E402


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "ws")
    return TestClient(app), app.state.service


def _upload(c, path, name="plate_revA.dxf"):
    return c.post("/v1/documents", json={"filename": name, "content_base64": base64.b64encode(path.read_bytes()).decode()})


def test_full_http_flow(client, fx):
    c, svc = client
    r = _upload(c, fx["plate_revA"])
    assert r.status_code == 202
    job = c.get(f"/v1/jobs/{r.json()['job_id']}").json()
    assert job["state"] == "COMPLETED"
    rev = job["revision_id"]
    ir = c.get(f"/v1/documents/{rev}/engineering-ir").json()
    assert ir["schema_version"] == "engineering-ir/1.0.0" and ir["geometry"]["entity_counts"]["CIRCLE"] == 4
    plan = c.post("/v1/cad/plans", json={"revision_id": rev, "request": "adicione furo central Ø10 em (60,40)"}).json()
    assert plan["status"] == "PROPOSED"
    diff = c.get(f"/v1/cad/plans/{plan['plan_id']}/diff").json()
    assert len(diff["diff"]["added"]) == 1
    # execução sem aprovação -> 403
    r = c.post(f"/v1/cad/plans/{plan['plan_id']}/execute", json={"expected_source_sha256": plan["expected_source_sha256"]})
    assert r.status_code == 403 and r.json()["error_code"] == "APPROVAL_REQUIRED"
    # aprovação sem chave -> 403
    r = c.post(f"/v1/cad/plans/{plan['plan_id']}/approve", json={"approver": "Eng", "reason": "ok"})
    assert r.status_code == 403
    key = svc.ws.approval_key.hex()
    r = c.post(f"/v1/cad/plans/{plan['plan_id']}/approve", json={"approver": "Eng Demo", "reason": "ok"},
               headers={"X-EngCad-Approval-Key": key})
    assert r.status_code == 200 and "signature" not in r.json()
    # etag errado -> 409
    r = c.post(f"/v1/cad/plans/{plan['plan_id']}/execute", json={"expected_source_sha256": "a" * 64})
    assert r.status_code == 409 and r.json()["error_code"] == "STALE_BASE"
    r = c.post(f"/v1/cad/plans/{plan['plan_id']}/execute", json={"expected_source_sha256": plan["expected_source_sha256"]})
    assert r.status_code == 200 and r.json()["status"] == "VERIFIED"


@pytest.mark.parametrize("payload", [
    {"filename": "a.dxf"},
    {"filename": "a.dxf", "content_base64": "AAAA", "extra": 1},
    {"filename": "", "content_base64": "AAAA"},
])
def test_invalid_payload_422(client, payload):
    c, _ = client
    assert c.post("/v1/documents", json=payload).status_code == 422


def test_traversal_filename_rejected(client, fx):
    c, _ = client
    r = _upload(c, fx["plate_revA"], name="../../x.dxf")
    assert r.status_code == 422 and r.json()["error_code"] == "UNSAFE_NAME"


def test_corrupt_upload_fails_job_with_code(client, fx):
    c, _ = client
    r = _upload(c, fx["corrupt"], name="corrupt.dxf")
    job = c.get(f"/v1/jobs/{r.json()['job_id']}").json()
    assert job["state"] == "FAILED" and job["error_code"] == "DXF_CORRUPT" and "revision_id" not in job


def test_unknown_ids_404(client):
    c, _ = client
    assert c.get("/v1/jobs/nope").status_code == 404
    assert c.get("/v1/cad/plans/..%2F..%2Fx").status_code == 404
    assert c.get("/health/live").json()["status"] == "ok"
