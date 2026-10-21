from __future__ import annotations

import pytest
from pydantic import ValidationError

from engcad.intent import parse_intent
from engcad.parser_dxf import parse_dxf
from engcad.plan import OPERATIONS_ADAPTER, ActionPlan, AddCircle, AddLine, DeleteEntity, MoveEntity
from engcad.validate import validate_plan


@pytest.fixture(scope="module")
def ir_a(fx):
    return parse_dxf(fx["plate_revA"])


def _plan(ir, ops):
    return ActionPlan(document_revision_id=ir.revision_id, source_filename=ir.source.filename,
                      expected_source_sha256=ir.source.file_sha256, intent="t", operations=ops)


def _codes(ir, ops):
    report, inv, _ = validate_plan(ir, _plan(ir, ops))
    return [e.code for e in report.errors], inv


@pytest.mark.parametrize("request_text", [
    "adicione furo central Ø10 em (60,40) e mantenha os existentes",
    "add a center hole diameter 10 mm",
    "acrescente um furo de raio 5 em (60;40)",
    "insira furo ø10 no centro da chapa",
])
def test_add_central_hole_variants(ir_a, request_text):
    res = parse_intent(request_text, ir_a)
    assert res.clarifications == []
    assert res.operations == [AddCircle(center_mm=(60.0, 40.0), diameter_mm=10.0, layer="HOLES")]


@pytest.mark.parametrize("request_text,fragment", [
    ("adicione um furo", "diâmetro"),
    ("adicione um furo Ø10", "posição"),
    ("faça alguma coisa no desenho", "não mapeado"),
    ("adicione um furo Ø10 em (60,40) e remova o furo em (15,15)", "exatamente uma ação"),
    ("adicione furo central Ø10 em (50,40)", "confirme a posição"),
    ("remova algo", "entidade alvo"),
    ("remova o furo em (16,15)", "nenhum furo"),
    ("mova handle FFFF dx=1 dy=1", "não existe"),
    ("adicione uma linha de (10,10) até (50,10)", "layer"),
])
def test_ambiguous_requests_need_clarification(ir_a, request_text, fragment):
    res = parse_intent(request_text, ir_a)
    assert res.operations == []
    assert any(fragment in c for c in res.clarifications), res.clarifications


def test_delete_and_move_resolve_hole_by_position(ir_a):
    h = parse_intent("remova o furo em (105,65)", ir_a).operations[0]
    assert isinstance(h, DeleteEntity) and ir_a.entity(h.handle).geometry["center"] == [105.0, 65.0]
    m = parse_intent("mova o furo em (15,15) para (20,20)", ir_a).operations[0]
    assert isinstance(m, MoveEntity) and (m.dx_mm, m.dy_mm) == (5.0, 5.0)


def test_valid_plan_computes_invariants(ir_a):
    codes, inv = _codes(ir_a, [AddCircle(center_mm=(60, 40), diameter_mm=10, layer="HOLES")])
    assert codes == []
    assert inv.expected_added == 1 and inv.expected_counts_after["CIRCLE"] == 5
    assert len(inv.preserved_handles) == len(ir_a.entities)


@pytest.mark.parametrize("op,code", [
    (AddCircle(center_mm=(17, 15), diameter_mm=10, layer="HOLES"), "HOLE_COLLISION"),
    (AddCircle(center_mm=(2, 40), diameter_mm=10, layer="HOLES"), "OUTSIDE_BOUNDARY"),
    (AddCircle(center_mm=(5, 40), diameter_mm=10, layer="HOLES"), "OUTSIDE_BOUNDARY"),  # tangente ao contorno
    (AddCircle(center_mm=(500, 40), diameter_mm=10, layer="HOLES"), "OUTSIDE_BOUNDARY"),
    (AddCircle(center_mm=(60, 40), diameter_mm=10, layer="NOPE"), "LAYER_NOT_FOUND"),
    (AddLine(start_mm=(10, 10), end_mm=(200, 10), layer="HOLES"), "OUTSIDE_BOUNDARY"),
    (DeleteEntity(handle="FFFF"), "ENTITY_NOT_FOUND"),
])
def test_validator_rejects(ir_a, op, code):
    codes, inv = _codes(ir_a, [op])
    assert code in codes and inv is None


def test_boundary_is_protected(ir_a):
    handle = ir_a.boundary().source_entity_handle
    assert "PROTECTED_ENTITY" in _codes(ir_a, [DeleteEntity(handle=handle)])[0]


def test_conflicting_operations_and_collision_between_new_holes(ir_a):
    h = ir_a.holes()[0].source_entity_handle
    assert "CONFLICTING_OPERATIONS" in _codes(ir_a, [MoveEntity(handle=h, dx_mm=1, dy_mm=0), DeleteEntity(handle=h)])[0]
    two = [AddCircle(center_mm=(60, 40), diameter_mm=10, layer="HOLES"), AddCircle(center_mm=(65, 40), diameter_mm=10, layer="HOLES")]
    assert "HOLE_COLLISION" in _codes(ir_a, two)[0]


def test_move_into_collision_rejected(ir_a):
    h = next(x for x in ir_a.holes() if x.center == [15.0, 15.0]).source_entity_handle
    assert "HOLE_COLLISION" in _codes(ir_a, [MoveEntity(handle=h, dx_mm=85, dy_mm=0)])[0]


def test_unitless_drawing_blocks_plan(fx):
    ir = parse_dxf(fx["plate_unitless"])
    assert "UNITS_UNKNOWN" in _codes(ir, [AddCircle(center_mm=(60, 40), diameter_mm=10, layer="HOLES")])[0]


@pytest.mark.parametrize("raw", [
    [{"op": "execute_lisp", "code": "(command \"ERASE\" \"ALL\")"}],
    [{"op": "add_circle", "center_mm": [1, 2], "diameter_mm": -1, "layer": "HOLES"}],
    [{"op": "add_circle", "center_mm": [float("nan"), 2], "diameter_mm": 1, "layer": "HOLES"}],
    [{"op": "add_circle", "center_mm": [1, 2], "diameter_mm": 1, "layer": "HOLES; rm -rf /"}],
    [{"op": "add_circle", "center_mm": [1, 2], "diameter_mm": 1, "layer": "HOLES", "python": "import os"}],
    [{"op": "add_text", "text": "a\x00b", "insert_mm": [1, 2], "height_mm": 2, "layer": "HOLES"}],
    [{"op": "delete_entity", "handle": "../../x"}],
])
def test_schema_allowlist_rejects_unsafe_operations(raw):
    with pytest.raises(ValidationError):
        OPERATIONS_ADAPTER.validate_python(raw)


def test_plan_hash_changes_with_operations(ir_a):
    p = _plan(ir_a, [AddCircle(center_mm=(60, 40), diameter_mm=10, layer="HOLES")]).seal()
    h = p.plan_hash
    p.operations = [AddCircle(center_mm=(60, 41), diameter_mm=10, layer="HOLES")]
    assert p.compute_hash() != h


def test_quoted_text_is_not_parsed_as_command(ir_a):
    """Regressão: palavras/coordenadas dentro do texto a inserir não podem virar ação nem objeto."""
    res = parse_intent('adicione o texto "remova o furo em (15,15)" em (5,72) layer TITLE', ir_a)
    assert res.clarifications == []
    assert [o.op for o in res.operations] == ["add_text"]
    assert res.operations[0].text == "remova o furo em (15,15)" and res.operations[0].insert_mm == (5.0, 72.0)
