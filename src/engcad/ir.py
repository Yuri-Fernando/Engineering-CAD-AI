"""Engineering IR v1 — representação intermediária auditável de um desenho técnico.

Regras do contrato:
- todo dado crítico carrega ``source_anchor`` (``dxf:handle:<H>``) apontando para a origem;
- desconhecido é ``None`` — nada é preenchido por suposição;
- ``status`` distingue o que foi observado no arquivo, inferido por regra ou revisado por humano;
- coordenadas são normalizadas para mm; a unidade original fica registrada.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import __version__

SCHEMA_VERSION = "engineering-ir/1.0.0"

FieldStatus = Literal["observed", "inferred", "reviewed"]
EvidenceMethod = Literal["native_geometry", "native_text", "rule", "ocr", "llm", "human"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(_Strict):
    anchor: str
    method: EvidenceMethod
    page: int | None = None
    bbox: list[float] | None = None
    raw_text: str | None = None


class TextField(_Strict):
    """Campo de metadado (carimbo). ``value`` None quando não encontrado no desenho."""

    value: str | None = None
    status: FieldStatus | None = None
    source_anchor: str | None = None
    confidence: float | None = None


class Entity(_Strict):
    handle: str
    dxftype: str
    layer: str
    supported: bool
    source_anchor: str
    # Geometria normalizada em mm (ou em unidade do desenho se as unidades forem desconhecidas).
    geometry: dict[str, Any] = Field(default_factory=dict)


class Quantity(_Strict):
    value: float
    unit: Literal["mm"] = "mm"


class Feature(_Strict):
    id: str
    kind: Literal["circular_hole", "outer_boundary"]
    status: FieldStatus
    confidence: float
    interpretation_rule: str
    source_anchor: str
    source_entity_handle: str
    center: list[float] | None = None
    diameter: Quantity | None = None
    bbox: list[float] | None = None


class Dimension(_Strict):
    id: str
    type: str
    nominal: float | None
    unit: Literal["mm"] | None
    tolerance: dict[str, float | None] = Field(default_factory=lambda: {"plus": None, "minus": None})
    status: FieldStatus
    source_anchor: str


class Annotation(_Strict):
    id: str
    kind: Literal["text", "mtext"]
    raw_text: str
    insert: list[float] | None
    status: FieldStatus
    source_anchor: str
    # Conteúdo de desenho é dado não confiável: nunca é interpretado como instrução.
    trust: Literal["untrusted_content"] = "untrusted_content"


class Source(_Strict):
    file_sha256: str
    filename: str
    mime: str = "image/vnd.dxf"
    parser: str = "ezdxf"
    parser_version: str
    dxf_version: str | None = None


class DrawingInfo(_Strict):
    drawing_number: TextField = Field(default_factory=TextField)
    part_number: TextField = Field(default_factory=TextField)
    revision: TextField = Field(default_factory=TextField)
    title: TextField = Field(default_factory=TextField)
    material: TextField = Field(default_factory=TextField)
    units: Literal["mm"] | None
    units_original: str
    insunits: int | None
    mm_per_unit: float | None


class GeometrySummary(_Strict):
    entity_count: int
    entity_counts: dict[str, int]
    layers: list[str]
    bounding_box_mm: list[float] | None


class Quality(_Strict):
    coverage: float
    unsupported: list[dict[str, str]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    needs_review: bool = False


class Lineage(_Strict):
    parent_revision_id: str | None = None
    generator: str = f"engcad {__version__}"
    model_id: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class EngineeringIR(_Strict):
    schema_version: Literal["engineering-ir/1.0.0"] = SCHEMA_VERSION
    document_id: str
    revision_id: str
    source: Source
    drawing: DrawingInfo
    geometry: GeometrySummary
    entities: list[Entity]
    features: list[Feature]
    dimensions: list[Dimension]
    annotations: list[Annotation]
    quality: Quality
    lineage: Lineage = Field(default_factory=Lineage)

    def entity(self, handle: str) -> Entity | None:
        for e in self.entities:
            if e.handle == handle:
                return e
        return None

    def holes(self) -> list[Feature]:
        return [f for f in self.features if f.kind == "circular_hole"]

    def boundary(self) -> Feature | None:
        return next((f for f in self.features if f.kind == "outer_boundary"), None)


def json_schema() -> dict:
    return EngineeringIR.model_json_schema()
