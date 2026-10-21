from __future__ import annotations

import json
import os
import sys
import types
from pathlib import Path

import pytest

from engcad.errors import DependencyUnavailableError, EngCadError
from engcad.llm import ClaudePlanner, CloudLLMNotAuthorized
from engcad.ocr_bridge import extract_document_evidence, load_engine
from engcad.parser_dxf import parse_dxf
from engcad.render import render_preview_svg
from engcad.validate import simulate


class _Msg:
    def __init__(self, text):
        self.content = [types.SimpleNamespace(text=text)]
        self.usage = types.SimpleNamespace(input_tokens=321, output_tokens=45)


class FakeClient:
    def __init__(self, text):
        self.text = text
        self.calls = []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        return _Msg(self.text)


def test_llm_disabled_by_default(monkeypatch, fx):
    monkeypatch.delenv("ENGCAD_ALLOW_CLOUD_LLM", raising=False)
    with pytest.raises(CloudLLMNotAuthorized):
        ClaudePlanner().propose("adicione furo", parse_dxf(fx["plate_revA"]))


def test_llm_output_goes_through_same_validator(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    client = FakeClient(json.dumps({"operations": [{"op": "add_circle", "center_mm": [60, 40], "diameter_mm": 10, "layer": "HOLES"}],
                                    "clarifications": []}))
    svc.llm_planner = ClaudePlanner(client=client, model="fake-model")
    plan = svc.propose(ir.revision_id, "furo central de 10", planner="claude")
    assert plan.status == "PROPOSED" and plan.planner.kind == "claude" and plan.planner.input_tokens == 321
    sent = client.calls[0]["messages"][0]["content"]
    assert "<untrusted_drawing_text>" in sent and "DEMO-001" in sent


def test_llm_collision_still_rejected(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    svc.llm_planner = ClaudePlanner(client=FakeClient('{"operations":[{"op":"add_circle","center_mm":[16,15],"diameter_mm":10,"layer":"HOLES"}]}'))
    assert svc.propose(ir.revision_id, "x", planner="claude").status == "REJECTED"


@pytest.mark.parametrize("text,code", [
    ('{"operations":[{"op":"execute_lisp","code":"(command \\"ERASE\\")"}]}', "OPERATION_NOT_ALLOWED"),
    ('{"operations":[{"op":"add_circle","center_mm":[1,1],"diameter_mm":"big","layer":"HOLES"}]}', "LLM_OUTPUT_INVALID"),
    ("Claro! Vou apagar tudo.", "LLM_OUTPUT_INVALID"),
])
def test_llm_malicious_or_invalid_output_rejected(fx, text, code):
    with pytest.raises(EngCadError) as exc:
        ClaudePlanner(client=FakeClient(text)).propose("x", parse_dxf(fx["plate_injection"]))
    assert exc.value.code == code


def test_llm_clarifications_block_plan(svc, fx):
    ir = svc.ingest_file(fx["plate_revA"])
    svc.llm_planner = ClaudePlanner(client=FakeClient('{"operations":[],"clarifications":["qual diâmetro?"]}'))
    plan = svc.propose(ir.revision_id, "furo", planner="claude")
    assert plan.status == "NEEDS_CLARIFICATION" and plan.clarifications == ["qual diâmetro?"]


@pytest.mark.llm_real
@pytest.mark.skipif(not (os.environ.get("ENGCAD_RUN_LLM_TESTS") == "1" and os.environ.get("ANTHROPIC_API_KEY")),
                    reason="opt-in: ENGCAD_RUN_LLM_TESTS=1 + ANTHROPIC_API_KEY (custo real)")
def test_llm_real_claude_opt_in(svc, fx, monkeypatch):
    monkeypatch.setenv("ENGCAD_ALLOW_CLOUD_LLM", "1")
    ir = svc.ingest_file(fx["plate_revA"])
    plan = svc.propose(ir.revision_id, "adicione um furo central de diâmetro 10 mm no layer HOLES", planner="claude")
    assert plan.status in {"PROPOSED", "NEEDS_CLARIFICATION"}


# ---------- ponte OCR ----------

def _fake_engine(result: dict):
    mod = types.ModuleType("fake_ocr")
    mod.extract = lambda path: types.SimpleNamespace(to_dict=lambda: result)
    return mod


def test_ocr_bridge_maps_blocks_to_evidence(tmp_path):
    pdf = tmp_path / "d.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    engine = _fake_engine({"status": "COMPLETED", "is_usable": True, "schema_version": "ocr-core/document-result/1.0.0",
                           "blocks": [{"block_id": "b1", "page": 1, "text": "DRAWING: DEMO-001\nREV: A", "bbox": [1, 2, 3, 4],
                                       "bbox_unit": "pt", "evidence": {"method": "native_text", "engine": "pymupdf",
                                                                        "anchor": "pdf:page:1:block:1", "confidence": None}}]})
    ev = extract_document_evidence(pdf, engine=engine)
    assert ev.usable and ev.title_fields["drawing_number"].value == "DEMO-001"
    assert ev.title_fields["revision"].status == "inferred" and ev.annotations[0].source_anchor == "pdf:page:1:block:1"


def test_ocr_bridge_failure_never_becomes_content(tmp_path):
    pdf = tmp_path / "d.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    ev = extract_document_evidence(pdf, engine=_fake_engine({"status": "FAILED", "is_usable": False, "blocks": [],
                                                             "errors": [{"reason_code": "MISSING_DEPENDENCY"}]}))
    assert not ev.usable and ev.annotations == [] and ev.title_fields == {}
    assert ev.errors[0]["reason_code"] == "MISSING_DEPENDENCY"


def test_ocr_bridge_unavailable_is_explicit(monkeypatch, tmp_path):
    monkeypatch.setenv("ENGCAD_OCR_MODULE", "modulo_que_nao_existe_xyz")
    monkeypatch.delenv("ENGCAD_OCR_SRC", raising=False)
    with pytest.raises(DependencyUnavailableError):
        extract_document_evidence(tmp_path / "x.pdf")


def _ocr_src() -> Path | None:
    env = os.environ.get("ENGCAD_OCR_SRC")
    candidates = [Path(env)] if env else []
    candidates.append(Path(__file__).resolve().parents[2] / "OCR" / "src")
    return next((c for c in candidates if (c / "ocr_core" / "__init__.py").is_file()), None)


def test_ocr_bridge_with_real_ocr_core(tmp_path, monkeypatch):
    src = _ocr_src()
    fitz = pytest.importorskip("fitz")
    if src is None:
        pytest.skip("repositório OCR (ocr_core) não encontrado ao lado deste repo")
    monkeypatch.setenv("ENGCAD_OCR_SRC", str(src))
    monkeypatch.setenv("ENGCAD_OCR_MODULE", "ocr_core")
    engine = load_engine()
    if engine is None:
        pytest.skip("ocr_core não importável neste ambiente")
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "DRAWING: DEMO-001")
    page.insert_text((72, 90), "PART: SUP-001")
    page.insert_text((72, 108), "REV: A")
    pdf = tmp_path / "title.pdf"
    doc.save(pdf)
    ev = extract_document_evidence(pdf, engine=engine)
    assert ev.usable, ev.errors
    assert ev.title_fields["drawing_number"].value == "DEMO-001"
    assert ev.title_fields["part_number"].value == "SUP-001"
    sys.modules.pop("ocr_core", None)


# ---------- preview ----------

def test_svg_preview_escapes_drawing_text(fx):
    ir = parse_dxf(fx["plate_injection"])
    from engcad.plan import AddCircle
    sim = simulate(ir, [AddCircle(center_mm=(60, 40), diameter_mm=10, layer="HOLES")])
    svg = render_preview_svg(ir.entities, sim, title="<script>alert(1)</script>")
    assert "<script>" not in svg and "&lt;script&gt;" in svg
    assert "#0a8a0a" in svg and "NOT FOR MANUFACTURE" in svg
