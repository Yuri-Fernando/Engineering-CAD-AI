# Worklog

## 2026-10-20 — v0.1.0

**Objetivo:** provar ponta a ponta, sem licença de CAD e sem chave de API, que um pedido em linguagem
natural pode virar uma revisão CAD nova com geometria calculada por código, aprovação humana e
verificação por releitura.

**Feito**
- Leitura da pesquisa de integração agente↔CAD (docs/research) e de uma PoC mínima de furo central em
  ezdxf usada como referência; o desenho foi reestruturado em camadas (ADR 0001).
- Implementados IR v1, parser, fixtures, plano, intenção, validador, simulação, diff, preview,
  aprovação, adaptadores (ezdxf, mock, stubs comerciais), readback, serviço, API, MCP, CLI, ponte OCR.
- Suíte: 114 testes (113 passam, 1 opt-in pulado). Demo `engcad demo --approve` gera
  `docs/evidence/demo_report.md` com os 9 checks em PASS.

**Achados reais**
1. Pedido `adicione o texto "REV B — furo central"` era bloqueado com "indique um único tipo de
   objeto": a palavra *furo* dentro das aspas contava como objeto. Correção: remover o trecho citado
   antes de detectar ação/objeto/coordenadas; teste de regressão com `"remova o furo em (15,15)"`
   dentro do texto.
2. DXF truncado fazia o ezdxf levantar `StopIteration` — exceção que não estava na lista capturada.
   Correção: qualquer falha de leitura vira `DXF_CORRUPT` explícito.
3. Furo em polegada voltava como 14.999999999999998 mm; arredondamento a 1e-9 mm na normalização.
4. Teste da superfície MCP falhava porque `cad_apply_approved_plan` contém a substring "approve":
   o teste foi corrigido para checar prefixo de ferramenta de aprovação, não substring.

**Ambiente:** Windows 11, Python 3.10 (instalação global), testes executados numa cópia local do
repositório fora da pasta sincronizada (o import a partir do drive sincronizado é lento).

**Próximo:** adaptador build123d (3D), índice híbrido com citação, benchmark EX-04 de pedidos.
