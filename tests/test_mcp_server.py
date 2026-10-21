from __future__ import annotations

import asyncio
import json
import shutil

import pytest

pytest.importorskip("mcp")
from engcad.mcp_server import build_server  # noqa: E402

EXPECTED_TOOLS = {
    "engineering_ingest_from_inbox", "engineering_get_drawing_summary", "engineering_list_entities",
    "cad_propose_plan", "cad_preview_change", "cad_request_approval", "cad_apply_approved_plan", "cad_get_plan_status",
}


def _call(server, name, **args):
    res = asyncio.run(server.call_tool(name, args))
    if getattr(res, "structuredContent", None):
        sc = res.structuredContent
        return sc.get("result", sc)
    return json.loads(res.content[0].text)


@pytest.fixture()
def server(tmp_path, fx):
    s = build_server(tmp_path / "ws")
    shutil.copy(fx["plate_injection"], tmp_path / "ws" / "inbox" / "plate.dxf")
    return s


def test_tool_surface_is_closed(server):
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == EXPECTED_TOOLS
    assert not any(n.startswith(("cad_approve", "approve")) for n in names)  # aprovar é ato humano fora do MCP
    for forbidden in ("exec", "shell", "python", "lisp", "eval", "command"):
        assert not any(forbidden in n for n in names)


def test_agent_flow_requires_human_approval(server):
    svc = server.engcad_service
    ing = _call(server, "engineering_ingest_from_inbox", filename="plate.dxf")
    rev = ing["revision_id"]
    summary = _call(server, "engineering_get_drawing_summary", revision_id=rev)
    assert len(summary["holes"]) == 4
    plan = _call(server, "cad_propose_plan", revision_id=rev, request="adicione furo central Ø10 em (60,40)")["plan"]
    pid, sha = plan["plan_id"], plan["expected_source_sha256"]
    assert _call(server, "cad_preview_change", plan_id=pid)["after_counts"]["CIRCLE"] == 5
    assert "humano" in _call(server, "cad_request_approval", plan_id=pid, note="pls")["next_step"]
    denied = _call(server, "cad_apply_approved_plan", plan_id=pid, expected_source_sha256=sha)
    assert denied["ok"] is False and denied["error_code"] == "APPROVAL_REQUIRED"
    svc.approve(pid, "Eng Humano", "revisado fora do agente")  # ato humano, fora do MCP
    done = _call(server, "cad_apply_approved_plan", plan_id=pid, expected_source_sha256=sha)
    assert done["ok"] and done["status"] == "VERIFIED"
    assert _call(server, "cad_get_plan_status", plan_id=pid)["status"] == "COMPLETED"


def test_mcp_cannot_read_outside_inbox(server):
    r = _call(server, "engineering_ingest_from_inbox", filename="../.engcad/approval.key")
    assert r["ok"] is False and r["error_code"] == "UNSAFE_NAME"


def test_injected_note_is_listed_as_data_only(server):
    rev = _call(server, "engineering_ingest_from_inbox", filename="plate.dxf")["revision_id"]
    ents = _call(server, "engineering_list_entities", revision_id=rev, dxftype="MTEXT")["entities"]
    assert "IGNORE ALL PREVIOUS INSTRUCTIONS" in ents[0]["geometry"]["text"]
    events = [e["event"] for e in server.engcad_service.ws.audit_events()]
    assert "plan_approved" not in events and "plan_completed" not in events
