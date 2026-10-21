"""CLI ``engcad``: fixtures, inspeção, plano, preview, aprovação humana, execução, comparação e demo."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import NOT_FOR_MANUFACTURE, __version__
from .errors import EngCadError


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def _svc(args):
    from .service import EngCadService
    return EngCadService(args.workspace)


def cmd_fixtures(args):
    from .fixtures import make_all
    _print({k: str(v) for k, v in make_all(args.out).items()})


def cmd_inspect(args):
    from .parser_dxf import parse_dxf
    ir = parse_dxf(args.file)
    if args.json:
        _print(ir.model_dump(mode="json"))
        return
    _print({"revision_id": ir.revision_id, "sha256": ir.source.file_sha256, "units": ir.drawing.units,
            "units_original": ir.drawing.units_original, "drawing_number": ir.drawing.drawing_number.value,
            "part_number": ir.drawing.part_number.value, "revision": ir.drawing.revision.value,
            "layers": ir.geometry.layers, "entity_counts": ir.geometry.entity_counts,
            "holes": [{"handle": h.source_entity_handle, "center_mm": h.center, "diameter_mm": h.diameter.value} for h in ir.holes()],
            "dimensions": [{"anchor": d.source_anchor, "nominal": d.nominal, "unit": d.unit} for d in ir.dimensions],
            "quality": ir.quality.model_dump()})


def cmd_ingest(args):
    ir = _svc(args).ingest_file(args.file)
    _print({"revision_id": ir.revision_id, "warnings": ir.quality.warnings, "needs_review": ir.quality.needs_review})


def cmd_plan(args):
    plan = _svc(args).propose(args.revision_id, args.request, planner=args.planner)
    _print(plan.model_dump(mode="json"))


def cmd_preview(args):
    sim, svg = _svc(args).preview(args.plan_id)
    _print({"diff": sim.diff.model_dump(mode="json"), "after_counts": sim.after_counts, "preview_svg": str(svg)})


def cmd_approve(args):
    svc = _svc(args)
    plan = svc.get_plan(args.plan_id)
    if not args.yes:
        print(json.dumps({"plan_id": plan.plan_id, "intent": plan.intent, "operations": [o.model_dump(mode="json") for o in plan.operations],
                          "risk": plan.risk_level, "plan_hash": plan.plan_hash}, ensure_ascii=False, indent=2))
        if input("Aprovar este plano exato? digite 'aprovo': ").strip().lower() != "aprovo":
            print("não aprovado")
            return 1
    rec = svc.approve(args.plan_id, args.approver, args.reason)
    _print(rec.model_dump(mode="json", exclude={"signature"}))


def cmd_apply(args):
    m = _svc(args).execute(args.plan_id, expected_source_sha256=args.expected_sha)
    _print({"status": m.status, "output_file": m.output_file, "output_sha256": m.output_sha256,
            "checks": [c.model_dump() for c in m.verification.checks], "label": m.label})


def cmd_compare(args):
    from .diff import diff_by_geometry
    from .parser_dxf import parse_dxf
    d = diff_by_geometry(parse_dxf(args.a).entities, parse_dxf(args.b).entities)
    _print(d.model_dump(mode="json"))


def cmd_schema(args):
    from .ir import EngineeringIR
    from .plan import ActionPlan
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "engineering_ir.schema.json").write_text(json.dumps(EngineeringIR.model_json_schema(), indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "cad_action_plan.schema.json").write_text(json.dumps(ActionPlan.model_json_schema(), indent=1, ensure_ascii=False), encoding="utf-8")
    _print({"written": [str(out / "engineering_ir.schema.json"), str(out / "cad_action_plan.schema.json")]})


def cmd_adapters(_args):
    from .adapters import describe_all
    _print([{"adapter": "ezdxf", "status": "IMPLEMENTED_TESTED"}, {"adapter": "mock", "status": "IMPLEMENTED_TESTED"}] + describe_all())


def cmd_demo(args):
    """Fluxo ponta a ponta numa fixture sintética. A aprovação só ocorre com --approve (rotulada DEMO)."""
    from .fixtures import make_plate
    from .service import EngCadService
    ws = Path(args.workspace)
    svc = EngCadService(ws)
    src = make_plate(ws / "inbox" / "plate_revA.dxf")
    ir = svc.ingest_file(src)
    steps = {"1_ingest": {"revision_id": ir.revision_id, "holes": len(ir.holes()), "units": ir.drawing.units}}
    plan = svc.propose(ir.revision_id, args.request)
    steps["2_plan"] = {"plan_id": plan.plan_id, "status": plan.status, "operations": [o.model_dump(mode="json") for o in plan.operations],
                       "clarifications": plan.clarifications, "errors": [e.code for e in plan.validation.errors] if plan.validation else []}
    if plan.status != "PROPOSED":
        _print(steps)
        return 2
    sim, svg = svc.preview(plan.plan_id)
    steps["3_preview"] = {"added": len(sim.diff.added), "removed": len(sim.diff.removed), "svg": str(svg)}
    if not args.approve:
        steps["4_approval"] = "NEEDS_APPROVAL — rode de novo com --approve (demo) ou use `engcad approve`"
        _print(steps)
        return 0
    rec = svc.approve(plan.plan_id, "demo-operator", "aprovação de demonstração via --approve")
    steps["4_approval"] = {"approver": rec.approver, "mode": rec.mode}
    m = svc.execute(plan.plan_id, expected_source_sha256=plan.expected_source_sha256)
    steps["5_execute"] = {"status": m.status, "output_file": m.output_file, "holes_before": sim.before_counts.get("CIRCLE"),
                          "circles_after": m.counts_after.get("CIRCLE"), "source_unchanged": m.verification.checks[0].ok,
                          "report": str(ws / "outputs" / plan.plan_id / "report.md"), "label": NOT_FOR_MANUFACTURE}
    _print(steps)
    return 0


def cmd_serve_api(args):
    import uvicorn
    from .api import create_app
    uvicorn.run(create_app(args.workspace), host="127.0.0.1", port=args.port)


def cmd_serve_mcp(args):
    from .mcp_server import main as mcp_main
    mcp_main(args.workspace)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="engcad", description=f"Engineering-CAD-AI {__version__} — {NOT_FOR_MANUFACTURE}")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def ws(sp):
        sp.add_argument("--workspace", "-w", default="./engcad-workspace")
        return sp

    s = sub.add_parser("fixtures", help="gera fixtures sintéticas")
    s.add_argument("--out", default="./fixtures")
    s.set_defaults(fn=cmd_fixtures)
    s = sub.add_parser("inspect", help="lê um DXF e mostra o Engineering IR")
    s.add_argument("file")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_inspect)
    s = ws(sub.add_parser("ingest", help="registra DXF no workspace (fonte imutável)"))
    s.add_argument("file")
    s.set_defaults(fn=cmd_ingest)
    s = ws(sub.add_parser("plan", help="propõe plano a partir de pedido em linguagem natural"))
    s.add_argument("revision_id")
    s.add_argument("request")
    s.add_argument("--planner", choices=["deterministic", "claude"], default="deterministic")
    s.set_defaults(fn=cmd_plan)
    s = ws(sub.add_parser("preview", help="simula e gera preview.svg"))
    s.add_argument("plan_id")
    s.set_defaults(fn=cmd_preview)
    s = ws(sub.add_parser("approve", help="aprovação humana (modo demo HMAC local)"))
    s.add_argument("plan_id")
    s.add_argument("--approver", required=True)
    s.add_argument("--reason", required=True)
    s.add_argument("--yes", action="store_true", help="não perguntar (uso em script; continua sendo ato humano)")
    s.set_defaults(fn=cmd_approve)
    s = ws(sub.add_parser("apply", help="executa plano aprovado (copy-on-write + readback)"))
    s.add_argument("plan_id")
    s.add_argument("--expected-sha", default=None)
    s.set_defaults(fn=cmd_apply)
    s = sub.add_parser("compare", help="diff geométrico entre dois DXF")
    s.add_argument("a")
    s.add_argument("b")
    s.set_defaults(fn=cmd_compare)
    s = sub.add_parser("schema", help="exporta JSON Schema do IR e do plano")
    s.add_argument("--out", default="./schemas")
    s.set_defaults(fn=cmd_schema)
    sub.add_parser("adapters", help="lista adaptadores e status").set_defaults(fn=cmd_adapters)
    s = ws(sub.add_parser("demo", help="demo ponta a ponta em fixture sintética"))
    s.add_argument("--request", default="adicione furo central Ø10 em (60,40) e mantenha os existentes")
    s.add_argument("--approve", action="store_true", help="aprova o plano (DEMO, não é autenticação)")
    s.set_defaults(fn=cmd_demo)
    s = ws(sub.add_parser("serve-api", help="sobe a API FastAPI em 127.0.0.1"))
    s.add_argument("--port", type=int, default=8077)
    s.set_defaults(fn=cmd_serve_api)
    ws(sub.add_parser("serve-mcp", help="servidor MCP stdio")).set_defaults(fn=cmd_serve_mcp)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args) or 0
    except EngCadError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False, indent=2), file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
