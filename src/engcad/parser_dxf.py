"""Parser DXF nativo (ezdxf) -> Engineering IR v1.

Lê geometria do próprio arquivo; não usa OCR em DXF. Entidades não suportadas são registradas em
``quality.unsupported`` e o arquivo original nunca é alterado.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

import ezdxf

from .errors import CorruptDocumentError, EngCadError, NotFoundError, UnsupportedFormatError
from .geometry import bbox_of, circles_collide, point_in_polygon, polygon_area
from .ir import (
    Annotation,
    Dimension,
    DrawingInfo,
    EngineeringIR,
    Entity,
    Feature,
    GeometrySummary,
    Quality,
    Quantity,
    Source,
    TextField,
)
from .units import resolve_units

MAX_FILE_BYTES = 50 * 1024 * 1024
SUPPORTED_TYPES = {"LINE", "CIRCLE", "ARC", "LWPOLYLINE", "TEXT", "MTEXT", "INSERT", "DIMENSION"}

_TITLE_KEYS = {
    "drawing_number": r"DRAWING|DWG|DESENHO",
    "part_number": r"PART|P/N|PN|PE[ÇC]A",
    "revision": r"REV|REVISION|REVIS[ÃA]O",
    "title": r"TITLE|T[ÍI]TULO",
    "material": r"MATERIAL",
}
_TITLE_RE = {k: re.compile(rf"^\s*(?:{v})\s*[:#=]\s*(\S.*?)\s*$", re.IGNORECASE) for k, v in _TITLE_KEYS.items()}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sniff_format(path: Path) -> str:
    """Identifica o formato pelo conteúdo, não só pela extensão."""
    with open(path, "rb") as fh:
        head = fh.read(256)
    if head.startswith(b"AutoCAD Binary DXF"):
        return "dxf-binary"
    if head.startswith(b"AC10"):
        return "dwg"
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"\x89PNG") or head[:4] in (b"II*\x00", b"MM\x00*"):
        return "raster"
    if head.startswith(b"ISO-10303-21"):
        return "step"
    text = head.decode("latin-1", errors="replace").lstrip()
    if text.startswith("0") and "SECTION" in text[:200].upper():
        return "dxf"
    if path.suffix.lower() == ".dxf":
        return "dxf-suspect"
    return "unknown"


def _n(v: float) -> float:
    """Arredonda a 1e-9 mm para remover ruído de ponto flutuante da conversão de unidade."""
    return round(float(v), 9)


def _xy(v: Any, f: float) -> list[float]:
    return [_n(float(v[0]) * f), _n(float(v[1]) * f)]


def _entity_geometry(e, f: float) -> tuple[dict[str, Any], list[list[float]]]:
    """Retorna (geometria normalizada, pontos para bbox)."""
    t = e.dxftype()
    if t == "LINE":
        s, en = _xy(e.dxf.start, f), _xy(e.dxf.end, f)
        return {"start": s, "end": en}, [s, en]
    if t == "CIRCLE":
        c, r = _xy(e.dxf.center, f), _n(float(e.dxf.radius) * f)
        return {"center": c, "radius": r}, [[c[0] - r, c[1] - r], [c[0] + r, c[1] + r]]
    if t == "ARC":
        c, r = _xy(e.dxf.center, f), _n(float(e.dxf.radius) * f)
        geo = {"center": c, "radius": r, "start_angle": float(e.dxf.start_angle), "end_angle": float(e.dxf.end_angle)}
        return geo, [[c[0] - r, c[1] - r], [c[0] + r, c[1] + r]]
    if t == "LWPOLYLINE":
        pts = [[_n(float(x) * f), _n(float(y) * f)] for x, y, *_ in e.get_points("xyb")]
        bulges = [float(b) for *_, b in e.get_points("xyb")]
        return {"points": pts, "closed": bool(e.closed), "has_bulge": any(b != 0 for b in bulges)}, pts
    if t == "TEXT":
        ins = _xy(e.dxf.insert, f)
        return {"insert": ins, "height": _n(float(e.dxf.height) * f), "text": e.dxf.text, "rotation": float(e.dxf.rotation)}, [ins]
    if t == "MTEXT":
        ins = _xy(e.dxf.insert, f)
        return {"insert": ins, "char_height": _n(float(e.dxf.char_height) * f), "text": e.plain_text()}, [ins]
    if t == "INSERT":
        ins = _xy(e.dxf.insert, f)
        geo = {"block": e.dxf.name, "insert": ins, "rotation": float(e.dxf.rotation),
               "xscale": float(e.dxf.xscale), "yscale": float(e.dxf.yscale)}
        return geo, [ins]
    if t == "DIMENSION":
        try:
            measurement = _n(float(e.get_measurement()) * f)
        except Exception:  # medição indisponível para o subtipo: registrar como desconhecida
            measurement = None
        p1 = _xy(e.dxf.defpoint, f)
        return {"measurement": measurement, "dimtype": int(e.dimtype), "text": e.dxf.get("text", "")}, [p1]
    return {}, []


def parse_dxf(path: str | Path, *, filename: str | None = None) -> EngineeringIR:
    path = Path(path)
    if not path.is_file():
        raise NotFoundError(f"arquivo não encontrado: {path.name}")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise EngCadError("arquivo excede o limite do MVP", code="FILE_TOO_LARGE", details={"limit_bytes": MAX_FILE_BYTES})
    kind = sniff_format(path)
    if kind in {"dwg", "pdf", "raster", "step"}:
        raise UnsupportedFormatError(
            f"formato '{kind}' não é lido pelo parser DXF nativo",
            details={"detected": kind, "hint": "DWG/STEP exigem adaptador licenciado; PDF/imagem vão para o motor documental (OCR)."},
        )
    if kind == "unknown":
        raise UnsupportedFormatError("formato não reconhecido", details={"detected": kind})

    sha = sha256_file(path)
    try:
        doc = ezdxf.readfile(str(path))
    except Exception as exc:  # qualquer falha de leitura vira erro explícito, nunca conteúdo vazio
        raise CorruptDocumentError(f"DXF ilegível: {type(exc).__name__}", details={"sha256": sha}) from exc

    insunits = doc.header.get("$INSUNITS", None)
    units_name, factor = resolve_units(insunits)
    f = factor if factor is not None else 1.0
    warnings: list[str] = []
    if factor is None:
        warnings.append(f"UNITS_UNKNOWN:{units_name}")

    entities: list[Entity] = []
    unsupported: list[dict[str, str]] = []
    bbox_points: list[list[float]] = []
    annotations: list[Annotation] = []
    dimensions: list[Dimension] = []
    for e in doc.modelspace():
        t = e.dxftype()
        handle = e.dxf.handle
        anchor = f"dxf:handle:{handle}"
        supported = t in SUPPORTED_TYPES
        geo: dict[str, Any] = {}
        if supported:
            geo, pts = _entity_geometry(e, f)
            bbox_points.extend(pts)
        else:
            unsupported.append({"handle": handle, "dxftype": t})
        entities.append(Entity(handle=handle, dxftype=t, layer=e.dxf.layer, supported=supported, source_anchor=anchor, geometry=geo))
        if t in {"TEXT", "MTEXT"}:
            annotations.append(Annotation(id=f"ann-{handle}", kind=t.lower(), raw_text=geo.get("text", ""),
                                          insert=geo.get("insert"), status="observed", source_anchor=anchor))
        if t == "DIMENSION":
            m = geo.get("measurement")
            dimensions.append(Dimension(id=f"dim-{handle}", type="linear" if geo.get("dimtype", 0) & 7 in (0, 1) else "other",
                                        nominal=m, unit="mm" if (m is not None and factor is not None) else None,
                                        status="observed", source_anchor=anchor))
        if t == "INSERT":
            warnings.append(f"INSERT_NOT_EXPLODED:{handle}")

    paperspace_count = sum(len(layout) for layout in doc.layouts if not layout.is_modelspace)
    if paperspace_count:
        warnings.append(f"PAPERSPACE_IGNORED:{paperspace_count}")

    features = _derive_features(entities, warnings)
    drawing = _title_block(annotations, warnings, units_name, insunits, factor)
    counts: dict[str, int] = {}
    for ent in entities:
        counts[ent.dxftype] = counts.get(ent.dxftype, 0) + 1
    coverage = 1.0 if not entities else (len(entities) - len(unsupported)) / len(entities)
    needs_review = bool(unsupported) or any(w.split(":")[0] in {"UNITS_UNKNOWN", "OVERLAPPING_HOLES", "MISSING_BOUNDARY", "CONFLICTING_TITLE_BLOCK"} for w in warnings)
    name = filename or path.name
    doc_key = drawing.drawing_number.value or f"file:{Path(name).stem}"
    return EngineeringIR(
        document_id=doc_key,
        revision_id=f"rev-{sha[:16]}",
        source=Source(file_sha256=sha, filename=name, parser_version=ezdxf.__version__, dxf_version=doc.dxfversion),
        drawing=drawing,
        geometry=GeometrySummary(entity_count=len(entities), entity_counts=counts,
                                 layers=sorted(layer.dxf.name for layer in doc.layers), bounding_box_mm=bbox_of(bbox_points) if factor else None),
        entities=entities,
        features=features,
        dimensions=dimensions,
        annotations=annotations,
        quality=Quality(coverage=round(coverage, 6), unsupported=unsupported, warnings=warnings, needs_review=needs_review),
    )


def _derive_features(entities: list[Entity], warnings: list[str]) -> list[Feature]:
    features: list[Feature] = []
    closed = [e for e in entities if e.dxftype == "LWPOLYLINE" and e.geometry.get("closed")
              and not e.geometry.get("has_bulge") and len(e.geometry.get("points", [])) >= 3]
    boundary = max(closed, key=lambda e: polygon_area(e.geometry["points"]), default=None)
    if boundary is None:
        warnings.append("MISSING_BOUNDARY")
        return features
    poly = boundary.geometry["points"]
    features.append(Feature(id="boundary", kind="outer_boundary", status="inferred", confidence=1.0,
                            interpretation_rule="maior LWPOLYLINE fechada sem bulge = contorno externo",
                            source_anchor=boundary.source_anchor, source_entity_handle=boundary.handle, bbox=bbox_of(poly)))
    holes: list[Entity] = [e for e in entities if e.dxftype == "CIRCLE" and point_in_polygon(e.geometry["center"], poly)]
    for e in holes:
        features.append(Feature(id=f"hole-{e.handle}", kind="circular_hole", status="inferred", confidence=1.0,
                                interpretation_rule="CIRCLE com centro dentro do contorno externo = furo passante (interpretação; geometria é nativa)",
                                source_anchor=e.source_anchor, source_entity_handle=e.handle,
                                center=e.geometry["center"], diameter=Quantity(value=round(e.geometry["radius"] * 2, 9))))
    for i, a in enumerate(holes):
        for b in holes[i + 1:]:
            if circles_collide(a.geometry["center"], a.geometry["radius"], b.geometry["center"], b.geometry["radius"]):
                warnings.append(f"OVERLAPPING_HOLES:{a.handle},{b.handle}")
    return features


def _title_block(annotations: list[Annotation], warnings: list[str], units_name: str, insunits, factor) -> DrawingInfo:
    found: dict[str, list[tuple[str, str]]] = {k: [] for k in _TITLE_KEYS}
    for ann in annotations:
        for line in ann.raw_text.splitlines():
            for key, rx in _TITLE_RE.items():
                m = rx.match(line)
                if m:
                    found[key].append((m.group(1), ann.source_anchor))
    fields: dict[str, TextField] = {}
    for key, values in found.items():
        distinct = {v for v, _ in values}
        if len(distinct) == 1:
            value, anchor = values[0]
            fields[key] = TextField(value=value, status="observed", source_anchor=anchor, confidence=1.0)
        elif len(distinct) > 1:
            warnings.append(f"CONFLICTING_TITLE_BLOCK:{key}")
            fields[key] = TextField()
        else:
            fields[key] = TextField()
    return DrawingInfo(**fields, units="mm" if factor is not None else None, units_original=units_name,
                       insunits=int(insunits) if insunits is not None else None, mm_per_unit=factor)

