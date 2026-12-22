# Acesso pelo celular e alarme

O celular fala com o PC por uma rede privada e criptografada do [Tailscale](https://tailscale.com/), gratuita para uso pessoal. Nenhuma porta é aberta na internet nem no roteador.

## Preparar o PC (uma vez)

1. Instale o Tailscale no Windows e entre na sua conta.
2. Na ISABELLA, abra **Ferramentas › Acesso pelo celular e alarme** e marque **Permitir acesso fora de casa**. O endereço para o app aparece ali, por exemplo `ws://100.101.22.7:8766`.
3. Clique em **Copiar comando do firewall** e cole no PowerShell aberto como administrador. Ele libera só a porta da ISABELLA e só no adaptador do Tailscale.

No celular, instale o Tailscale e entre na mesma conta.

## Parear

1. Na mesma janela, clique em **Parear celular**. Ela aceita pedidos por 2 minutos.
2. No app, digite o endereço e toque em **Parear**. Um código aparece no celular.
3. No PC, digite o código, escolha o que o celular pode fazer e aprove.

| Permissão | Libera |
| --- | --- |
| Conversar e pedir ações | Chat e ações comuns |
| Receber avisos | Notificações |
| Ver a câmera ao vivo | Vídeo da webcam |
| Bloquear o Windows | Bloqueio imediato |
| Desligar, reiniciar e suspender | Com confirmação no app |
| Ligar e desligar o alarme | Com confirmação no app |
| Confirmar outras ações críticas | O restante das ações críticas |

As permissões podem mudar depois. **Remover acesso** corta o celular na hora.

## Câmera ao vivo

O vídeo sai a até 10 imagens por segundo, em 640 px. Cada imagem só é enviada depois que o celular confirma as anteriores, então uma rede lenta reduz as imagens em vez de criar atraso. O vídeo termina ao sair da tela, ao cair a conexão ou depois de 15 minutos. Enquanto isso, o PC mostra o aviso de câmera em uso e uma notificação. O modo Privacidade bloqueia o vídeo.

O plano original previa WebRTC. JPEG pela conexão já autenticada faz o mesmo aqui com muito menos peças. O custo é usar mais dados: cerca de 1 a 3 Mbps.

## Alarme

- Liga pelo app ou por voz ("Isabella, ligue o alarme"), sempre com confirmação.
- Toca sirene e a mensagem falada, e mantém o volume mesmo que alguém o abaixe.
- Desliga só pelo celular pareado ou com o PIN no PC. Sem PIN cadastrado, ele não liga.
- Registra a hora e avisa os celulares pareados.
- Ao terminar, devolve o volume anterior.

Mensagem, volume, duração e saída de som ficam na mesma janela.

> [!WARNING]
> A sirene toca na saída atual. Se for o headset, pode machucar seus ouvidos. Preencha **Saída de som** com o nome da soundbar.

O alarme **não chama a polícia** e não diz que chamou. Ele também não resiste a quem desligar o PC da tomada ou encerrar o programa pelo Gerenciador de Tarefas.

## Proteções

- Cada celular tem uma chave Ed25519 própria. O PC guarda só a parte pública.
- Conexões de fora do Tailscale são recusadas, mesmo que cheguem à porta.
- Cinco falhas de autenticação em 10 minutos bloqueiam o endereço por 15.
- Um celular não pareia nem gerencia outros, e só confirma o que ele mesmo pediu.
- O PIN fica guardado como hash com sal, e cinco erros fazem esperar 1 minuto.
- A aba **Registro** mostra conexões, comandos, câmera e alarme. O arquivo é `data/security_audit.jsonl`.

## Se não conectar

| Sintoma | Verifique |
| --- | --- |
| "Não encontrei o Tailscale" | O Tailscale está aberto e conectado no PC |
| O app não chega ao PC | Tailscale ligado no celular e comando do firewall executado |
| Tudo parou de repente | O PC suspendeu. Ajuste em Configurações › Sistema › Energia |
| "Temporariamente bloqueado" | Espere 15 minutos ou reinicie a ISABELLA |

## O que foi testado

Pareamento, permissões, comandos, vídeo, alarme e bloqueios foram testados com conexões reais entre programas, com câmera e som simulados. O Tailscale, a rede móvel, a sirene na soundbar e o firewall ainda precisam de teste no PC de casa.
