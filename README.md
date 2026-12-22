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

Ela usa o **Claude** para conversar, raciocinar e pesquisar, e continua funcionando sem internet com um modelo local. O reconhecimento de fala, a leitura da tela e a memória ficam no seu computador.

<p align="center">
  <img src="docs/assets/hud.png" alt="Janela da ISABELLA: estado, volume e brilho à esquerda, conversa no centro, câmera com as mãos reconhecidas e últimas ações à direita" width="860">
  <br>
  <sub>Captura feita em um ambiente de testes, com câmera, monitores e saída de som simulados. O modelo local e a voz aparecem desligados porque não existem ali.</sub>
</p>

## O que já funciona

| Área | O que faz |
| --- | --- |
| **Voz** | Atende por "Isabella", continua a conversa sem repetir o nome e responde com voz feminina |
| **Janela** | Mostra o que ela está fazendo, volume, brilho, monitores, câmera, mãos e últimas ações |
| **Segundo plano** | Fica no ícone perto do relógio, mesmo com a janela fechada, e pode iniciar com o Windows |
| **Conversa** | Conversa com o Claude, lembrando o que foi dito, com um modelo local de reserva |
| **Programas** | Abre e fecha os aplicativos cadastrados em `config/applications.json` |
| **Som** | Aumenta, diminui ou silencia a saída em uso, seja soundbar ou headset |
| **Monitores** | Ajusta o brilho de um monitor ou dos dois juntos |
| **Gestos** | Ajusta volume e brilho com a altura da mão e escolhe o monitor com os dedos |
| **Celular** | Pareia o app Android e aceita câmera ao vivo, bloqueio e desligamento, dentro ou fora de casa |
| **Alarme** | Sirene e mensagem falada, que só param com PIN ou pelo celular |
| **Sistema** | Bloqueia, suspende, reinicia e desliga o PC, captura a tela e informa hora e desempenho |
| **Pesquisa** | Busca na web quando precisa e mostra as fontes usadas |
| **Tela** | Descreve o que está aberto e ajuda com mensagens de erro |
| **Memória** | Guarda preferências e informações quando você pede |
| **Agenda** | Cria lembretes e tarefas únicas ou recorrentes |
| **Privacidade** | Modos Privacidade e Offline, que não enviam nada ao Claude nem à web |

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

## Conectar ao Claude

Há dois caminhos. Você escolhe um e pode trocar quando quiser.

| | Seu plano (padrão) | API |
| --- | --- | --- |
| **Precisa de** | Assinatura Pro ou superior e o Claude Code no PC | Chave e créditos no [Claude Console](https://platform.claude.com/) |
| **Custo** | Usa o limite da sua assinatura | Pago por uso, com teto mensal de US$ 5 configurável |
| **Uso** | Só você, com o seu login | Necessário para distribuir o projeto a outras pessoas |

**Pelo plano:** instale o Claude Code, abra um novo terminal e entre com a sua conta.

```powershell
irm https://claude.ai/install.ps1 | iex
claude auth login
```

**Pela API:** copie `.env.example` para `.env` e preencha as duas linhas.

```ini
ISABELLA_PROVIDER=claude_api
ANTHROPIC_API_KEY=sua-chave
```

Para conferir a conexão:

```powershell
python -m Isabella.Intelligence.claude
```

Sem conexão ou sem limite, a ISABELLA avisa e passa a usar o modelo local.

## Como usar

Diga o comando inteiro, ou diga só "Isabella", espere a resposta e fale em até 8 segundos. Depois que ela responde, você tem 6 segundos para continuar sem repetir o nome. Para encerrar, diga "obrigado" ou fique em silêncio.

Fechar a janela não encerra a ISABELLA. Para sair, clique com o botão direito no ícone perto do relógio e escolha **Encerrar**.

| Diga ou digite | Resultado |
| --- | --- |
| "Isabella, abra o Chrome" | Abre o navegador |
| "Isabella, volume 40" ou "aumente o volume" | Ajusta o som |
| "Isabella, brilho 50 no monitor 2" | Ajusta só esse monitor |
| "Isabella, controle os dois monitores" | O brilho passa a valer para ambos |
| "Isabella, ligue os gestos" | Liga a webcam e o controle com as mãos |
| "Isabella, bloqueie o computador" | Bloqueia o Windows na hora |
| "Isabella, pesquise notícias sobre inteligência artificial" | Pesquisa e cita as fontes |
| "Isabella, abre aquele app de conversa dos gamers" | Entende o pedido e abre o Discord |
| "Isabella, que erro é esse?" | Analisa a janela aberta |
| "Isabella, me lembre de beber água daqui a 30 minutos" | Cria um lembrete, após confirmação |
| "Isabella, modo privacidade" | Deixa de usar o Claude e a web, e usa a voz local |

Outras formas de abrir:

```powershell
python main.py --cli              # no terminal
python main.py --control-center   # com o painel técnico
python main.py --minimized        # direto no ícone perto do relógio
```

### Configuração

Os ajustes ficam em `config/`. Os mais usados:

| Arquivo | O que muda |
| --- | --- |
| `voice.json` | Microfone, nomes de ativação, voz e resposta ao ser chamada |
| `claude.json` | Modelos, histórico enviado e limite de gasto |
| `intelligence.json` | Modelo local de reserva |
| `applications.json` | Programas que ela pode abrir e fechar |
| `display.json` | Brilho mínimo e numeração dos monitores |
| `gestures.json` | Sensibilidade dos gestos e uso da webcam |
| `modes.json` | Regras de cada modo |

Para ver os microfones disponíveis, use `python -m Isabella.Voice.audio --list-devices`.

### Testar a voz

```powershell
python -m Isabella.Voice
```

Ela pede que você diga o nome 20 vezes e mostra quantas reconheceu e o que ouviu nas falhas.

### Testar os monitores

O brilho é controlado por DDC/CI, um recurso do próprio monitor. Para testar os seus:

```powershell
python -m Isabella.Display
```

Cada monitor muda de brilho por 2 segundos e volta ao normal. Se algum falhar, ligue a opção **DDC/CI** no menu dele.

### Gestos

| Gesto | Resultado |
| --- | --- |
| Mão direita aberta, dedos juntos, subindo ou descendo | Volume |
| Mão esquerda aberta, dedos juntos, subindo ou descendo | Brilho |
| 1, 2 ou 3 dedos | Brilho só no monitor 1, só no 2 ou nos dois |

Segure o gesto por um instante até ela reconhecer. Para testar sem mudar nada no PC:

```powershell
python -m Isabella.Gestures
```

O teste e os ajustes estão explicados em [docs/GESTURES.md](docs/GESTURES.md).

### Celular e alarme

Abra **Ferramentas › Acesso pelo celular e alarme** para parear o celular, escolher o que ele pode fazer e cadastrar o PIN do alarme. O passo a passo está em [docs/REMOTE.md](docs/REMOTE.md).

## Arquitetura

Todo pedido segue o mesmo caminho. A IA nunca executa nada diretamente: ela escolhe entre as ações cadastradas (*Skills*), e a segurança decide se elas podem rodar.

```mermaid
flowchart LR
    V[Voz] --> R
    H[Janela ou terminal] --> R
    G[Gestos] --> S
    M[App Android] --> P[Autenticação] --> R
    R{Router} -->|conversa| L[Claude]
    L -->|precisa confirmar| W[Web com fontes]
    L -->|pede uma ação| S
    L -.->|sem conexão| Q[Modelo local] --> O
    R -->|tela| T[Visão local]
    R -->|ordem direta| S[Segurança]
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
├── Gestures/        leitura das mãos e gestos
├── Display/         monitores e brilho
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
├── Transport/       conexão com o celular e vídeo
├── Alarm/           sirene, mensagem e PIN
├── Nodes/           dispositivos conhecidos
├── Sessions/        continuidade da conversa
├── Notifications/   avisos para o celular
├── Events/          comunicação interna
├── Diagnostics/     saúde dos sistemas
└── Check/           verificação do computador
config/              ajustes em JSON
docs/                documentação
tests/               testes automatizados
tools/               utilitários de desenvolvimento
```

</details>

## Segurança e privacidade

- **O que vai para a Anthropic:** a sua mensagem, as últimas 12 da conversa e as lembranças ligadas ao assunto. Mensagens com senhas ou tokens ficam de fora do histórico.
- **O que não vai:** áudio, imagens da tela e da câmera. Nos modos Privacidade e Offline, nada é enviado.
- A consulta que lê a web não pode pedir ações, então uma página não consegue comandar o seu PC.
- Fala sem o nome dela é descartada, sem ir para o log.
- A API e a conexão com o celular só escutam no próprio PC por padrão. O acesso externo é ligado por você e só funciona dentro da sua rede Tailscale.
- Cada celular tem permissões separadas, e tudo o que ele faz fica em um registro no PC.
- Dispositivos usam chave criptográfica própria e podem ser revogados.
- Senhas e tokens são recusados pela memória.
- Tokens, bancos de dados e logs ficam em pastas ignoradas pelo Git.

Encontrou uma falha? Veja como avisar em [SECURITY.md](SECURITY.md).

## Roteiro

- [x] **Fase 1:** auditoria e planejamento
- [x] **Fase 2:** estabilização, correções e testes automáticos
- [x] **Fase 3:** integração com o Claude e pesquisa com fontes
- [x] **Fase 4:** volume relativo, brilho, dois monitores e bloqueio
- [x] **Fase 5:** conversa contínua e ícone na bandeja
- [x] **Fase 6:** controle por gestos com a webcam
- [x] **Fase 7:** nova interface
- [x] **Fase 8:** acesso remoto seguro e pareamento pela tela
- [x] **Fase 9:** webcam ao vivo, bloqueio, desligamento e alarme no app
- [ ] **Fase 10:** validação final. Os testes automáticos estão prontos; falta o [roteiro no PC de casa](docs/HOME_TESTS.md)

## App Android

O aplicativo fica em um repositório separado, ainda privado. Ele tem chat, voz e notificações. Também mostra a webcam ao vivo, bloqueia e desliga o PC, e controla o alarme.

## Verificar o computador

```powershell
python -m Isabella.Check
```

Mostra se o Claude, o som, os monitores, a câmera, os gestos e o Tailscale estão prontos, sem mudar nada.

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
