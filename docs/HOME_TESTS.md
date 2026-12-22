# Roteiro de testes no PC de casa

A branch `fase-10-validacao` contém todas as fases. Instale uma vez, teste na ordem e anote o que falhar pelo número do item. A `main` só muda depois dos seus testes.

Reserve cerca de 1 hora. Você precisa da webcam, dos dois monitores, do som e do celular.

## Preparação

- [ ] **P1.** Instale o Claude Code e entre na sua conta. Em um PowerShell novo:

  ```powershell
  irm https://claude.ai/install.ps1 | iex
  claude auth login
  ```

- [ ] **P2.** Baixe a branch e crie um ambiente novo. O antigo tem uma biblioteca que conflita:

  ```powershell
  cd ISABELLA
  git fetch
  git checkout fase-10-validacao
  Remove-Item -Recurse -Force .venv
  python -m venv .venv
  .\.venv\Scripts\activate
  pip install -r requirements.txt
  ```

- [ ] **P3.** Rode a verificação geral. Ela não muda nada no PC:

  ```powershell
  python -m Isabella.Check
  ```

Se algum item disser **FALHOU**, copie a lista inteira para mim antes de continuar.

## Fase 3: Claude

- [ ] **3.1** Abra com `python main.py`. Em alguns segundos aparece **Claude conectado**.
- [ ] **3.2** Pergunte "qual a diferença entre RAM e SSD?" e depois "e qual dos dois é mais rápido?". A segunda resposta entende a primeira.
- [ ] **3.3** Peça "pesquise as notícias de hoje sobre inteligência artificial". A resposta traz fontes.
- [ ] **3.4** Diga "modo privacidade" e pergunte algo. Ela não usa o Claude. Volte com "modo normal".

## Fase 4: som, brilho e bloqueio

- [ ] **4.1** Rode `python -m Isabella.Display`. Cada monitor muda de brilho e volta. Se não mudar, ligue **DDC/CI** no menu do monitor.
- [ ] **4.2** "Volume 30", "aumente o volume", "silenciar". Troque da soundbar para o headset e repita.
- [ ] **4.3** "Brilho 40 no monitor 1", "brilho 80 no monitor 2", "controle os dois monitores", "brilho 60".
- [ ] **4.4** "Bloqueie o computador".

## Fase 5: voz

- [ ] **5.1** Rode `python -m Isabella.Voice` e diga o nome 20 vezes. Anote o resultado.
- [ ] **5.2** "Isabella, que horas são?" e, sem repetir o nome, "e que dia é hoje?".
- [ ] **5.3** Feche a janela. Ela continua no ícone perto do relógio e atende por voz.
- [ ] **5.4** Marque **Iniciar com o Windows** no menu do ícone, reinicie o PC e confira.

## Fase 6: gestos

- [ ] **6.1** Rode `python -m Isabella.Gestures`. A mão direita deve aparecer como **direita**. Se estiver trocada, mude `swap_hands` para `true` em `config/gestures.json`.
- [ ] **6.2** Mostre 1, 2 e 3 dedos. Depois a mão aberta com os dedos juntos. Anote qual falha e os números de **dedos** e **espaço** que aparecem na tela.
- [ ] **6.3** Abra a ISABELLA e ligue os gestos. Mão direita sobe e desce: volume. Mão esquerda: brilho. As duas ao mesmo tempo.
- [ ] **6.4** Use o PC normalmente por 5 minutos com os gestos ligados. Anote qualquer comando que acontecer sem você querer.

## Fase 7: janela

- [ ] **7.1** Arraste o volume e o brilho, e clique nos botões dos monitores.
- [ ] **7.2** Clique em **Ver câmera**. O aviso vermelho aparece, também no ícone. Feche a janela: a câmera desliga.
- [ ] **7.3** No Gerenciador de Tarefas, anote o uso de CPU e memória do Python com a janela parada e com os gestos ligados.

## Fase 8: alarme e acesso remoto

> [!WARNING]
> A sirene é alta. Tire o headset e avise quem estiver em casa. Comece com o volume do alarme em 20%.

- [ ] **8.1** Em **Ferramentas › Acesso pelo celular e alarme › Alarme**, cadastre o PIN, ponha o volume em 20%, escreva o nome da soundbar em **Saída de som** e salve.
- [ ] **8.2** Diga "ligue o alarme" e confirme. Tente um PIN errado e depois o certo. O volume anterior volta.
- [ ] **8.3** Repita com o volume que você quer usar de verdade.
- [ ] **8.4** Instale o [Tailscale](https://tailscale.com/download) no PC e no celular, com a mesma conta. Marque **Permitir acesso fora de casa** e rode o comando do firewall.

## Fase 9: celular

- [ ] **9.1** Baixe o APK: no GitHub, abra `ISABELLA_MOBILE`, aba **Actions**, a execução mais recente de `fase-9-app`, e baixe `isabella-debug-apk`. Desinstale a versão antiga antes.
- [ ] **9.2** Pareie seguindo [REMOTE.md](REMOTE.md).
- [ ] **9.3** Teste bloquear, conversar, ver a câmera e tocar e desligar o alarme (volume baixo).
- [ ] **9.4** **Desligue o Wi-Fi do celular** e repita usando a rede móvel. Este é o teste de fora de casa.
- [ ] **9.5** Feche o app, espere 10 minutos e ligue o alarme pelo PC. O aviso deve chegar.
- [ ] **9.6** Salve tudo no PC e teste **Desligar** pelo celular.
- [ ] **9.7** Clique em **Remover acesso** no PC. O celular perde a conexão na hora.

## Depois dos testes

Me diga quais números falharam, com o texto ou uma foto da tela. Quando estiver tudo certo, eu junto as fases à `main`.

Para voltar à versão atual a qualquer momento: `git checkout main`.
