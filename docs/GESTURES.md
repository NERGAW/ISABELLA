# Gestos

A webcam lê as mãos com o MediaPipe, no próprio PC. Nenhuma imagem é gravada ou enviada.

## Gestos

| Mão | Gesto | Resultado |
| --- | --- | --- |
| Direita | Aberta, com os cinco dedos juntos, subindo ou descendo | Volume da saída em uso |
| Esquerda | Aberta, com os cinco dedos juntos, subindo ou descendo | Brilho |
| Qualquer uma | 1 dedo (indicador) por 0,8 s | O brilho passa a valer só para o monitor 1 |
| Qualquer uma | 2 dedos por 0,8 s | Só para o monitor 2 |
| Qualquer uma | 3 dedos por 0,8 s | Para os dois, juntos |

O polegar não entra na contagem. Espere meio segundo com a mão parada: o nível parte do valor atual, sem saltos, e segue a altura da mão. Para soltar, feche ou abaixe a mão.

## Como ela evita comandos acidentais

Cada mão passa por uma máquina de estados independente:

```text
Ocioso → Candidato → Ajuste (mão aberta)  → Pausa → Ocioso
                   → Seleção (1, 2 ou 3)  → Pausa → Ocioso
```

- O gesto precisa ficar estável até virar comando.
- Durante um ajuste, a mesma mão não escolhe monitor.
- Uma escolha vale uma vez, até a mão sair do gesto.
- Dedos meio dobrados ou separados não significam nada.
- Ao soltar, o último quarto de segundo é desfeito, para o movimento de saída não mudar o nível.
- O monitor recebe só o valor mais novo, porque cada comando demora cerca de 50 ms.

## Câmera

`Vision/stream.py` é o único dono da webcam. Ela abre com o primeiro uso, fecha com o último e o ícone perto do relógio mostra quando está ativa. Os gestos começam desligados.

## Modelo

O arquivo `hand_landmarker.task` (Google, Apache 2.0) é baixado uma vez para `data/models/`. O app só aceita o arquivo com o hash registrado em `config/gestures.json`.

## Ajustes em `config/gestures.json`

| Campo | Para que serve |
| --- | --- |
| `start_enabled` | Ligar os gestos junto com a ISABELLA |
| `swap_hands` | Trocar direita e esquerda, se a sua webcam entregar a imagem espelhada |
| `full_range_travel` | Parte da altura da imagem que corresponde a 0–100. Menor é mais sensível |
| `straight_degrees`, `folded_degrees` | Ângulos que definem dedo esticado e dobrado |
| `together_gap` | Espaço máximo entre as pontas dos dedos na mão aberta |
| `camera_fps` | Imagens por segundo. Reduza se o PC ficar pesado |

`python -m Isabella.Gestures` mostra o que foi entendido e os números medidos, sem mudar nada no PC.

## O que foi testado

- O modelo real, em fotos, no Windows do GitHub: um dedo, dois dedos, punho, polegar e lado da mão, com cerca de 20 ms por imagem.
- A máquina de estados, com mãos simuladas em vários ângulos.
- **Ainda não:** a mão aberta apontada para a câmera em uma webcam real. É a posição mais difícil para o modelo, porque os dedos escondem uns aos outros. Se falhar, incline a mão um pouco para cima.
