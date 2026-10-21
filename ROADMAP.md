# Roadmap

Estados: ✅ concluído e testado · 🟡 parcial · ⏳ planejado · ⛔ bloqueado por licença/acesso.

| Fase | Entrega | Estado | Evidência / dependência |
|---|---|---|---|
| F0 — Base | pacote, CI, ADRs, fixtures sintéticas, golden | ✅ | `tests/`, `docs/adr/`, `.github/workflows/ci.yml` |
| F1 — Parse + IR | parser DXF nativo, IR v1, unidades, anchors | ✅ | `test_parser.py` |
| F3 — Plano | intenção → plano tipado, allowlist, validador, invariantes | ✅ | `test_intent_and_validation.py` |
| F4 — Execução segura | preview/diff, aprovação vinculada, copy-on-write, readback | ✅ | `test_workflow.py`, `test_adapters_contract.py` |
| F6 — Agente | MCP fechado + planner Claude opcional | 🟡 | testado com cliente falso; chamada real é opt-in e não foi executada nesta versão |
| F7 — Interface | API + CLI + relatório Markdown/SVG | 🟡 | sem dashboard web |
| F2 — Conhecimento | índice híbrido (BM25 + embeddings) com citação por `source_anchor` e filtro por revisão | ⏳ | depende de corpus de desenhos sintéticos maior |
| F5 — Similaridade | features geométricas + texto + regras, com benchmark rotulado | ⏳ | pesos só depois de pares anotados |
| F8a — CAD 3D code-CAD | adaptador build123d/CadQuery (STEP + DXF de vista) com verificação de volume/sólido | ⏳ | — |
| F8b — AutoCAD | plugin .NET em estação licenciada; APS para lote | ⛔ | licença e máquina Windows com AutoCAD |
| F8c — Creo / FreeCAD | VB API/J-Link/CREOSON; addon RPC tipado | ⛔/⏳ | licença Creo; FreeCAD só precisa de instalação |
| F8d — Produção | identidade real (OIDC), RBAC, Postgres, filas, OpenTelemetry/MLflow | ⏳ | só com demanda medida |
| F9 — Documentos raster | PDF/imagem via `ocr_core` → candidatos de cota com revisão humana | 🟡 | ponte de carimbo testada; extração de cotas não iniciada |
