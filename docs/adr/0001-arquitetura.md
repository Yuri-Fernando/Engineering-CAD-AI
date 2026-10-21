# ADR 0001 — Arquitetura: IR auditável, plano tipado, aprovação humana e escrita copy-on-write

- **Status:** aceito (v0.1.0)
- **Data:** 2026-10-20

## Contexto

Pedir a um modelo de linguagem que "desenhe" diretamente num CAD mistura três responsabilidades que
falham de jeitos diferentes: entender a intenção (onde o LLM é útil), calcular geometria (onde o LLM
erra e não deixa rastro) e gravar arquivo (onde um erro destrói trabalho). OCR sobre desenho vetorial
também é o caminho errado: o DXF já tem a geometria exata.

## Decisão

Separar o fluxo em camadas com fronteiras verificáveis:

```text
DXF ──► parser nativo (ezdxf) ──► Engineering IR v1 (mm, source_anchor, status, null quando desconhecido)
                                      │
pedido em linguagem natural ──► planner (regex determinístico | Claude opcional)
                                      │  só propõe operações da allowlist
                                      ▼
                          ActionPlan tipado (Pydantic, extra=forbid) + plan_hash + base_sha
                                      │
                          validador determinístico (contorno, folga, colisão, layer, handles,
                          unidades) + invariantes calculados + simulação/diff + preview SVG
                                      │
                          aprovação humana HMAC vinculada a plan_hash + base_sha
                                      │
                          adaptador CAD: grava em arquivo NOVO (staging) ─► readback independente
                                      │                                     ─► checa invariantes
                                      ▼
                          rename atômico + manifest + relatório + auditoria append-only
```

Regras que o código impõe (não só documenta):

1. **Fonte imutável.** O arquivo ingerido é copiado para `sources/<rev>/` como somente leitura; o
   adaptador recusa saída igual à origem; o SHA é conferido antes e depois da escrita.
2. **Allowlist fechada.** Cinco operações (`add_circle`, `add_line`, `add_text`, `move_entity`,
   `delete_entity`). Sem código, sem comandos. Campos extras são rejeitados pelo schema.
3. **Aprovação vinculada.** Qualquer mudança no plano muda `plan_hash` e invalida a aprovação;
   qualquer mudança na fonte gera `STALE_BASE` (HTTP 409).
4. **Revalidação no momento da escrita.** A fonte é re-lida (não o IR em cache) e o plano é validado
   de novo; invariantes precisam ser idênticos aos aprovados.
5. **Readback.** O arquivo gravado é reaberto por um parser independente do caminho de escrita e
   comparado com a simulação: entidades preservadas por handle e assinatura geométrica, adicionadas
   por multiconjunto de assinaturas, contagens e unidades.
6. **Ambiguidade bloqueia.** Pedido sem diâmetro, posição, layer ou alvo vira `NEEDS_CLARIFICATION`.
7. **Conteúdo de desenho é dado.** Notas/carimbo nunca alimentam o parser de intenção; no planner
   LLM vão delimitados como `<untrusted_drawing_text>` e a saída passa pelo mesmo validador.

## Consequências

- O fluxo roda offline, sem licença de CAD e sem chave de API (CI incluído).
- O LLM é substituível (Claude, modelo local ou nenhum) sem mudar a garantia de segurança.
- A aprovação demo (HMAC com chave local) **não** é autenticação corporativa; produção exige
  identidade real (OIDC/assinatura) e RBAC — registrado em Limitações.
- DXF não é DWG nem feature tree 3D; esses casos dependem de adaptadores licenciados (ADR 0002).
