from __future__ import annotations

import json
from pathlib import Path

import pytest

from engcad.fixtures import make_all
from engcad.service import EngCadService

GOLDEN = Path(__file__).parent / "fixtures" / "golden"


@pytest.fixture(scope="session")
def fx(tmp_path_factory) -> dict[str, Path]:
    return make_all(tmp_path_factory.mktemp("fixtures"))


@pytest.fixture()
def svc(tmp_path) -> EngCadService:
    return EngCadService(tmp_path / "ws")


@pytest.fixture()
def golden_a() -> dict:
    return json.loads((GOLDEN / "plate_revA.golden.json").read_text(encoding="utf-8"))


def approve_and_execute(svc: EngCadService, revision_id: str, request: str):
    plan = svc.propose(revision_id, request)
    assert plan.status == "PROPOSED", (plan.status, plan.clarifications, plan.validation)
    svc.approve(plan.plan_id, "Eng Teste", "teste automatizado")
    return plan, svc.execute(plan.plan_id, expected_source_sha256=plan.expected_source_sha256)
