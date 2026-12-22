# I.S.A.B.E.L.L.A.

**Intelligent System for Adaptive Behavior, Environment, Learning, Logic and Assistance**

Assistente pessoal de IA para Windows, local-first, com voz, automação do PC, memória e app Android ([ISABELLA_MOBILE](https://github.com/NERGAW/ISABELLA_MOBILE)).

## Instalação

Requer Windows 11, Python 3.13 e [Ollama](https://ollama.com) com o modelo `qwen3:1.7b`.

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
ollama pull qwen3:1.7b
python main.py
```

`python main.py --cli` usa o terminal; `python main.py --control-center` abre o painel técnico.

## O que funciona hoje

- Conversa por texto e voz, com a palavra de ativação "Isabella".
- Abrir e fechar os aplicativos de `config/applications.json`.
- Volume por valor ("volume 40"), captura de tela, suspender, reiniciar e desligar, com confirmação.
- Lembretes e tarefas agendadas, memória em SQLite, pesquisa web com fontes e leitura da tela.
- Pareamento e chat com o app Android na rede local.

## O que ainda não existe

Claude, gestos, brilho, seleção de monitores, bloqueio remoto, webcam ao vivo, alarme e acesso fora de casa.

## Testes

```powershell
pip install -r requirements-dev.txt
python -m pytest -q tests
```

A documentação de cada módulo está em `docs/`. O estado atual está em `docs/CURRENT_STATE.md`.
