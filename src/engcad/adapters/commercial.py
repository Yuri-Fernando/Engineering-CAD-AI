"""Adaptadores de CAD comercial/desktop: contratos documentados, SEM implementação executada.

Status de todos: CAD_REAL_NOT_RUN — não há instalação/licença homologada neste ambiente. Cada classe
documenta o caminho de integração pesquisado (ver docs/adr/0002) e recusa qualquer chamada. Nenhum deles
terá ``execute_lisp``/``execute_python``/dispatch COM arbitrário exposto ao agente.
"""

from __future__ import annotations

from ..errors import CadRealNotRunError


class _NotRunAdapter:
    name = "not-run"
    capabilities: frozenset[str] = frozenset()
    file_suffix = ""
    integration_path = ""

    def _refuse(self, *_a, **_k):
        raise CadRealNotRunError(f"adaptador {self.name}: CAD_REAL_NOT_RUN — {self.integration_path}")

    read_document = list_entities = simulate = apply_approved_plan = verify_output = _refuse


class AutoCADAdapter(_NotRunAdapter):
    name = "autocad"
    file_suffix = ".dwg"
    integration_path = (
        "plugin .NET (ObjectARX Managed) numa estação Windows licenciada, transação no Database e SaveAs de cópia; "
        "alternativa em lote: Autodesk Platform Services Design Automation (WorkItem) com aprovação antes do job"
    )


class FreeCADAdapter(_NotRunAdapter):
    name = "freecad"
    file_suffix = ".FCStd"
    integration_path = (
        "addon RPC local do FreeCAD com ferramentas tipadas (sem execução livre de Python); "
        "validação de sólido/volume e export STEP após cada operação"
    )


class CreoAdapter(_NotRunAdapter):
    name = "creo"
    file_suffix = ".prt"
    integration_path = (
        "VB API/J-Link oficial ou CREOSON (JSON -> J-Link) auditado, conforme versão e licença instaladas; "
        "edição de feature tree só após inventário de capacidades"
    )


def describe_all() -> list[dict[str, str]]:
    return [{"adapter": c.name, "status": "CAD_REAL_NOT_RUN", "suffix": c.file_suffix, "integration_path": c.integration_path}
            for c in (AutoCADAdapter, FreeCADAdapter, CreoAdapter)]


__all__ = ["AutoCADAdapter", "FreeCADAdapter", "CreoAdapter", "describe_all"]
