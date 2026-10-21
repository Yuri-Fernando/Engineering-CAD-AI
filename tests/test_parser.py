from __future__ import annotations

import math

import ezdxf
import pytest

from engcad.errors import CorruptDocumentError, UnsupportedFormatError
from engcad.ir import EngineeringIR, json_schema
from engcad.parser_dxf import parse_dxf, sha256_file


def _holes(ir):
    return sorted((tuple(h.center), h.diameter.value, ir.entity(h.source_entity_handle).layer) for h in ir.holes())


def test_rev_a_matches_golden(fx, golden_a):
    ir = parse_dxf(fx["plate_revA"])
    assert ir.drawing.units == golden_a["units"]
    assert ir.drawing.insunits == golden_a["insunits"]
    assert ir.drawing.drawing_number.value == golden_a["drawing_number"]
    assert ir.drawing.part_number.value == golden_a["part_number"]
    assert ir.drawing.revision.value == golden_a["revision"]
    assert ir.boundary().bbox == golden_a["boundary_bbox_mm"]
    expected = sorted((tuple(h["center_mm"]), h["diameter_mm"], h["layer"]) for h in golden_a["holes"])
    assert _holes(ir) == expected
    assert [d.nominal for d in ir.dimensions] == golden_a["linear_dimensions_mm"]
    assert ir.geometry.entity_counts == golden_a["entity_counts"]
    assert ir.quality.warnings == [] and ir.quality.coverage == 1.0 and not ir.quality.needs_review


def test_every_critical_field_has_source_anchor(fx):
    ir = parse_dxf(fx["plate_revA"])
    for e in ir.entities:
        assert e.source_anchor == f"dxf:handle:{e.handle}"
    for f in ir.features:
        assert f.source_anchor.startswith("dxf:handle:") and ir.entity(f.source_entity_handle)
    for d in ir.dimensions:
        assert d.source_anchor.startswith("dxf:handle:")
    assert ir.drawing.revision.source_anchor.startswith("dxf:handle:")
    assert ir.drawing.material.value is None and ir.drawing.material.status is None  # desconhecido = None


def test_rev_b_has_central_hole(fx):
    ir = parse_dxf(fx["plate_revB"])
    assert len(ir.holes()) == 5 and ((60.0, 40.0), 10.0, "HOLES") in _holes(ir)
    assert ir.drawing.revision.value == "B"


def test_parse_does_not_modify_source(fx):
    before = sha256_file(fx["plate_revA"])
    parse_dxf(fx["plate_revA"])
    assert sha256_file(fx["plate_revA"]) == before


def test_inch_drawing_normalized_to_mm_keeping_original_unit(fx):
    ir = parse_dxf(fx["plate_inch"])
    assert ir.drawing.units == "mm" and ir.drawing.units_original == "in" and ir.drawing.mm_per_unit == 25.4
    for (c, d, _), (ce, de) in zip(_holes(ir), sorted([((15.0, 15.0), 10.0), ((15.0, 65.0), 10.0), ((105.0, 15.0), 10.0), ((105.0, 65.0), 10.0)])):
        assert math.isclose(c[0], ce[0], abs_tol=1e-6) and math.isclose(c[1], ce[1], abs_tol=1e-6)
        assert math.isclose(d, de, abs_tol=1e-6)


def test_unitless_drawing_is_flagged_not_assumed_mm(fx):
    ir = parse_dxf(fx["plate_unitless"])
    assert ir.drawing.units is None and ir.drawing.mm_per_unit is None
    assert "UNITS_UNKNOWN:unitless" in ir.quality.warnings and ir.quality.needs_review
    assert ir.geometry.bounding_box_mm is None


def test_overlapping_holes_flagged(fx):
    ir = parse_dxf(fx["plate_overlap"])
    assert any(w.startswith("OVERLAPPING_HOLES:") for w in ir.quality.warnings) and ir.quality.needs_review


def test_corrupt_dxf_raises_explicit_error(fx):
    with pytest.raises(CorruptDocumentError) as exc:
        parse_dxf(fx["corrupt"])
    assert exc.value.code == "DXF_CORRUPT"


@pytest.mark.parametrize("name,content,detected", [
    ("drawing.dwg", b"AC1032\x00\x00binary", "dwg"),
    ("drawing.pdf", b"%PDF-1.7\n...", "pdf"),
    ("part.step", b"ISO-10303-21;\nHEADER;", "step"),
    ("notes.txt", b"hello world", "unknown"),
])
def test_unsupported_formats_rejected_without_fake_content(tmp_path, name, content, detected):
    p = tmp_path / name
    p.write_bytes(content)
    with pytest.raises(UnsupportedFormatError) as exc:
        parse_dxf(p)
    assert exc.value.code == "UNSUPPORTED_FORMAT" and exc.value.details["detected"] == detected


def test_unsupported_entity_registered_without_loss(tmp_path):
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (50, 0), (50, 50), (0, 50)], close=True)
    msp.add_ellipse((25, 25), major_axis=(10, 0), ratio=0.5)
    p = tmp_path / "ellipse.dxf"
    doc.saveas(p)
    ir = parse_dxf(p)
    assert ir.quality.unsupported and ir.quality.unsupported[0]["dxftype"] == "ELLIPSE"
    assert ir.quality.coverage == 0.5 and ir.quality.needs_review
    assert any(e.dxftype == "ELLIPSE" and not e.supported for e in ir.entities)


def test_ir_roundtrip_and_schema(fx):
    ir = parse_dxf(fx["plate_revA"])
    again = EngineeringIR.model_validate_json(ir.model_dump_json())
    assert again == ir
    schema = json_schema()
    assert schema["properties"]["schema_version"]["const"] == "engineering-ir/1.0.0"
