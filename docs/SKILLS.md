# Skill System

O Skill System é a única camada autorizada a transformar pedidos estruturados em ações reais. O fluxo é:

```text
User → Router → Brain → SkillRequest/Plan → Registry → Validation → Executor allowlisted
```

O modelo nunca fornece Python, PowerShell, shell ou executáveis para essa camada.

## Registry e validação

Cada `SkillDefinition` declara identificador, nome, descrição, categoria, parâmetros, nível de risco, executor e estado habilitado. O `SkillRegistry` rejeita Skills desconhecidas ou desabilitadas, argumentos ausentes ou extras e tipos incorretos. Todo executor retorna um `SkillResult` estruturado, enquanto detalhes técnicos ficam no log.

## Níveis de risco

- `SAFE`: abertura de aplicativos/URLs e screenshot.
- `CAUTION`: fechamento normal de aplicativos, volume, brilho e bloqueio do Windows.
- `CRITICAL`: suspensão, desligamento, reinício e timer de desligamento.

Uma ação `CRITICAL` retorna `confirmation_required` sem executar. A execução só ocorre após confirmação explícita: na janela da HUD, por voz, digitando `sim` na CLI ou em um celular com a permissão `confirm_critical`.

## Aplicativos

`applications.open` resolve aliases usando `config/applications.json`, caminho configurado, PATH, locais padrão, Menu Iniciar e App Paths do Windows. Não há varredura integral do disco. `applications.close` solicita encerramento normal e não usa encerramento forçado automaticamente.

## Browser

`browser.open_url` aceita YouTube, Google, GitHub e URLs completas. Somente os esquemas `http` e `https` são permitidos.

## Sistema

`system.screenshot` grava em `data/screenshots/`, que permanece ignorado pelo Git. `system.lock` age na hora, sem confirmação, porque demorar anularia a proteção. `system.datetime` e `system.info` respondem sem internet. As ações de energia usam comandos fixos internos e somente após confirmação explícita.

## Som

`system.set_volume`, `system.adjust_volume`, `system.mute` e `system.get_volume` atuam na saída de som padrão do Windows no momento. Trocar da soundbar para o headset no Windows já muda o alvo. A ISABELLA ainda não troca a saída.

## Monitores

`display.set_brightness`, `display.adjust_brightness`, `display.select_monitor` e `display.status` usam DDC/CI pelas bibliotecas do Windows (`dxva2`).

- O monitor escolhido vale para voz e texto, e fica salvo em `data/display.json`. O valor `0` significa todos.
- Controlando os dois juntos, um ajuste relativo parte da média e deixa ambos no mesmo nível.
- `minimum_brightness` (10%) impede que a tela fique preta.
- Se os números estiverem trocados, use `"monitor_order": [2, 1]` em `config/display.json`.
- A escolha de monitor vale só para o brilho, porque o volume do Windows não é por monitor.

## Adicionando uma Skill

1. Implemente um executor determinístico que receba argumentos validados e retorne `SkillResult`.
2. Declare uma `SkillDefinition` com schema mínimo e nível de risco correto.
3. Registre a definição em `build_default_registry()`.
4. Adicione testes de validação, sucesso, erro e segurança.
5. Nunca aceite código ou comandos executáveis provenientes do modelo.
