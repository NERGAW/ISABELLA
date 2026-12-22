"""Check the Claude connection: python -m Isabella.Intelligence.claude"""

import sys

from .assistant import build_assistant
from .base import ClaudeError, ErrorKind


HELP = {
    ErrorKind.NOT_INSTALLED: "Instale com: irm https://claude.ai/install.ps1 | iex  e abra um novo terminal.",
    ErrorKind.NOT_AUTHENTICATED: "No plano, execute: claude auth login. Na API, confira ANTHROPIC_API_KEY no arquivo .env.",
    ErrorKind.LIMIT_REACHED: "Aguarde a renovação do limite do plano ou confira os créditos da API.",
    ErrorKind.BUDGET_REACHED: "Aumente monthly_limit_usd em config/claude.json, se quiser.",
}


def main() -> int:
    assistant = build_assistant()
    if assistant is None:
        print("A ISABELLA está configurada para usar só o modelo local (ollama).")
        return 0
    print(f"Caminho: {assistant.provider.name}")
    try:
        reply = assistant.respond("Diga em uma frase que a conexão está funcionando.", skills=(), web_allowed=False)
    except ClaudeError as error:
        print(f"FALHOU: {error.explanation}.")
        if error.kind in HELP:
            print(HELP[error.kind])
        return 1
    finally:
        assistant.close()
    print(f"FUNCIONOU em {assistant.average_latency_ms / 1000:.1f} s: {reply.text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
