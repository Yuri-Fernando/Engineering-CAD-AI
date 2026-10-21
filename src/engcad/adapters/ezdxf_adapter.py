"""Adaptador ezdxf (DXF headless, multiplataforma). Escrita sempre em arquivo novo (copy-on-write)."""

from __future__ import annotations

from pathlib import Path

import ezdxf

from ..errors import EngCadError, PlanValidationError
from ..ir import EngineeringIR
from ..parser_dxf import parse_dxf
from ..plan import ActionPlan, AddCircle, AddLine, AddText, DeleteEntity, MoveEntity
from ..units import resolve_units
from .base import CAPABILITIES, AdapterMixin


class EzdxfAdapter(AdapterMixin):
    name = "ezdxf"
    capabilities = frozenset(CAPABILITIES)
    file_suffix = ".dxf"

    def read_document(self, path: Path) -> EngineeringIR:
        return parse_dxf(path)

    def apply_approved_plan(self, source: Path, plan: ActionPlan, staging_output: Path) -> Path:
        """Aplica as operações numa cópia em memória e grava em ``staging_output``. Nunca salva sobre ``source``."""
        source, staging_output = Path(source).resolve(), Path(staging_output).resolve()
        if source == staging_output:
            raise EngCadError("saída não pode ser o arquivo de origem", code="WRITE_TO_SOURCE_DENIED")
        doc = ezdxf.readfile(str(source))
        _, factor = resolve_units(doc.header.get("$INSUNITS", None))
        if factor is None:
            raise PlanValidationError("unidade do desenho desconhecida", code="UNITS_UNKNOWN")
        k = 1.0 / factor  # mm -> unidade do desenho
        msp = doc.modelspace()
        for op in plan.operations:
            if isinstance(op, AddCircle):
                msp.add_circle((op.center_mm[0] * k, op.center_mm[1] * k), op.diameter_mm / 2 * k, dxfattribs={"layer": op.layer})
            elif isinstance(op, AddLine):
                msp.add_line((op.start_mm[0] * k, op.start_mm[1] * k), (op.end_mm[0] * k, op.end_mm[1] * k), dxfattribs={"layer": op.layer})
            elif isinstance(op, AddText):
                msp.add_text(op.text, height=op.height_mm * k, dxfattribs={"layer": op.layer}).set_placement(
                    (op.insert_mm[0] * k, op.insert_mm[1] * k))
            elif isinstance(op, MoveEntity):
                e = doc.entitydb.get(op.handle)
                if e is None:
                    raise PlanValidationError(f"handle {op.handle} ausente", code="ENTITY_NOT_FOUND")
                e.translate(op.dx_mm * k, op.dy_mm * k, 0)
            elif isinstance(op, DeleteEntity):
                e = doc.entitydb.get(op.handle)
                if e is None:
                    raise PlanValidationError(f"handle {op.handle} ausente", code="ENTITY_NOT_FOUND")
                msp.delete_entity(e)
            else:  # pragma: no cover - allowlist fechada pelo schema
                raise PlanValidationError(f"operação não suportada: {op!r}", code="OPERATION_NOT_ALLOWED")
        staging_output.parent.mkdir(parents=True, exist_ok=True)
        doc.saveas(str(staging_output))
        return staging_output
