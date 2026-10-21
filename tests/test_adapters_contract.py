"""Testes de contrato: todo adaptador que declara capacidade precisa cumpri-la do mesmo jeito."""

from __future__ import annotations

import json

import pytest

from engcad.adapters import CAPABILITIES, AutoCADAdapter, CadAdapter, CreoAdapter, EzdxfAdapter, FreeCADAdapter, MockCadAdapter
from engcad.errors import CadRealNotRunError, EngCadError
from engcad.parser_dxf import parse_dxf, sha256_file
from engcad.plan import ActionPlan, AddCircle, DeleteEntity
from engcad.service import EngCadService
from engcad.validate import validate_plan


@pytest.fixture(params=["ezdxf", "mock"])
def adapter_and_source(request, fx, tmp_path):
    if request.param == "ezdxf":
        return EzdxfAdapter(), fx["plate_revA"]
    ir = parse_dxf(fx["plate_revA"])
    p = tmp_path / "plate_revA.ir.json"
    p.write_text(json.dumps(ir.model_dump(mode="json")), encoding="utf-8")
    return MockCadAdapter(), p


def _sealed_plan(ir, ops):
    plan = ActionPlan(document_revision_id=ir.revision_id, source_filename=ir.source.filename,
                      expected_source_sha256=ir.source.file_sha256, intent="contract", operations=ops)
    report, inv, sim = validate_plan(ir, plan)
    plan.validation, plan.invariants = report, inv
    return plan.seal(), sim


def test_declares_protocol_and_capabilities(adapter_and_source):
    adapter, _ = adapter_and_source
    assert isinstance(adapter, CadAdapter)
    assert set(CAPABILITIES) <= adapter.capabilities
    for forbidden in ("execute_command", "execute_lisp", "execute_python", "run_script", "eval"):
        assert not hasattr(adapter, forbidden)


def test_read_list_simulate_apply_verify(adapter_and_source, tmp_path):
    adapter, src = adapter_and_source
    ir = adapter.read_document(src)
    assert len(adapter.list_entities(ir, dxftype="circle")) == 4
    assert len(adapter.list_entities(ir, layer="HOLES")) == 4
    plan, _ = _sealed_plan(ir, [AddCircle(center_mm=(60, 40), diameter_mm=10, layer="HOLES")])
    sim = adapter.simulate(ir, plan)
    assert sim.after_counts["CIRCLE"] == 5 and len(sim.diff.added) == 1
    before = sha256_file(src)
    out = adapter.apply_approved_plan(src, plan, tmp_path / f"out{adapter.file_suffix}")
    assert sha256_file(src) == before
    report = adapter.verify_output(ir, out, plan, sim, sha256_file(src))
    assert report.ok, [c for c in report.checks if not c.ok]


def test_verify_detects_wrong_output(adapter_and_source, tmp_path):
    """Oráculo negativo: aplicar um plano diferente do aprovado precisa reprovar no readback."""
    adapter, src = adapter_and_source
    ir = adapter.read_document(src)
    approved, sim = _sealed_plan(ir, [AddCircle(center_mm=(60, 40), diameter_mm=10, layer="HOLES")])
    other, _ = _sealed_plan(ir, [AddCircle(center_mm=(60, 30), diameter_mm=10, layer="HOLES")])
    out = adapter.apply_approved_plan(src, other, tmp_path / f"wrong{adapter.file_suffix}")
    report = adapter.verify_output(ir, out, approved, sim, sha256_file(src))
    assert not report.ok and not next(c for c in report.checks if c.name == "added_entities_match_plan").ok


def test_verify_detects_lost_entity(adapter_and_source, tmp_path):
    adapter, src = adapter_and_source
    ir = adapter.read_document(src)
    approved, sim = _sealed_plan(ir, [AddCircle(center_mm=(60, 40), diameter_mm=10, layer="HOLES")])
    hole = ir.holes()[0].source_entity_handle
    sabotage, _ = _sealed_plan(ir, [AddCircle(center_mm=(60, 40), diameter_mm=10, layer="HOLES"), DeleteEntity(handle=hole)])
    out = adapter.apply_approved_plan(src, sabotage, tmp_path / f"lost{adapter.file_suffix}")
    report = adapter.verify_output(ir, out, approved, sim, sha256_file(src))
    assert not next(c for c in report.checks if c.name == "existing_entities_preserved").ok


def test_refuses_to_write_over_source(adapter_and_source):
    adapter, src = adapter_and_source
    ir = adapter.read_document(src)
    plan, _ = _sealed_plan(ir, [AddCircle(center_mm=(60, 40), diameter_mm=10, layer="HOLES")])
    with pytest.raises(EngCadError) as exc:
        adapter.apply_approved_plan(src, plan, src)
    assert exc.value.code == "WRITE_TO_SOURCE_DENIED"


def test_mock_adapter_runs_full_service_flow(tmp_path, fx):
    ir = parse_dxf(fx["plate_revA"])
    p = tmp_path / "plate_revA.json"
    p.write_text(json.dumps(ir.model_dump(mode="json")), encoding="utf-8")
    svc = EngCadService(tmp_path / "ws", adapter=MockCadAdapter())
    rev = svc.ingest_file(p)
    plan = svc.propose(rev.revision_id, "adicione furo central Ø10")
    svc.approve(plan.plan_id, "Eng Teste", "contrato")
    assert svc.execute(plan.plan_id).status == "VERIFIED"


@pytest.mark.parametrize("cls", [AutoCADAdapter, FreeCADAdapter, CreoAdapter])
def test_commercial_adapters_are_explicitly_not_run(cls, tmp_path):
    a = cls()
    assert a.capabilities == frozenset()
    for method in ("read_document", "list_entities", "simulate", "apply_approved_plan", "verify_output"):
        with pytest.raises(CadRealNotRunError) as exc:
            getattr(a, method)(tmp_path / "x")
        assert exc.value.code == "CAD_REAL_NOT_RUN"
