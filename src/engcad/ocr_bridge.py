"""Ponte OPCIONAL para o motor documental do repositório OCR (pacote ``ocr_core``).

PDF e imagens de desenho não são CAD nativo: vão para o motor documental, que devolve blocos de texto com
evidência (página, bbox, método). Daqui só saem campos de carimbo encontrados literalmente no texto —
nenhuma cota é criada a partir de OCR. Sem ``ocr_core`` instalado/visível, o erro é explícito
(``MISSING_DEPENDENCY``), nunca texto substituto.

Configuração: ``ENGCAD_OCR_SRC`` (caminho para ``OCR/src``) e/ou ``ENGCAD_OCR_MODULE`` (padrão ``ocr_core``).
"""

from __future__ import annotations

import hashlib
import importlib
import os
import sys
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .errors import DependencyUnavailableError
from .ir import TextField
from .parser_dxf import _TITLE_RE


class OcrAnnotation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    page: int | None
    bbox: list[float] | None
    bbox_unit: str | None
    raw_text: str
    method: str
    engine: str | None
    source_anchor: str
    confidence: float | None
    status: Literal["inferred"] = "inferred"
    trust: Literal["untrusted_content"] = "untrusted_content"


class DocumentEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_sha256: str
    engine_status: str
    usable: bool
    engine_schema: str | None = None
    title_fields: dict[str, TextField] = Field(default_factory=dict)
    annotations: list[OcrAnnotation] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def load_engine():
    src = os.environ.get("ENGCAD_OCR_SRC")
    if src and Path(src).is_dir() and src not in sys.path:
        sys.path.insert(0, src)
    name = os.environ.get("ENGCAD_OCR_MODULE", "ocr_core")
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


def is_available() -> bool:
    return load_engine() is not None


def extract_document_evidence(path: str | Path, engine=None) -> DocumentEvidence:
    engine = engine or load_engine()
    if engine is None:
        raise DependencyUnavailableError("motor documental ocr_core indisponível (defina ENGCAD_OCR_SRC)",
                                         details={"hint": "PDF/imagem não são processados sem o motor documental"})
    path = Path(path)
    result = engine.extract(path)
    data = result.to_dict() if hasattr(result, "to_dict") else dict(result)
    status = str(data.get("status"))
    usable = bool(data.get("is_usable")) and status != "FAILED"
    ev = DocumentEvidence(source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), engine_status=status, usable=usable,
                          engine_schema=data.get("schema_version"), errors=list(data.get("errors") or []),
                          warnings=[str(w) for w in data.get("warnings") or []])
    if not usable:
        return ev  # falha não vira conteúdo
    found: dict[str, list[tuple[str, str]]] = {k: [] for k in _TITLE_RE}
    for b in data.get("blocks") or []:
        evd = b.get("evidence") or {}
        anchor = evd.get("anchor") or f"ocr:block:{b.get('block_id')}"
        ev.annotations.append(OcrAnnotation(id=str(b.get("block_id")), page=b.get("page"), bbox=b.get("bbox"),
                                            bbox_unit=b.get("bbox_unit"), raw_text=str(b.get("text", "")),
                                            method=str(evd.get("method", "unknown")), engine=evd.get("engine"),
                                            source_anchor=anchor, confidence=evd.get("confidence")))
        for line in str(b.get("text", "")).splitlines():
            for key, rx in _TITLE_RE.items():
                m = rx.match(line)
                if m:
                    found[key].append((m.group(1), anchor))
    for key, values in found.items():
        distinct = {v for v, _ in values}
        if len(distinct) == 1:
            ev.title_fields[key] = TextField(value=values[0][0], status="inferred", source_anchor=values[0][1])
        elif len(distinct) > 1:
            ev.warnings.append(f"CONFLICTING_TITLE_BLOCK:{key}")
    return ev
