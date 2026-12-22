# Interface gráfica da I.S.A.B.E.L.L.A.

A HUD é a interface padrão do projeto. Execute na raiz:

```powershell
.\.venv\Scripts\python.exe main.py
```

Para manter a experiência anterior no terminal:

```powershell
.\.venv\Scripts\python.exe main.py --cli
```

## Uso

- **Enter** envia o texto; **Shift+Enter** cria uma nova linha.
- **Microfone** ativa ou pausa a captura de voz.
- **Parar voz** interrompe imediatamente a fala da Isabella.
- **Esfera:** mostra o que ela está fazendo (pronta, ouvindo, pensando, executando, falando) e se o Claude está conectado.
- **Som e brilho:** mostra os valores reais e aceita arrastar. Os botões escolhem o monitor controlado, junto com a voz e os gestos.
- **Câmera e gestos:** liga os gestos ou só a imagem. O aviso vermelho aparece sempre que a webcam está em uso. A imagem é espelhada, como um espelho.
- **Últimas ações:** o que foi executado, inclusive o que não deu certo. Um ajuste contínuo ocupa uma linha só.
- **Sistemas:** `limitado` significa que o serviço funciona em parte.

Em janelas estreitas, a coluna da direita passa para baixo da esquerda.

## Desempenho

Parada, a janela não anima nada. A esfera só se move enquanto ela ouve, trabalha ou fala. Com a janela escondida, param o vídeo, as leituras de volume e a animação, e a câmera só continua ligada se os gestos estiverem ligados.

Processamento do cérebro, verificações e ações rodam fora da thread da janela.
Os resultados retornam por sinais Qt, preservando a responsividade. A conversa
visível e o modelo em memória são limitados às 100 mensagens mais recentes.
Ações críticas continuam exigindo confirmação explícita em uma caixa de diálogo.

## Ícone perto do relógio

Fechar a janela a esconde, e a ISABELLA continua ouvindo. O menu do ícone abre a janela, liga e desliga o microfone, ativa **Iniciar com o Windows** e encerra o programa. Abrir uma segunda cópia apenas mostra a janela da primeira.

O início automático grava uma entrada em `HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run`, só para o seu usuário, e a remove quando desligado.

## Estrutura

- `hud.py`: janela e ligação entre as partes.
- `widgets.py`: esfera, controles, câmera e tabela de sistemas.
- `theme.py`: cores, nomes em português e estilo.
- `telemetry.py`: volume, brilho e monitores em tempo real.
- `controller.py`: ponte por sinais entre apresentação e serviços.
- `workers.py`: tarefas sequenciais no `QThreadPool`.
- `models.py`: estados e mensagens independentes dos widgets.

Para ambientes sem tela, use `QT_QPA_PLATFORM=offscreen` ao executar os testes.
