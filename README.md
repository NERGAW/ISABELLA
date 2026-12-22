<p align="center">
  <img src="docs/assets/banner.svg" alt="I.S.A.B.E.L.L.A., assistente pessoal de IA para Windows" width="100%">
</p>

<p align="center">
  <a href="https://github.com/NERGAW/ISABELLA/actions/workflows/testes.yml"><img src="https://github.com/NERGAW/ISABELLA/actions/workflows/testes.yml/badge.svg" alt="Resultado dos testes"></a>
  <img src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white" alt="Python 3.13">
  <img src="https://img.shields.io/badge/Windows-11-0078D4" alt="Windows 11">
  <img src="https://img.shields.io/badge/status-em%20desenvolvimento-8F7CFF" alt="Em desenvolvimento">
</p>

<p align="center">
  <a href="#o-que-já-funciona">Funções</a> ·
  <a href="#instalação">Instalação</a> ·
  <a href="#como-usar">Como usar</a> ·
  <a href="#arquitetura">Arquitetura</a> ·
  <a href="#roteiro">Roteiro</a> ·
  <a href="docs/README.md">Documentação</a>
</p>

A **ISABELLA** é uma assistente pessoal que conversa por voz ou texto, controla o PC e guarda o que você pede para lembrar. O nome vem de *Intelligent System for Adaptive Behavior, Environment, Learning, Logic and Assistance*.

Ela é **local-first**: a IA, o reconhecimento de fala e a memória rodam no seu computador. Só a voz neural e a pesquisa na web usam a internet.

<p align="center">
  <img src="docs/assets/hud.png" alt="Janela da ISABELLA com a conversa à esquerda e o estado de cada sistema à direita" width="820">
  <br>
  <sub>Captura feita em um ambiente de testes sem Ollama e sem placa de som, por isso dois sistemas aparecem em vermelho.</sub>
</p>

## O que já funciona

| Área | O que faz |
| --- | --- |
| **Voz** | Atende por "Isabella", entende português e responde com voz feminina |
| **Conversa** | Responde com um modelo local pelo Ollama |
| **Programas** | Abre e fecha os aplicativos cadastrados em `config/applications.json` |
| **Sistema** | Ajusta o volume, captura a tela, suspende, reinicia e desliga |
| **Pesquisa** | Busca na web e mostra as fontes |
| **Tela** | Descreve o que está aberto e ajuda com mensagens de erro |
| **Memória** | Guarda preferências e informações quando você pede |
| **Agenda** | Cria lembretes e tarefas únicas ou recorrentes |
| **Privacidade** | Modos Privacidade e Offline, que bloqueiam a pesquisa externa |

Ações críticas, como desligar o PC, só acontecem depois da sua confirmação.

## Instalação

Você precisa de Windows 11, [Python 3.13](https://www.python.org/downloads/), [Git](https://git-scm.com/downloads) e [Ollama](https://ollama.com/download).

```powershell
git clone https://github.com/NERGAW/ISABELLA.git
cd ISABELLA
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
ollama pull qwen3:1.7b
python main.py
```

Para ela também entender a tela, instale o modelo de visão:

```powershell
ollama pull qwen3-vl:2b
```

> [!NOTE]
> O modelo de reconhecimento de fala é baixado no primeiro comando de voz, que por isso demora mais.

## Como usar

Diga o comando inteiro, ou diga só "Isabella", espere a resposta e fale em até 8 segundos.

| Diga ou digite | Resultado |
| --- | --- |
| "Isabella, abra o Chrome" | Abre o navegador |
| "Isabella, volume 40" | Ajusta o volume para 40% |
| "Isabella, pesquise notícias sobre inteligência artificial" | Pesquisa e cita as fontes |
| "Isabella, que erro é esse?" | Analisa a janela aberta |
| "Isabella, me lembre de beber água daqui a 30 minutos" | Cria um lembrete, após confirmação |
| "Isabella, modo privacidade" | Bloqueia a pesquisa externa e usa a voz local |

Outras formas de abrir:

```powershell
python main.py --cli              # no terminal
python main.py --control-center   # com o painel técnico
```

### Configuração

Os ajustes ficam em `config/`. Os mais usados:

| Arquivo | O que muda |
| --- | --- |
| `voice.json` | Microfone, nomes de ativação, voz e resposta ao ser chamada |
| `intelligence.json` | Modelo de IA e tempo de espera |
| `applications.json` | Programas que ela pode abrir e fechar |
| `modes.json` | Regras de cada modo |

Para ver os microfones disponíveis, use `python -m Isabella.Voice.audio --list-devices`.

## Arquitetura

Todo pedido segue o mesmo caminho. A IA nunca executa nada diretamente: ela responde, e só as ações cadastradas (*Skills*) mexem no Windows, depois de passar pela segurança.

```mermaid
flowchart LR
    V[Voz] --> R
    H[Janela ou terminal] --> R
    M[App Android] --> P[Autenticação] --> R
    R{Router} -->|conversa| L[Ollama]
    R -->|pesquisa| W[Web com fontes]
    R -->|tela| T[Visão local]
    R -->|ação| S[Segurança]
    S -->|permitida| K[Skills do Windows]
    S -->|crítica| C[Confirmação] --> K
    L --> O[Texto e voz]
    W --> O
    T --> O
    K --> O
```

<details>
<summary><b>Estrutura de pastas</b></summary>

```text
Isabella/
├── Core/            inicialização, configuração e logs
├── Runtime/         liga e desliga os serviços na ordem certa
├── Intelligence/    Router, Brain, Planner e modelo de IA
├── Voice/           microfone, ativação, transcrição e fala
├── Vision/          captura e leitura da tela e da câmera
├── Skills/          ações permitidas no Windows
├── Security/        regras de risco, confirmação e dispositivos
├── Memory/          memória em SQLite
├── Context/         o que está acontecendo agora
├── Research/        pesquisa na web
├── Scheduler/       lembretes e tarefas
├── Modes/           Normal, Engenharia, Privacidade, Offline e Móvel
├── Interface/       janela principal
├── ControlCenter/   painel técnico
├── API/             API local
├── Protocol/        formato das mensagens entre dispositivos
├── Transport/       conexão WebSocket
├── Nodes/           dispositivos conhecidos
├── Sessions/        continuidade da conversa
├── Notifications/   avisos para o celular
├── Events/          comunicação interna
└── Diagnostics/     saúde dos sistemas
config/              ajustes em JSON
docs/                documentação
tests/               testes automatizados
tools/               utilitários de desenvolvimento
```

</details>

## Segurança e privacidade

- Fala sem o nome dela é descartada, sem ir para o log.
- A API e a conexão com o celular só escutam no próprio PC por padrão.
- Dispositivos usam chave criptográfica própria e podem ser revogados.
- Senhas e tokens são recusados pela memória.
- Tokens, bancos de dados e logs ficam em pastas ignoradas pelo Git.

Encontrou uma falha? Veja como avisar em [SECURITY.md](SECURITY.md).

## Roteiro

- [x] **Fase 1:** auditoria e planejamento
- [x] **Fase 2:** estabilização, correções e testes automáticos
- [ ] **Fase 3:** integração com o Claude e pesquisa com fontes
- [ ] **Fase 4:** volume relativo, brilho, dois monitores e bloqueio
- [ ] **Fase 5:** conversa contínua e ícone na bandeja
- [ ] **Fase 6:** controle por gestos com a webcam
- [ ] **Fase 7:** nova interface
- [ ] **Fase 8:** acesso remoto seguro e pareamento pela tela
- [ ] **Fase 9:** webcam ao vivo, bloqueio, desligamento e alarme no app
- [ ] **Fase 10:** validação final

## App Android

O aplicativo fica em um repositório separado, ainda privado. Ele já tem chat, voz e notificações, mas o PC ainda não tem uma tela para aprovar o pareamento. Isso faz parte da fase 8.

## Desenvolvimento

```powershell
pip install -r requirements-dev.txt
python -m pytest -q tests
```

Os testes rodam em Windows a cada envio ao GitHub. O índice completo está em [docs/README.md](docs/README.md).

## Licença

Nenhuma licença foi definida, então todos os direitos são reservados ao autor.

---

<p align="center">Criado por <a href="https://github.com/NERGAW">Nicolas Wagner</a></p>
