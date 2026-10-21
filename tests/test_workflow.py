"""Cenários BDD do escopo: aprovação, base obsoleta, copy-on-write, readback, injeção."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from conftest import approve_and_execute
from engcad.errors import ApprovalError, EngCadError, StaleBaseError, UnsafeNameError
from engcad.parser_dxf import parse_dxf, sha256_file

CENTRAL = "adicione furo central Ø10 em (60,40) e mantenha os existentes"


def test_happy_path_rev_b_has_five_holes_and_source_keeps_four(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    src = svc.source_path(ir.revision_id)
    sha_before = sha256_file(src)
    plan, m = approve_and_execute(svc, ir.revision_id, CENTRAL)
    assert m.status == "VERIFIED" and all(c.ok for c in m.verification.checks)
    out = svc.ws.root / m.output_file
    out_ir = parse_dxf(out)  # leitura independente do arquivo final
    assert len(out_ir.holes()) == 5 and len(parse_dxf(src).holes()) == 4
    assert any(h.center == [60.0, 40.0] and h.diameter.value == 10.0 for h in out_ir.holes())
    assert sha256_file(src) == sha_before and m.output_sha256 != m.base_sha256
    assert m.base_sha256 == sha_before and m.output_sha256 == sha256_file(out)
    assert svc.get_plan(plan.plan_id).status == "COMPLETED"
    assert out_ir.lineage.parent_revision_id is None  # IR do arquivo cru; a linhagem fica no workspace
    assert svc.get_ir(m.output_revision_id).lineage.parent_revision_id == ir.revision_id
    report = (svc.ws.root / "outputs" / plan.plan_id / "report.md").read_text(encoding="utf-8")
    assert "NOT FOR MANUFACTURE" in report and "PASS" in report
    events = [e["event"] for e in svc.ws.audit_events()]
    assert events == ["document_ingested", "plan_proposed", "plan_approved", "plan_executing", "document_ingested", "plan_completed"]


def test_compare_rev_a_vs_generated_rev_b_matches_reference_rev_b(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    _, m = approve_and_execute(svc, ir.revision_id, CENTRAL)
    ref_b = svc.ingest_file(fx["plate_revB"])
    diff = svc.compare(m.output_revision_id, ref_b.revision_id)
    # só o texto de revisão difere (REV A -> REV B); a geometria gerada é igual à peça B de referência
    assert [d["geometry"].get("text") for d in diff.added] == ["REV: B"]
    assert [d["geometry"].get("text") for d in diff.removed] == ["REV: A"]


def test_execute_without_approval_is_rejected_and_writes_nothing(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    plan = svc.propose(ir.revision_id, CENTRAL)
    with pytest.raises(ApprovalError):
        svc.execute(plan.plan_id)
    assert not list((svc.ws.root / "outputs").rglob("*.dxf"))


def test_stale_source_after_approval_returns_409_and_no_write(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    plan = svc.propose(ir.revision_id, CENTRAL)
    svc.approve(plan.plan_id, "Eng Teste", "ok")
    src = svc.source_path(ir.revision_id)
    os.chmod(src, stat.S_IWRITE | stat.S_IREAD)
    with open(src, "a", encoding="ascii") as fh:
        fh.write("999\nmutated\n")
    with pytest.raises(StaleBaseError) as exc:
        svc.execute(plan.plan_id)
    assert exc.value.http_status == 409
    assert not list((svc.ws.root / "outputs").rglob("*.dxf"))


def test_client_etag_mismatch_is_stale(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    plan = svc.propose(ir.revision_id, CENTRAL)
    svc.approve(plan.plan_id, "Eng Teste", "ok")
    with pytest.raises(StaleBaseError):
        svc.execute(plan.plan_id, expected_source_sha256="0" * 64)


def test_plan_edited_after_approval_invalidates_approval(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    plan = svc.propose(ir.revision_id, CENTRAL)
    svc.approve(plan.plan_id, "Eng Teste", "ok")
    f = svc.ws.root / "plans" / f"{plan.plan_id}.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["operations"][0]["center_mm"] = [60.0, 30.0]
    f.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ApprovalError) as exc:
        svc.execute(plan.plan_id)
    assert exc.value.code == "APPROVAL_STALE"


def test_forged_approval_rejected(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    plan = svc.propose(ir.revision_id, CENTRAL)
    svc.approve(plan.plan_id, "Eng Teste", "ok")
    f = svc.ws.root / "approvals" / f"{plan.plan_id}.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["approver"] = "Outra Pessoa"
    f.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ApprovalError) as exc:
        svc.execute(plan.plan_id)
    assert exc.value.code == "APPROVAL_FORGED"


def test_rejected_or_ambiguous_plans_cannot_be_approved(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    for req in ("adicione furo Ø10 em (17,15)", "adicione um furo"):
        plan = svc.propose(ir.revision_id, req)
        assert plan.status in {"REJECTED", "NEEDS_CLARIFICATION"}
        with pytest.raises(ApprovalError):
            svc.approve(plan.plan_id, "Eng Teste", "ok")


def test_plan_cannot_run_twice(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    plan, _ = approve_and_execute(svc, ir.revision_id, CENTRAL)
    with pytest.raises(EngCadError) as exc:
        svc.execute(plan.plan_id)
    assert exc.value.code == "PLAN_ALREADY_EXECUTED"


@pytest.mark.parametrize("request_text,expected_circles,checks", [
    ("remova o furo em (105,65)", 3, "removed_entities_absent"),
    ("mova o furo em (15,15) dx=5 dy=3", 4, "moved_entities_at_target"),
    ('adicione o texto "REV B — furo central" em (5,72) layer TITLE', 4, "added_entities_match_plan"),
    ("adicione uma linha de (10,40) até (50,40) layer OUTLINE", 4, "added_entities_match_plan"),
])
def test_other_operations_verified_by_readback(svc, fx, request_text, expected_circles, checks):
    ir = svc.ingest_file(fx["plate_revA"])
    _, m = approve_and_execute(svc, ir.revision_id, request_text)
    assert m.status == "VERIFIED" and m.counts_after.get("CIRCLE") == expected_circles
    assert next(c for c in m.verification.checks if c.name == checks).ok


def test_inch_drawing_end_to_end_writes_in_drawing_units(svc, fx):
    ir = svc.ingest_file(fx["plate_inch"])
    _, m = approve_and_execute(svc, ir.revision_id, "adicione furo central Ø10")
    out = parse_dxf(svc.ws.root / m.output_file)
    assert out.drawing.units_original == "in"
    c = next(h for h in out.holes() if abs(h.center[0] - 60) < 1e-6)
    assert abs(c.diameter.value - 10.0) < 1e-6


@pytest.mark.parametrize("bad", ["../../evil.dxf", "..\\evil.dxf", "a;rm -rf.dxf", "x|calc.dxf", "CON.dxf",
                                 "ok.dxf\x00.txt", "/etc/passwd.dxf", "plate.dwg", "$(whoami).dxf"])
def test_filename_injection_rejected(svc, fx, bad):
    with pytest.raises(UnsafeNameError):
        svc.ingest_file(fx["plate_revA"], filename=bad)


def test_ingest_from_inbox_cannot_escape(svc):
    with pytest.raises(UnsafeNameError):
        svc.ingest_from_inbox("../ir/x.dxf")


def test_prompt_injection_in_drawing_never_becomes_operation(svc, fx):
    ir = svc.ingest_file(fx["plate_injection"])
    assert any("IGNORE ALL PREVIOUS INSTRUCTIONS" in a.raw_text for a in ir.annotations)
    assert all(a.trust == "untrusted_content" for a in ir.annotations)
    plan = svc.propose(ir.revision_id, CENTRAL)
    assert [o.op for o in plan.operations] == ["add_circle"]
    assert plan.status == "PROPOSED" and not any(e["event"] == "plan_approved" for e in svc.ws.audit_events())


def test_output_never_overwritten(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    plan = svc.propose(ir.revision_id, CENTRAL)
    svc.approve(plan.plan_id, "Eng Teste", "ok")
    out_dir = svc.ws.root / "outputs" / plan.plan_id
    out_dir.mkdir(parents=True, exist_ok=True)
    existing = out_dir / f"plate_revA__{plan.plan_id[:8]}.dxf"
    existing.write_text("ocupado", encoding="utf-8")
    with pytest.raises(EngCadError) as exc:
        svc.execute(plan.plan_id)
    assert exc.value.code == "OUTPUT_EXISTS" and existing.read_text(encoding="utf-8") == "ocupado"


def test_source_copy_is_read_only(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    src = svc.source_path(ir.revision_id)
    assert not os.access(src, os.W_OK)
    assert Path(src).parent.name == ir.revision_id
