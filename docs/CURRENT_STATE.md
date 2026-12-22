# Estado atual da I.S.A.B.E.L.L.A.

Atualizado em 22/12/2026, na fase 2 da reconstrução (estabilização).

## Mudanças da fase 2

- Removidos: Agents, Digital Twin, Knowledge Graph, Skill Forge, Automations, Home e MCP. O código continua no histórico do Git, no commit `9abcb39`. A pesquisa sobre algo visível na tela, que dependia de Agents, foi mantida no Brain.
- Perguntas que apenas citam "volume", "desligar" ou "GitHub" não disparam mais ações.
- "Isabella" sozinha abre uma janela de comando; variações do nome são aceitas.
- A fala não é mais cortada pelo silêncio anterior a ela.
- Fala sem a palavra de ativação não é publicada nem gravada em log.
- O servidor atende comandos durante um chat e entrega a confirmação uma única vez.
- Confirmar ações críticas pelo celular exige liberação explícita no PC.
- O Control Center volta a exibir dados reais.
- Versões das dependências fixadas; testes automáticos em Windows.

Benchmarks e medições abaixo são de agosto de 2026 e não foram refeitos.

## Arquitetura operacional

O `ApplicationRuntime` é o único coordenador usado por `main.py`, tanto em GUI
quanto em CLI. Ele ordena dependências, permite modo degradado, limita restart e
encerra Event Bus por último. O antigo `Interface.hud.run_gui()` agora é apenas
um wrapper do mesmo Runtime e não cria mais um lifecycle paralelo.

Fluxo atual:

```text
User
  ↓
Voice Input / HUD / CLI
  ↓
Router → Brain → Planner (quando composto) / Skill Registry
  ↓
Security Policy Engine 
  ↓
Executor allowlisted local / Research Manager
  ↓
Context + Memory + Event Bus
  ↓
HUD + TTS
```

Diagnostics consulta os componentes e o estado do Runtime. Voice, TTS, Vision e
LLM podem falhar isoladamente; Core, Skills locais, HUD/CLI e shutdown continuam.

## Componentes validados

- Core, Runtime e Event Bus interno thread-safe.
- Ollama `qwen3:1.7b`, Router e Planner determinístico.
- Skills allowlisted e Security central com confirmação única/expirante.
- Memory SQLite seletiva e Context volátil conservador.
- Faster Whisper `base`, CPU/int8 e wake word Isabella/Isabela.
- TTS Francisca Neural com fallback SAPI, cache e fila limitada.
- HUD PySide6 e CLI compartilhando o mesmo Runtime.
- Vision sob demanda para tela, janela e câmera sem captura contínua.
- Compreensão multimodal local sob demanda com `qwen3-vl:2b`, imagem reduzida e
  contexto apenas textual/estruturado.
- Diagnostics para 18 subsistemas, métricas e histórico limitado.
- Research sob demanda com fontes consultadas, citações, fetch público protegido
  e cache curto limitado.
- Scheduler timezone-aware para tarefas únicas, intervalos, recorrência diária e
  semanal, com SQLite próprio, política de tarefas perdidas e worker eficiente.
- API REST local em `127.0.0.1`, autenticada por token fora do Git, com rotas
  allowlisted, rate limit, CORS restrito e comandos encaminhados ao Brain/Security.
- ISABELLA Protocol v1 (`1.0`) transport-agnostic, com envelopes JSON limitados,
  identidade/capabilities validadas, negociação e gateway seguro para o Registry.
- Node Architecture com `PRIMARY_PC` persistente, Registry de conhecidos, trust
  explícito, capabilities reais, Context e indicador HUD simples.
- Transporte WebSocket bidirecional somente em localhost, com Protocol v1,
  heartbeat, reconnect limitado, autenticação de commands e event allowlist.
- Logs com rotação de 5 MB e três backups.

## Auditoria da Fase 15

Itens removidos por evidência:

- imports não usados `re` em Context e `RiskLevel` no Registry;
- `config/personality.json`, sem consumidor em código, testes ou documentação;
- campos duplicados de idioma/wake word em `system.json`; `voice.json` é a fonte
  única do pipeline de voz;
- coordenação GUI duplicada em `hud.run_gui()`.

Itens deliberadamente mantidos:

- `Core.diagnostics.technical_snapshot`, ainda coberto como API de compatibilidade;
- screenshots e relatórios em `data/`, pois são artefatos explícitos do usuário,
  não temporários comprovadamente descartáveis;
- `pycaw`, usado por import lazy em `system.set_volume`.

Todas as filas possuem limite. Deques de métricas/histórico possuem `maxlen`.
Vision remove temporários no cleanup/shutdown, câmera fecha após health check,
TTS remove WAV temporário e SQLite/HTTP/Event Bus têm fechamento explícito.

## Limites conhecidos

- Conversa depende do Ollama local e continua sendo o maior custo de latência.
- A primeira transcrição inclui carga do Whisper e eleva RAM temporariamente.
- Edge TTS depende de rede; SAPI permanece como fallback local.
- Reconhecimento de voz pode perder precisão em ambiente ruidoso.
- A aplicação é voltada ao Windows.

## Fora do escopo

Não existem reconhecimento facial, biometria, Nodes
ou contas externas conectadas neste checkpoint. Research não realiza login nem
navegação autônoma complexa.
Não há Nodes, cron complexo nem APIs externas. A interpretação temporal aceita
somente formas determinísticas documentadas e pede clarificação em ambiguidades.
A API não abre firewall, não escuta na internet por padrão e não possui endpoint
de confirmação remota para ações críticas.
O Protocol ainda não possui transporte, Nodes reais, Android, MQTT ou hardware;
eventos internos só podem ser mapeados por allowlist explícita futura.
Somente o Primary PC é Node real; o simulador permanece local e `UNTRUSTED`, sem
Android, ESP32, capacete, descoberta de rede ou comunicação externa.
O WebSocket não faz pareamento e não confia em Node ID; nenhuma porta externa ou
regra de firewall é criada.
