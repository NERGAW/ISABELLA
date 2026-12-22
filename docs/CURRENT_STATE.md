# Estado atual da I.S.A.B.E.L.L.A.

Atualizado em 22/12/2026, na fase 10 da reconstrução (validação).

## Mudanças da fase 10

- `python -m Isabella.Check` verifica o computador inteiro sem mudar nada.
- Testes com mensagens danificadas, confirmações forjadas e credenciais copiadas contra o servidor real, e do programa completo ligando e desligando.
- Corrigido: a webcam acendia por alguns segundos sempre que a ISABELLA abria.
- Corrigido: com o Ollama fechado, o início demorava mais de 10 segundos.
- Quando uma parte do programa não inicia, o motivo aparece na tela inicial do terminal e no log.
- `docs/HOME_TESTS.md` lista o que só pode ser conferido no PC de casa.
- Aviso aberto no GitHub: o Pillow 13.0.0 tem uma falha em `ImageMath`, ainda sem correção publicada. A ISABELLA não usa essa função.

## Mudanças da fase 8

- Janela para parear, dar permissões e remover celulares. Antes, o pareamento só existia por dentro do código.
- Acesso fora de casa pelo Tailscale, desligado por padrão.
- Câmera ao vivo, bloqueio, desligamento e alarme para o app, com permissões separadas e registro local.
- Corrigido: um celular pareado conseguia abrir o pareamento de outros aparelhos.
- Corrigido: ao trocar de rede, o celular ficava recusado até a conexão antiga expirar.
- Detalhes e o que falta testar em `docs/REMOTE.md`.

## Mudanças da fase 7

- Janela nova com estado, volume, brilho, monitores, câmera, mãos, últimas ações e conexão com o Claude. Detalhes em `docs/INTERFACE.md`.
- Volume, brilho e monitor também podem ser controlados pela janela.
- O consumo de processador no PC de casa ainda não foi medido.

## Mudanças da fase 6

- Volume, brilho e escolha de monitor com as mãos. Detalhes em `docs/GESTURES.md`.
- A webcam tem um único dono, compartilhado por gestos e fotos, e o ícone mostra quando está em uso.
- `opencv-python` virou `opencv-contrib-python`, exigido pelo MediaPipe. Os dois não convivem: recrie o `.venv`.
- A mão aberta apontada para a câmera ainda não foi validada em uma webcam real.

## Mudanças da fase 5

- Conversa contínua, despedidas e adaptação ao ruído da sala.
- Ícone perto do relógio, início com o Windows e instância única.
- Ações críticas pedem confirmação em voz alta e aceitam "sim" ou "não" falados.
- `python -m Isabella.Voice` mede a palavra de ativação no ambiente real.

## Mudanças da fase 4

- Volume relativo, mudo e consulta da saída em uso.
- Brilho por monitor ou sincronizado, com escolha de monitor persistente.
- Bloqueio imediato do Windows.
- Data, hora e dados do PC sem internet.
- O brilho ainda não foi validado em monitores reais: depende de cada um aceitar DDC/CI.

## Mudanças da fase 3

- Conversa, escolha de ações e pesquisa passam pelo Claude, com o Ollama de reserva. Detalhes em `docs/INTELLIGENCE.md`.
- Dois caminhos: a assinatura do usuário, pelo Claude Code, ou a API oficial, com teto de gasto mensal.
- A conversa tem histórico, e a ISABELLA sabe a data e a hora.
- Modos Privacidade e Offline não enviam nada ao Claude.
- Fontes, links e marcações de texto não são mais lidos em voz alta.
- O caminho pelo plano foi testado com o Claude real. O da API foi testado com um servidor simulado, sem chave real.

## Mudanças da fase 2

- Removidos: Agents, Digital Twin, Knowledge Graph, Skill Forge, Automations, Home e MCP. O código continua no histórico do Git, no commit `9abcb39`. A pesquisa sobre algo visível na tela, que dependia de Agents, foi mantida no Brain.
- Perguntas que apenas citam "volume", "desligar" ou "GitHub" não disparam mais ações.
- "Isabella" sozinha abre uma janela de comando; variações do nome são aceitas.
- A fala não é mais cortada pelo silêncio anterior a ela.
- Fala sem a palavra de ativação não é publicada nem gravada em log.
- O servidor atende comandos durante um chat e entrega a confirmação uma única vez.
- Confirmar ações críticas pelo celular exige liberação explícita no PC.
- O Control Center volta a exibir dados reais.
- Mensagens longas não aparecem mais cortadas na HUD.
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
- Faster Whisper `base`, CPU/int8 e wake word Isabella e variações.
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

- Sem Claude nem Ollama, só as ordens diretas funcionam.
- A primeira transcrição inclui carga do Whisper e eleva RAM temporariamente.
- Edge TTS depende de rede; SAPI permanece como fallback local.
- Reconhecimento de voz pode perder precisão em ambiente ruidoso.
- A aplicação é voltada ao Windows.

## Fora do escopo

- Não há gestos, webcam ao vivo, botão de bloqueio no app ou alarme.
- O pareamento do celular funciona no servidor, mas o PC ainda não tem tela nem comando para abri-lo e aprová-lo.
- Não há acesso pela internet: API e WebSocket escutam só em `127.0.0.1`, sem TLS.
- Não há reconhecimento facial nem biometria.
- A pesquisa não faz login nem navegação complexa.
- O Scheduler aceita só as formas de tempo documentadas e pede esclarecimento quando há ambiguidade.
