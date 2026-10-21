# Changelog

Formato: [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) · versionamento semântico.

## [0.1.0] — 2026-10-20

MVP técnico: DXF → Engineering IR → plano tipado → preview → aprovação humana → revisão nova verificada.

### Adicionado
- **Engineering IR v1** (`engineering-ir/1.0.0`): Pydantic + JSON Schema (`schemas/`), `source_anchor`
  `dxf:handle:<H>` em todo dado crítico, `status` observed/inferred/reviewed, `None` quando desconhecido,
  coordenadas em mm guardando a unidade original (`$INSUNITS`).
- **Parser DXF nativo** (ezdxf 1.4.5): LINE, CIRCLE, ARC, LWPOLYLINE, TEXT, MTEXT, INSERT, DIMENSION;
  carimbo por regra; contorno externo e furos por regra explícita; entidades não suportadas registradas;
  detecção de formato por conteúdo (DWG/PDF/STEP/imagem → `UNSUPPORTED_FORMAT`).
- **Fixtures sintéticas por código**: placa 120×80 rev A/B, polegada, sem unidade, furos sobrepostos,
  nota com prompt injection, DXF truncado; golden escrito à mão.
- **CAD Action Plan v1**: allowlist `add_circle`/`add_line`/`add_text`/`move_entity`/`delete_entity`,
  `plan_hash`, `expected_source_sha256`, invariantes calculados, risco, pré-condições.
- **Parser de intenção determinístico** (pt-BR/en) com `NEEDS_CLARIFICATION`; **planner Claude opcional**
  desligado por padrão (`ENGCAD_ALLOW_CLOUD_LLM=1`), saída validada pelo mesmo schema/validador.
- **Validador**: contorno com folga, colisão entre furos (existentes e novos), layer, handles, contorno
  protegido, operações conflitantes, unidades desconhecidas.
- **Simulação + diff semântico** (por handle e por geometria) e **preview SVG**.
- **Aprovação humana** HMAC local vinculada a `plan_hash` + SHA da base (modo demo rotulado).
- **Adaptadores**: ezdxf (copy-on-write) e mock (IR JSON) com testes de contrato; AutoCAD/FreeCAD/Creo
  documentados como `CAD_REAL_NOT_RUN`.
- **Readback independente** com 9 checks e **manifest/relatório** (`NOT FOR MANUFACTURE`).
- **Serviço com workspace** (fontes somente leitura, auditoria append-only, saída nunca sobrescrita,
  revalidação antes da escrita).
- **API FastAPI** (202/201/403/404/409/422), **servidor MCP** (8 ferramentas, nenhuma aprova ou executa
  código) e **CLI** `engcad` (`demo`, `inspect`, `plan`, `preview`, `approve`, `apply`, `compare`, `schema`).
- **Ponte opcional para o motor documental `ocr_core`** (repositório OCR) para PDF/imagem.
- 114 testes (113 passam, 1 opt-in com custo pulado); CI Linux/Windows × Python 3.10/3.12.
- Documentação: ADR 0001 (arquitetura), ADR 0002 (adaptadores CAD), pesquisa de integração agente↔CAD,
  matriz de testes, evidências da demo.

### Corrigido durante o desenvolvimento
- Texto entre aspas no pedido ("adicione o texto \"... furo ...\"") era lido como objeto/ação; o
  conteúdo citado agora é removido antes da detecção (teste de regressão).
- DXF truncado levantava `StopIteration` sem código; toda falha de leitura vira `DXF_CORRUPT`.
- Ruído de ponto flutuante na conversão polegada→mm (14.999999999999998) quebrava comparação exata;
  geometria normalizada é arredondada a 1e-9 mm.
