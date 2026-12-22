# Intelligence Core

```text
Mensagem
   ↓
 Router ── ordem direta ("volume 40") ─────────────→ Skill Registry → Security
   │
   └── conversa ou pesquisa → ClaudeAssistant
                                 ├── answer → resposta falada
                                 ├── ações  → Skill Registry → Security
                                 ├── web    → pesquisa com fontes
                                 ├── deep   → modelo mais forte
                                 └── falha  → Ollama local
```

Ordens inequívocas são resolvidas pelo Router, sem gastar o Claude e sem internet. O restante vai para o `ClaudeAssistant`.

## Dois caminhos para o Claude

| | `claude_plan` | `claude_api` |
| --- | --- | --- |
| Arquivo | `Isabella/Intelligence/claude/plan.py` | `Isabella/Intelligence/claude/api.py` |
| Como fala | Inicia o Claude Code instalado, com o login do usuário | SDK oficial `anthropic` |
| Pesquisa | Ferramenta `WebSearch` | Ferramenta `web_search` |
| Limite | O da assinatura | `monthly_limit_usd`, somado em `data/claude_usage.json` |

A escolha vem de `ISABELLA_PROVIDER` no `.env` ou de `provider` em `config/claude.json`. `ollama` desliga o Claude.

O caminho pelo plano é para uso pessoal, com a conta de quem usa o PC. A Anthropic [não permite](https://code.claude.com/docs/en/legal-and-compliance) que um aplicativo use o plano de alguém para atender outras pessoas; para distribuir a ISABELLA, use a API.

## Isolamento do Claude Code

O Claude Code consegue editar arquivos e rodar comandos. A ISABELLA o inicia sem nada disso:

- nenhuma ferramenta na decisão, e só `WebSearch` na pesquisa;
- sem servidores MCP, navegador, Skills ou configurações do usuário;
- em uma pasta vazia (`data/claude_workspace`) e sem gravar a sessão;
- a mensagem vai pela entrada padrão, nunca pela linha de comando;
- `ANTHROPIC_API_KEY` é retirada do ambiente, para não gerar cobrança por engano.

Se o programa abrir com qualquer outra ferramenta, a resposta é recusada.

## Ações pedidas pela IA

O Claude devolve JSON com ações escolhidas de uma lista fixa (`AI_SKILLS`). Pareamento, revogação e criação de tarefas ficam fora. Cada ação passa por validação de argumentos, política do modo e Security; as críticas continuam exigindo confirmação.

Decidir e pesquisar são chamadas separadas. A que pode pedir ações não lê a web, e a que lê a web não pode pedir ações.

## Fontes

No plano, o modelo indica as fontes, mas só valem endereços que a busca realmente retornou. Na API, valem as citações da resposta. Sem nenhuma fonte, a ISABELLA diz que não conseguiu confirmar.

## Quando o Claude falha

A ISABELLA explica o motivo uma vez e responde com o Ollama (`config/intelligence.json`). Depois de falhas como limite atingido, ela espera de 20 segundos a 5 minutos antes de tentar o Claude de novo.

## Conferir a conexão

```powershell
python -m Isabella.Intelligence.claude
```

O comando faz uma pergunta curta de verdade e consome um pouco do limite ou dos créditos.
