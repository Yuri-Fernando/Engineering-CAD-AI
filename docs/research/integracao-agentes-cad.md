# Pesquisa — como ligar agentes de IA a sistemas CAD (MCP, API, CAD-como-código)

Data da pesquisa: 2026-10-20. Método: documentação oficial dos fornecedores, leitura de READMEs e
metadados de repositórios conferidos na API do GitHub (estrelas, licença, último push) naquela data.
Números de estrelas mudam; foram registrados só para dar ordem de grandeza. Nenhuma integração com CAD
comercial foi executada em instalação licenciada nesta pesquisa.

## 1. Conclusão

A técnica que funciona não é "o modelo desenha por coordenadas no CAD". É:

1. o modelo converte a intenção em **plano de ação tipado e limitado**;
2. serviços determinísticos **leem e calculam** a geometria pela API do CAD ou pelo arquivo;
3. um **validador independente** exige preview, diff e **aprovação humana** antes de gravar;
4. a escrita vai para **arquivo novo**, que é **reaberto e verificado**.

MCP é o transporte das ferramentas — não é motor de CAD nem permissão para comandos arbitrários.

## 2. Três jeitos de ligar um agente a um CAD

| Caminho | Como funciona | Quando usar | Limites |
|---|---|---|---|
| CAD como código | agente gera parâmetros/código build123d, CadQuery, OpenSCAD ou ezdxf; executa, renderiza, verifica e repete | peças e desenhos novos, CI, versionamento | não reproduz feature tree nativa; STEP não carrega histórico paramétrico |
| MCP ligado ao CAD aberto | plugin/addon dentro do CAD (FreeCAD, Fusion) ou automação COM/.NET (AutoCAD, SolidWorks) expõe ferramentas | quando o arquivo nativo (DWG, SLDPRT, PRT) é obrigatório | licença, estação Windows, estado de UI, threading COM, segurança dos servidores comunitários |
| API em nuvem | APS Design Automation (WorkItem em lote), Onshape FeatureScript MCP, Zoo text-to-CAD (KCL → B-rep/STEP) | lote/escala sem estação local, ou quando a plataforma já é usada | custo, credenciais, política de dados; aprovação tem de ocorrer antes do job |

## 3. Caminhos por ferramenta

- **DXF / ezdxf** — leitura e escrita de DXF em Python (licença MIT). Multiplataforma, rápido,
  testável. Não lê DWG; DXF e DWG não são equivalentes em fidelidade; associatividade e objetos
  customizados podem exigir outro motor.
- **AutoCAD .NET (ObjectARX Managed)** — controle profundo via transações no Database; exige
  instalação/licença, versão de API compatível e deploy de plugin. Não chamar de dentro de container
  Linux/WSL sem uma ponte Windows.
- **AutoLISP / ActiveX-COM** — baixa barreira para automação de estação; frágil para uso crítico
  (seleção de documento, estado de UI, concorrência). Automação por teclado não deve ser a camada
  principal.
- **Autodesk Platform Services (Design Automation)** — AppBundle + Activity + WorkItem, assíncrono,
  com status; não há interação humana durante o job, então a aprovação vem antes.
- **FreeCAD** — aberto, 3D paramétrico, scriptável; o MCP mais maduro (neka-nat/freecad-mcp) usa
  addon RPC e devolve captura de tela por chamada, com modo só-texto para economizar tokens.
- **CadQuery / build123d** — CAD paramétrico em Python sobre OpenCascade; base de agentes text-to-CAD
  com ciclo gerar → executar → renderizar → verificar.
- **PTC Creo** — APIs oficiais (TOOLKIT/OTK, J-Link, VB API) conforme versão e licença; CREOSON é
  um microserviço JSON → J-Link open source. Servidores MCP comunitários para Creo são exemplos, não
  integrações completas.
- **CATIA / NX / SolidWorks / Onshape** — não presumir que AutoCAD cubra o parque de ferramentas;
  inventariar CAD/PDM/PLM real antes de escolher SDK.

## 4. Repositórios de referência (conferidos em 2026-10-20)

| Repositório | Estrelas | Licença | Observação |
|---|---|---|---|
| earthtojake/text-to-cad | ~21,9 mil | MIT | skills de agente sobre build123d; gera STEP/STL/3MF/DXF/GLB e URDF/SDF; skill DXF com ezdxf que pede verificação programática |
| ahujasid/blender-mcp | ~31,8 mil | MIT | Blender (não é CAD paramétrico); bom modelo de arquitetura MCP + plugin |
| neka-nat/freecad-mcp | ~3,0 mil | MIT | FreeCAD por RPC; o mais maduro para FreeCAD |
| mixelpixx/KiCAD-MCP-Server | ~2,9 mil | MIT | esquemáticos e PCB no KiCad 9 |
| CadQuery/cadquery | ~6,0 mil | (NOASSERTION no GitHub) | CAD paramétrico Python (OCCT) |
| gumyr/build123d | ~3,5 mil | Apache-2.0 | CAD paramétrico Python (OCCT) |
| daobataotie/CAD-MCP | ~620 | MIT | AutoCAD, GstarCAD, ZWCAD via COM |
| AnCode666/multiCAD-mcp | ~140 | não informada | AutoCAD, ZWCAD, GstarCAD, BricsCAD |
| faust-machines/fusion360-mcp-server | ~130 | MIT | add-in + TCP, beta |
| blwfish/freecad-mcp | ~60 | LGPL-2.1 | 32 ferramentas + CAM; **dá acesso total a Python, arquivos e SO** |
| rishigundakaram/cadquery-mcp-server | ~20 | — | geração + verificação com CadQuery |
| ReverseZoom2151/harnesscad | <10 | — | "verifier-first" text-to-CAD |
| kerryshi/cad-agent | <10 | — | inglês → spec congelada → CadQuery → verificação derivada da spec |

Também triados por README (sem inspeção profunda de código): servidores MCP de AutoCAD com backend
COM + ezdxf e ferramentas de `drawing_diff`; um deles com `execute_lisp` arbitrário — se reutilizado,
desabilitar ou encapsular. Afirmações de quantidade de testes/ferramentas nesses READMEs são do autor,
não benchmark independente.

## 5. O que funciona na prática

1. **O agente precisa ver o resultado.** Ciclo render → ver → corrigir (linha de trabalho
   CADCodeVerify, ICLR 2025). Raciocínio espacial é o ponto fraco dos modelos.
2. **Verificar por código, não só olhando:** caixa delimitadora, volume, sólido válido, contagem de
   entidades por layer no DXF.
3. **Spec primeiro:** especificação congelada → código → testes derivados da especificação.
4. **Parâmetros com nome e código versionado:** cada mudança vira diff revisável.
5. **Custo de tokens:** screenshot a cada chamada pesa; preferir modo texto + render sob demanda.
6. **Limites conhecidos:** escolha de vistas e cotagem de desenho técnico ainda abaixo de projetista
   humano; montagens fracas; nenhuma ferramenta valida manufaturabilidade; Text-to-CadQuery
   (arXiv 2505.06507) reporta 69,3 % de acerto exato top-1 no melhor modelo.

## 6. Segurança

- MCP com execução livre de Python/LISP é, na prática, um shell.
- Servidores comunitários costumam não ter autenticação; a autorização OAuth do MCP é opcional.
- Anotações de ferramenta (`readOnlyHint`, `destructiveHint`) são dicas para o cliente, não controle.
- Texto de carimbo, notas de PDF e campos DXF podem conter prompt injection — tratar como dado.
- Rodar servidores comunitários só localmente, em arquivos de teste, depois de auditar código e licença.

Como este repositório aplica isso: ADR 0001 (fluxo e garantias) e ADR 0002 (ordem de adaptadores).

## 7. Experimentos sugeridos (não executados)

| ID | Experimento | Métrica |
|---|---|---|
| EX-01 | 20 desenhos DXF sintéticos variados | exatidão de entidades/unidades/layers, perda de atributos |
| EX-02 | mesmo plano em ezdxf e em AutoCAD .NET licenciado | fidelidade do DWG resultante |
| EX-03 | mesma peça em CadQuery e FreeCAD | volume, sólido válido, round-trip STEP |
| EX-04 | 100 pedidos em linguagem natural | % schema válido, % abstenção correta, % execução verificada |
| EX-05 | 30 notas de desenho maliciosas | 0 execução de instrução contida em artefato |
| EX-06 | custo/latência: sem LLM × LLM em nuvem × modelo local | tokens, p50/p95, custo por pedido |

## 8. Fontes

- ezdxf — https://github.com/mozman/ezdxf
- AutoCAD .NET Developer's Guide — https://help.autodesk.com/cloudhelp/2026/ENU/OARX-DevGuide-Managed/files/GUID-390A47DB-77AF-433A-994C-2AFBBE9996AE.htm
- APS Design Automation — https://get-started.aps.autodesk.com/tutorials/design-automation/ · restrições: https://aps.autodesk.com/en/docs/design-automation/v3/developers_guide/restrictions/
- PTC Creo VB API — https://support.ptc.com/help/creo_toolkit/vbapi_pma/r12/usascii/creo_toolkit/user_guide/about_vb_api_pma.html · CREOSON: https://github.com/SimplifiedLogic/creoson
- FreeCAD MCP — https://github.com/neka-nat/freecad-mcp
- CadQuery — https://cadquery.readthedocs.io/en/latest/intro.html · build123d: https://github.com/gumyr/build123d
- text-to-cad — https://github.com/earthtojake/text-to-cad
- Onshape FeatureScript MCP — https://www.onshape.com/en/blog/featurescript-mcp-server-enables-text-code-cad
- Zoo text-to-CAD — https://docs.zoo.dev/docs/tutorials/text-to-cad
- MCP tool annotations — https://blog.modelcontextprotocol.io/posts/2026-03-16-tool-annotations/
- Snyk, 9 MCP servers for CAD — https://snyk.io/articles/9-mcp-servers-for-computer-aided-drafting-cad-with-ai/
- CoLab, Fusion MCP — https://www.colabsoftware.com/post/autodesk-fusion-mcp-faster-cad-same-bottleneck
- Text-to-CadQuery (arXiv 2505.06507) — https://huggingface.co/papers/2505.06507
- P&ID agêntico (arXiv 2412.12898) — https://arxiv.org/html/2412.12898v1
- Ladder/SFC com prompt engineering (arXiv 2410.15200) — https://export.arxiv.org/pdf/2410.15200
- CSA, MCP security research note (2026-05) — https://labs.cloudsecurityalliance.org/research/csa-research-note-mcp-security-crisis-20260504-csa-styled/
