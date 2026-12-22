# Política de segurança

## Como avisar sobre uma falha

Não abra uma issue pública. Use [Report a vulnerability](https://github.com/NERGAW/ISABELLA/security/advisories/new), que envia o aviso em particular ao autor.

Inclua o que acontece, como reproduzir e a versão ou o commit usado. Não envie senhas, tokens nem dados pessoais.

## Versões atendidas

O projeto está em desenvolvimento. As correções entram apenas na branch `main`.

## Cuidados ao usar

- Não exponha as portas 8765 e 8766 à internet: a conexão ainda não usa TLS.
- Não compartilhe a pasta `data/`. Ela guarda o token local, as memórias e as credenciais dos dispositivos.

Os detalhes técnicos estão em [docs/SECURITY.md](docs/SECURITY.md) e [docs/DEVICE_SECURITY.md](docs/DEVICE_SECURITY.md).
