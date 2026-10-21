"""Adaptador mock: o "documento CAD" é um Engineering IR em JSON.

Serve para testes de contrato do fluxo sem depender de motor CAD e como referência do que um adaptador
real precisa cumprir. Não simula fidelidade de nenhum CAD comercial.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..errors import CorruptDocumentError, EngCadError, NotFoundError
from ..ir import EngineeringIR
from ..plan import ActionPlan
from ..validate import simulate
from .base import CAPABILITIES, AdapterMixin


class MockCadAdapter(AdapterMixin):
    name = "mock"
    capabilities = frozenset(CAPABILITIES)
    file_suffix = ".json"

    def read_document(self, path: Path) -> EngineeringIR:
        path = Path(path)
        if not path.is_file():
            raise NotFoundError(path.name)
        raw = path.read_bytes()
        try:
            ir = EngineeringIR.model_validate_json(raw)
        except Exception as exc:
            raise CorruptDocumentError("IR JSON inválido") from exc
        sha = hashlib.sha256(raw).hexdigest()
        ir.source = ir.source.model_copy(update={"file_sha256": sha, "filename": path.name, "parser": "mock"})
        ir.revision_id = f"rev-{sha[:16]}"
        return ir

    def apply_approved_plan(self, source: Path, plan: ActionPlan, staging_output: Path) -> Path:
        source, staging_output = Path(source).resolve(), Path(staging_output).resolve()
        if source == staging_output:
            raise EngCadError("saída não pode ser o arquivo de origem", code="WRITE_TO_SOURCE_DENIED")
        base = self.read_document(source)
        sim = simulate(base, plan.operations)
        next_handle = max(int(e.handle, 16) for e in base.entities) + 1 if base.entities else 1
        entities = []
        for e in sim.predicted_entities:
            if e.handle.startswith("NEW-"):
                h = format(next_handle, "X")
                next_handle += 1
                e = e.model_copy(update={"handle": h, "source_anchor": f"mock:handle:{h}"})
            entities.append(e)
        out = base.model_copy(deep=True)
        out.entities = entities
        out.geometry = out.geometry.model_copy(update={"entity_count": len(entities), "entity_counts": sim.after_counts})
        out.lineage = out.lineage.model_copy(update={"parent_revision_id": base.revision_id})
        staging_output.parent.mkdir(parents=True, exist_ok=True)
        staging_output.write_text(json.dumps(out.model_dump(mode="json"), ensure_ascii=False, indent=1), encoding="utf-8")
        return staging_output
