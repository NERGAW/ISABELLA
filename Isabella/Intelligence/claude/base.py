"""Contract shared by both ways of reaching Claude."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol


class ErrorKind(str, Enum):
    NOT_INSTALLED = "not_installed"
    NOT_AUTHENTICATED = "not_authenticated"
    LIMIT_REACHED = "limit_reached"
    BUDGET_REACHED = "budget_reached"
    OFFLINE = "offline"
    TIMEOUT = "timeout"
    INVALID_RESPONSE = "invalid_response"
    UNSAFE = "unsafe"


EXPLANATIONS = {
    ErrorKind.NOT_INSTALLED: "o Claude Code não está instalado neste computador",
    ErrorKind.NOT_AUTHENTICATED: "o login ou a chave do Claude não foi aceito",
    ErrorKind.LIMIT_REACHED: "o limite de uso do Claude foi atingido",
    ErrorKind.BUDGET_REACHED: "o limite de gasto mensal que você definiu foi atingido",
    ErrorKind.OFFLINE: "não consegui falar com o Claude",
    ErrorKind.TIMEOUT: "o Claude demorou demais para responder",
    ErrorKind.INVALID_RESPONSE: "o Claude devolveu uma resposta que não consegui usar",
    ErrorKind.UNSAFE: "o Claude Code abriu com ferramentas que não autorizei",
}


class ClaudeError(RuntimeError):
    def __init__(self, kind: ErrorKind, detail: str = "") -> None:
        super().__init__(detail or kind.value)
        self.kind = kind

    @property
    def explanation(self) -> str:
        return EXPLANATIONS[self.kind]


@dataclass(frozen=True)
class WebSource:
    title: str
    url: str


@dataclass(frozen=True)
class ProviderAnswer:
    text: str = ""
    data: dict[str, Any] | None = None
    sources: tuple[WebSource, ...] = ()


class ClaudeProvider(Protocol):
    name: str

    def structured(self, system: str, prompt: str, schema: dict[str, Any], model: str) -> ProviderAnswer:
        """Answer as JSON, with no tools available."""

    def research(self, system: str, prompt: str, model: str) -> ProviderAnswer:
        """Answer in text, with web search as the only tool."""

    def health_check(self) -> bool: ...

    def close(self) -> None: ...
