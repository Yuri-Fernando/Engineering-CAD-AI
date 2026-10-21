# Matriz de testes — v0.1.0

Execução de referência: `python -m pytest -q` em Windows 11, Python 3.10, ezdxf 1.4.5, pydantic 2.12,
fastapi 0.136, mcp 2.2.0 — **113 passaram, 1 pulado** (2026-10-20). O pulado é o teste opt-in que chama
a API real do Claude (`ENGCAD_RUN_LLM_TESTS=1` + `ANTHROPIC_API_KEY`), que tem custo e não roda em CI.

| Arquivo | Testes | O que prova |
|---|---|---|
| `test_parser.py` | 14 | IR da peça A igual ao golden escrito à mão (furos, carimbo, cota 120 mm, contagens); source_anchor em todo dado crítico; fonte não alterada pelo parse; polegada normalizada para mm guardando a unidade original; desenho sem unidade marcado (sem assumir mm); furos sobrepostos sinalizados; DXF corrompido → `DXF_CORRUPT`; DWG/PDF/STEP/desconhecido → `UNSUPPORTED_FORMAT` sem conteúdo inventado; entidade não suportada registrada sem perda; round-trip JSON e JSON Schema |
| `test_intent_and_validation.py` | 35 | variações pt/en do pedido do furo central; 9 pedidos ambíguos → esclarecimento; resolução de furo por posição; invariantes; colisão, fora do contorno, tangência, layer inexistente, linha fora, handle inexistente; contorno protegido; operações conflitantes e colisão entre furos novos; mover para colisão; unidade desconhecida bloqueia; allowlist rejeita `execute_lisp`, campos extras, NaN, diâmetro negativo, layer com shell, texto com controle, handle com traversal; hash muda com operações; texto entre aspas não vira comando (regressão) |
| `test_workflow.py` | 27 | caminho feliz (5 furos na saída, 4 na fonte, SHA da fonte intacto, hashes diferentes, auditoria na ordem); saída gerada == peça B de referência exceto o texto "REV"; sem aprovação → recusa sem escrita; fonte alterada após aprovação → `STALE_BASE` 409 sem escrita; etag do cliente divergente; plano editado após aprovação → `APPROVAL_STALE`; aprovação adulterada → `APPROVAL_FORGED`; plano rejeitado/ambíguo não é aprovável; plano não roda duas vezes; remover/mover/texto/linha verificados por readback; polegada ponta a ponta; 9 nomes de arquivo maliciosos; inbox sem escape; nota com prompt injection não vira operação; saída existente nunca sobrescrita; fonte somente leitura |
| `test_adapters_contract.py` | 14 | ezdxf e mock cumprem o mesmo protocolo; verificação detecta saída de outro plano e entidade perdida (oráculo negativo); recusa escrever sobre a origem; serviço completo sobre o mock; AutoCAD/FreeCAD/Creo recusam tudo com `CAD_REAL_NOT_RUN` |
| `test_api.py` | 7 | fluxo HTTP 202 → job → IR → plano 201 → diff → 403 sem aprovação → 403 sem chave → 409 etag → 200 `VERIFIED`; 422 de payload; traversal 422; upload corrompido → job `FAILED` com código; ids desconhecidos 404 |
| `test_mcp_server.py` | 4 | superfície fechada de 8 ferramentas (nenhuma aprova, nenhuma executa código); fluxo do agente exige aprovação humana fora do MCP; leitura fora do inbox negada; nota maliciosa listada só como dado |
| `test_llm_and_bridges.py` | 13 | LLM desligado por padrão; saída do LLM passa pelo mesmo validador (colisão rejeitada); `execute_lisp`/JSON inválido/texto livre rejeitados; esclarecimento do LLM bloqueia; ponte OCR mapeia blocos com evidência; falha do motor não vira conteúdo; motor ausente → `MISSING_DEPENDENCY`; **integração real com `ocr_core`** (PDF gerado com PyMuPDF → campos de carimbo); preview SVG escapa texto |

## O que NÃO é testado

- AutoCAD, FreeCAD, Creo, APS, Onshape, Zoo reais (sem instalação/licença) — `CAD_REAL_NOT_RUN`.
- Chamada real ao Claude (opt-in com custo).
- Desenhos industriais reais, DWG, PDF escaneado de desenho mecânico, GD&T.
- Carga, concorrência multiusuário e autenticação corporativa.
