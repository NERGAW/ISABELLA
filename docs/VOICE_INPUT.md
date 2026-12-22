# Voice Input

```text
Microfone → segmentação de fala → Faster Whisper → normalização → wake word
          → comando sem wake word → Brain → Registry/Planner
```

Este documento cobre a entrada de voz. A saída está em `docs/VOICE_OUTPUT.md`.

## Configuração

`config/voice.json` controla ativação, idioma, aliases, modelo, CPU/device, compute type, microfone, sample rate, VAD, timeout e logs de transcrição. O modelo escolhido é Faster Whisper `base`, CPU, `int8`, português e 16 kHz. O modelo é carregado de forma lazy uma única vez e reutilizado.

Na comparação real com a mesma frase, `small` reconheceu “Isabela, abra o Chrome” em 5.783 ms e `base` reconheceu “Isabela Abra o Chrome” em 1.641 ms. Como a precisão percebida foi equivalente e o `base` foi aproximadamente 3,5 vezes mais rápido, a configuração foi alterada explicitamente para `base`.

`input_device` pode ser `null` para o padrão, um ID ou parte do nome do microfone. Liste entradas válidas com:

```powershell
python -m Isabella.Voice.audio --list-devices
```

## Wake word

São aceitos os nomes de `wake_word_aliases` (`isabella`, `isabela`, `isabelle`, `isabele`, `izabella` e `izabela`), opcionalmente precedidos por `ei`, `oi`, `olá`, `hey` ou `ok`, no início da transcrição. Frases que apenas mencionam Isabella no meio não são encaminhadas ao Brain.

### Chamar só pelo nome

Dizer apenas "Isabella" abre uma janela de `command_window_seconds` (8 s). A ISABELLA responde com `wake_acknowledgement` e aceita a próxima fala como comando, sem repetir o nome. O tempo da própria resposta não consome a janela.

### Conversa contínua

Quando a resposta falada termina, a escuta fica aberta por `follow_up_seconds` (6 s), sem exigir o nome. Nesse período:

- falas com confiança abaixo de `follow_up_min_confidence` são ignoradas, para não atender à televisão;
- frases de `goodbye_phrases`, como "obrigado", encerram a conversa;
- lembretes e avisos falados não abrem a escuta.

Use `0` em `follow_up_seconds` para exigir o nome sempre.

### Ruído do ambiente

O limite de som sobe com o ruído médio da sala. Um som contínuo, como o de um ventilador, passa a ser tratado como fundo.

### Privacidade

Fala sem a palavra de ativação é descartada: não vai para o Event Bus nem para o log. `debug_transcription` começa desligado; quando ligado, grava no log tudo o que o microfone transcreve.

### Limite de duração

`command_timeout_seconds` conta a partir da primeira palavra. O silêncio antes da fala não é descontado.

## Teste isolado

Grave e transcreva uma frase sem executar Skills:

```powershell
python -m Isabella.Voice.stt
```

Inicie voz e texto simultaneamente:

```powershell
python main.py
```

## Diagnóstico

- Microfone ausente: execute a listagem e configure ID/nome válido.
- Silêncio não reconhecido: confira o microfone padrão e ajuste `speech_threshold` com cuidado.
- CPU lenta: repita `python -m Isabella.Voice.stt --compare-base`; não reduza o modelo sem medir precisão em pt-BR.
- Falha no modelo: confirme acesso para o primeiro download e espaço no cache local.
- A fila possui limite de duas utterances; excedentes são descartados para evitar atraso crescente.

Falhas de microfone ou STT colocam Voice em `ERROR`, mas mantêm Core e CLI disponíveis.

## Limitações observadas

No teste final com `base`, nove segmentos foram transcritos com média de 1.678 ms (mínimo 1.650 ms, máximo 1.790 ms). Cinco continham wake word reconhecida, dois comandos completos foram encaminhados e uma Skill foi concluída. Uma pausa entre “Isabela” e o restante da frase é tratada pela janela de comando.
