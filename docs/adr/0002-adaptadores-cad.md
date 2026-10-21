# ADR 0002 — Ordem de adaptadores CAD: code-CAD/DXF primeiro, CAD "vivo" via MCP depois, nuvem por último

- **Status:** aceito (v0.1.0) — condicional ao CAD real de cada ambiente
- **Data:** 2026-10-20
- **Base:** [docs/research/integracao-agentes-cad.md](../research/integracao-agentes-cad.md)

## Contexto

Há três formas de ligar um agente a um CAD (pesquisa de 2026-10-20):

1. **CAD como código / arquivo neutro** — ezdxf (2D), CadQuery/build123d (3D). Headless,
   versionável, testável; é o caminho mais robusto e o que a comunidade mais usa.
2. **MCP ligado ao CAD aberto** — AutoCAD/clones via COM ou plugin .NET, FreeCAD via addon RPC,
   Fusion via add-in, SolidWorks via COM. Necessário quando o arquivo nativo (DWG, SLDPRT, PRT) importa.
3. **API em nuvem** — Autodesk Platform Services Design Automation (lote), Onshape FeatureScript MCP,
   Zoo text-to-CAD (KCL/STEP).

Riscos levantados na mesma pesquisa: vários servidores MCP comunitários expõem `execute_lisp`,
`execute_python` ou acesso total ao Python/SO do CAD — na prática, um shell; a autorização OAuth do
MCP é opcional e as anotações de ferramenta são dicas, não controle.

## Decisão

| Ordem | Adaptador | Estado nesta versão | Motivo |
|---|---|---|---|
| 1 | `EzdxfAdapter` (DXF 2D) | **implementado e testado** | sem licença, multiplataforma, diffs lógicos, testes determinísticos |
| 1 | `MockCadAdapter` (IR JSON) | **implementado e testado** | contrato do fluxo sem motor CAD |
| 2 | `AutoCADAdapter` | `CAD_REAL_NOT_RUN` | plugin .NET (transação + SaveAs de cópia) em Windows licenciado; COM/AutoLISP só como PoC de estação |
| 2 | `FreeCADAdapter` | `CAD_REAL_NOT_RUN` | addon RPC com ferramentas tipadas; validação de sólido/volume; sem Python livre |
| 2 | `CreoAdapter` | `CAD_REAL_NOT_RUN` | VB API/J-Link ou CREOSON auditado, conforme versão/licença |
| 3 | APS Design Automation / Onshape / Zoo | não iniciado | custo, credenciais e política de dados; aprovação precisa ocorrer antes do job |

Todo adaptador implementa o mesmo protocolo por capacidade — `read_document`, `list_entities`,
`simulate`, `apply_approved_plan`, `verify_output` — e passa pelos mesmos testes de contrato
(`tests/test_adapters_contract.py`). Nenhum expõe `execute_command`, AutoLISP, Python ou dispatch COM
arbitrário; os stubs comerciais recusam qualquer chamada com `CAD_REAL_NOT_RUN`.

## Consequências

- Integrar um CAD comercial é escrever um adaptador que passe nos testes de contrato numa instalação
  licenciada real — antes disso, ele continua marcado `CAD_REAL_NOT_RUN`.
- Antes de escolher o adaptador de produção é preciso inventariar o CAD/PDM/PLM em uso, versões,
  licenças, formatos prioritários e restrições de envio de dados para nuvem.
- Para peças 3D novas, o próximo passo natural é um adaptador build123d/CadQuery (gera STEP + DXF de
  vista) com verificação programática (bbox, volume, sólido válido).
