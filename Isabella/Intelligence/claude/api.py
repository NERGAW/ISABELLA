"""Claude through the official API, paid per use with the user's own key."""

from __future__ import annotations

from collections import deque
import json
import logging
from time import perf_counter
from typing import Any, Callable

from .base import ClaudeError, ErrorKind, ProviderAnswer, WebSource
from .usage import UsageLedger


LOGGER = logging.getLogger("CLAUDE")
MAX_CONTINUATIONS = 3


class ClaudeAPIProvider:
    name = "claude_api"

    def __init__(self, config: dict[str, Any], ledger: UsageLedger, key_reader: Callable[[], str | None], *, client=None) -> None:
        self.config = config
        self.ledger = ledger
        self._key_reader = key_reader
        self._client = client
        self.latencies_ms: deque[float] = deque(maxlen=200)

    @property
    def client(self):
        if self._client is None:
            key = self._key_reader()
            if not key:
                raise ClaudeError(ErrorKind.NOT_AUTHENTICATED, "API key is missing")
            import anthropic

            self._client = anthropic.Anthropic(api_key=key, max_retries=1)
        return self._client

    def structured(self, system: str, prompt: str, schema: dict[str, Any], model: str) -> ProviderAnswer:
        response = self._create(
            model=model, system=system, messages=[{"role": "user", "content": prompt}],
            output_config={"format": {"type": "json_schema", "schema": schema}},
            timeout=float(self.config["timeout_seconds"]),
        )
        try:
            data = json.loads(_text(response))
        except json.JSONDecodeError as exc:
            raise ClaudeError(ErrorKind.INVALID_RESPONSE, f"stop_reason={response.stop_reason}") from exc
        if not isinstance(data, dict):
            raise ClaudeError(ErrorKind.INVALID_RESPONSE)
        return ProviderAnswer(data=data)

    def research(self, system: str, prompt: str, model: str) -> ProviderAnswer:
        tool = {
            "type": "web_search_20250305", "name": "web_search", "max_uses": int(self.config["max_searches"]),
            "user_location": {"type": "approximate", "country": "BR", "timezone": "America/Sao_Paulo"},
        }
        messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
        cited: dict[str, WebSource] = {}
        consulted: dict[str, WebSource] = {}
        parts: list[str] = []
        for _ in range(MAX_CONTINUATIONS):
            response = self._create(model=model, system=system, messages=messages, tools=[tool],
                                    timeout=float(self.config["research_timeout_seconds"]))
            parts.append(_text(response))
            for block in response.content:
                if block.type == "web_search_tool_result" and isinstance(block.content, list):
                    for item in block.content:
                        consulted.setdefault(item.url, WebSource(item.title or item.url, item.url))
                for citation in getattr(block, "citations", None) or ():
                    url = getattr(citation, "url", None)
                    if url:
                        cited.setdefault(url, WebSource(getattr(citation, "title", None) or url, url))
            if response.stop_reason != "pause_turn":
                break
            messages = [*messages, {"role": "assistant", "content": response.content}]
        text = "".join(parts).strip()
        if not text:
            raise ClaudeError(ErrorKind.INVALID_RESPONSE, "research answer is empty")
        return ProviderAnswer(text=text, sources=tuple((cited or consulted).values()))

    def _create(self, *, model: str, timeout: float, **request: Any):
        if self.ledger.exhausted():
            raise ClaudeError(ErrorKind.BUDGET_REACHED)
        client = self.client
        import anthropic

        started = perf_counter()
        try:
            response = client.messages.create(model=model, max_tokens=int(self.config["max_tokens"]), timeout=timeout, **request)
        except anthropic.APITimeoutError as exc:
            raise ClaudeError(ErrorKind.TIMEOUT) from exc
        except anthropic.APIConnectionError as exc:
            raise ClaudeError(ErrorKind.OFFLINE) from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code in {401, 403}:
                kind = ErrorKind.NOT_AUTHENTICATED
            elif exc.status_code in {402, 429} or "credit balance" in str(exc).casefold():
                kind = ErrorKind.LIMIT_REACHED
            else:
                kind = ErrorKind.OFFLINE
            raise ClaudeError(kind, f"status={exc.status_code}") from exc
        finally:
            latency = (perf_counter() - started) * 1000
            self.latencies_ms.append(latency)
            LOGGER.info("provider=%s model=%s latency_ms=%.0f", self.name, model, latency)
        self.ledger.add(model, response.usage, _searches(response))
        return response

    def health_check(self) -> bool:
        return bool(self._client or self._key_reader()) and not self.ledger.exhausted()

    def close(self) -> None:
        close = getattr(self._client, "close", None)
        if close:
            close()


def _text(response) -> str:
    return "".join(block.text for block in response.content if block.type == "text")


def _searches(response) -> int:
    return int(getattr(getattr(response.usage, "server_tool_use", None), "web_search_requests", 0) or 0)
