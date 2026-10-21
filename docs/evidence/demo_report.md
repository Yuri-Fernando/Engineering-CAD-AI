# Relatório de alteração CAD — VERIFIED

> R&D / NOT FOR MANUFACTURE — sem validação estrutural, normativa ou de fabricação.

| Campo | Valor |
|---|---|
| Pedido | adicione furo central Ø10 em (60,40) e mantenha os existentes |
| Plano | `91cef522485a4036a701b6f804c7bc5d` (hash `f42c9359c2664779…`) |
| Base | `rev-db122da5aefdab9f` sha256 `db122da5aefdab9f…` |
| Saída | `outputs/91cef522485a4036a701b6f804c7bc5d/plate_revA__91cef522.dxf` sha256 `df24305605abf29a…` |
| Aprovação | demo-operator em 2026-10-20T20:50:29.246407+00:00 (DEMO_LOCAL_HMAC — não é autenticação corporativa) |
| Adaptador / planner | ezdxf / deterministic  |
| Entidades antes → depois | {'LWPOLYLINE': 1, 'CIRCLE': 4, 'TEXT': 5, 'DIMENSION': 1} → {'LWPOLYLINE': 1, 'CIRCLE': 5, 'TEXT': 5, 'DIMENSION': 1} |

## Diff de entidades
- adicionadas: 1; removidas: 0; modificadas: 0; inalteradas: 11

## Verificação por releitura (readback)
| Check | OK | Detalhe |
|---|---|---|
| source_unchanged | PASS | sha fonte agora=db122da5aefd esperado=db122da5aefd |
| output_is_new_file | PASS |  |
| units_unchanged | PASS | mm -> mm |
| existing_entities_preserved | PASS | 11 preservadas; divergentes=[] |
| removed_entities_absent | PASS | ainda presentes=[] |
| moved_entities_at_target | PASS | divergentes=[] |
| added_entities_match_plan | PASS | adicionadas no arquivo=1 previstas=1 |
| entity_counts_match | PASS | lido={'LWPOLYLINE': 1, 'CIRCLE': 5, 'TEXT': 5, 'DIMENSION': 1} esperado={'LWPOLYLINE': 1, 'CIRCLE': 5, 'TEXT': 5, 'DIMENSION': 1} |
| no_unsupported_entities_introduced | PASS | [] |

_Gerado por engcad 0.1.0 em 2026-10-20T20:50:29.509417+00:00._
