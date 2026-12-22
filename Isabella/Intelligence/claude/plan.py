"""Claude through the user's own subscription, using the installed Claude Code.

The user signs in to Claude Code by themselves. This module never reads, stores or
forwards credentials: it only starts the program and reads its answer.
"""

from __future__ import annotations

from collections import deque
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from time import perf_counter
from typing import Any

from Isabella.Core.config import PROJECT_ROOT
from .base import ClaudeError, ErrorKind, ProviderAnswer, WebSource


LOGGER = logging.getLogger("CLAUDE")
WORKSPACE = PROJECT_ROOT / "data" / "claude_workspace"
# With one of these set, Claude Code would bill the API instead of using the plan.
BILLING_VARIABLES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
INTERNAL_TOOLS = frozenset({"StructuredOutput"})
USED_SOURCES = re.compile(r"\n*^\W*FONTES_USADAS:(.*)\Z", re.MULTILINE | re.DOTALL)
SOURCES_INSTRUCTION = (
    "\n\nNa última linha, escreva FONTES_USADAS: seguido dos endereços completos das páginas que sustentam a resposta, "
    "separados por espaço. Essa linha é lida pelo programa, não pelo usuário."
)
LINK_LIST = re.compile(r"^Links: (\[.*\])\s*$", re.MULTILINE)


def find_claude(configured: str | None = None) -> str | None:
    """Locate the native program, never a .cmd wrapper, whose quoting is unsafe."""
    if configured:
        return configured if Path(configured).is_file() else None
    found = shutil.which("claude.exe" if sys.platform == "win32" else "claude")
    if found:
        return found
    candidates = [Path.home() / ".local" / "bin" / "claude.exe"]
    wrapper = shutil.which("claude")
    if wrapper:
        candidates.append(Path(wrapper).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe")
    return next((str(item) for item in candidates if item.is_file()), None)


class ClaudePlanProvider:
    name = "claude_plan"

    def __init__(self, config: dict[str, Any], *, popen=subprocess.Popen, executable: str | None = None) -> None:
        self.timeout = float(config["timeout_seconds"])
        self.research_timeout = float(config["research_timeout_seconds"])
        self._configured = executable or config.get("claude_code_path") or None
        self._popen = popen
        self._running: set[Any] = set()
        self._lock = threading.Lock()
        self._closed = False
        self.latencies_ms: deque[float] = deque(maxlen=200)

    def structured(self, system: str, prompt: str, schema: dict[str, Any], model: str) -> ProviderAnswer:
        result, _ = self._run(system, prompt, model, tools="", timeout=self.timeout,
                              extra=["--json-schema", json.dumps(schema, separators=(",", ":"))])
        data = result.get("structured_output")
        if not isinstance(data, dict):
            raise ClaudeError(ErrorKind.INVALID_RESPONSE, "structured output is missing")
        return ProviderAnswer(data=data)

    def research(self, system: str, prompt: str, model: str) -> ProviderAnswer:
        result, found = self._run(system + SOURCES_INSTRUCTION, prompt, model, tools="WebSearch", timeout=self.research_timeout,
                                    extra=["--allowedTools", "WebSearch"])
        text = result.get("result")
        if not isinstance(text, str) or not text.strip():
            raise ClaudeError(ErrorKind.INVALID_RESPONSE, "research answer is empty")
        # The model names the sources, but only addresses the search really returned are accepted.
        named = USED_SOURCES.search(text)
        used = [item for item in found if named and item.url in named.group(1).split()]
        return ProviderAnswer(text=USED_SOURCES.sub("", text).strip(), sources=tuple(used or found[:3]))

    def _command(self, executable: str, system_file: str, model: str, tools: str, extra: list[str]) -> list[str]:
        return [
            executable, "-p", "--model", model, "--tools", tools,
            "--disallowedTools", "mcp__*", "--strict-mcp-config", "--no-chrome",
            "--setting-sources", "", "--disable-slash-commands", "--permission-mode", "dontAsk",
            "--no-session-persistence", "--system-prompt-file", system_file,
            "--output-format", "stream-json", "--verbose", *extra,
        ]

    def _run(self, system: str, prompt: str, model: str, *, tools: str, timeout: float, extra: list[str]):
        executable = find_claude(self._configured)
        if not executable:
            raise ClaudeError(ErrorKind.NOT_INSTALLED)
        WORKSPACE.mkdir(parents=True, exist_ok=True)
        environment = {key: value for key, value in os.environ.items() if key not in BILLING_VARIABLES}
        descriptor, system_file = tempfile.mkstemp(prefix="isabella_claude_", suffix=".txt")
        started = perf_counter()
        process = None
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(system)
            try:
                # The user's words travel through stdin, never through the command line.
                process = self._popen(
                    self._command(executable, system_file, model, tools, extra),
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    cwd=str(WORKSPACE), env=environment, text=True, encoding="utf-8", errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError as exc:
                raise ClaudeError(ErrorKind.NOT_INSTALLED, type(exc).__name__) from exc
            with self._lock:
                if self._closed:
                    process.kill()
                    raise ClaudeError(ErrorKind.OFFLINE, "provider is closed")
                self._running.add(process)
            try:
                output, errors = process.communicate(prompt, timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                process.kill()
                process.communicate()
                raise ClaudeError(ErrorKind.TIMEOUT) from exc
            return self._parse(output, errors, allowed={tools} - {""})
        finally:
            with self._lock:
                self._running.discard(process)
            Path(system_file).unlink(missing_ok=True)
            latency = (perf_counter() - started) * 1000
            self.latencies_ms.append(latency)
            LOGGER.info("provider=%s model=%s latency_ms=%.0f", self.name, model, latency)

    @staticmethod
    def _parse(output: str, errors: str, allowed: set[str]):
        result: dict[str, Any] | None = None
        sources: dict[str, WebSource] = {}
        for line in output.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") == "system" and event.get("subtype") == "init":
                unexpected = set(event.get("tools") or ()) - allowed - INTERNAL_TOOLS
                if unexpected:
                    raise ClaudeError(ErrorKind.UNSAFE, f"unexpected tools: {sorted(unexpected)[:5]}")
            elif event.get("type") == "user":
                for source in _links(event):
                    sources.setdefault(source.url, source)
            elif event.get("type") == "result":
                result = event
        if result is None:
            raise _classify(None, errors or output)
        if result.get("is_error"):
            raise _classify(result.get("api_error_status"), str(result.get("result") or errors))
        return result, list(sources.values())

    def health_check(self) -> bool:
        """Confirm the program is installed and signed in, without spending usage."""
        executable = find_claude(self._configured)
        if not executable:
            return False
        environment = {key: value for key, value in os.environ.items() if key not in BILLING_VARIABLES}
        try:
            completed = subprocess.run(
                [executable, "auth", "status"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=15, env=environment, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return bool(json.loads(completed.stdout).get("loggedIn"))
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
            return False

    def close(self) -> None:
        with self._lock:
            self._closed = True
            running = list(self._running)
        for process in running:
            process.kill()


def _links(event: dict[str, Any]) -> list[WebSource]:
    """Take sources from the search tool itself, not from what the model wrote."""
    message = event.get("message")
    blocks = message.get("content") if isinstance(message, dict) else None
    found: list[WebSource] = []
    for block in blocks if isinstance(blocks, list) else ():
        content = block.get("content") if isinstance(block, dict) else None
        if isinstance(content, list):
            content = "\n".join(str(item.get("text", "")) for item in content if isinstance(item, dict))
        for match in LINK_LIST.finditer(content if isinstance(content, str) else ""):
            try:
                items = json.loads(match.group(1))
            except json.JSONDecodeError:
                continue
            found.extend(
                WebSource(str(item.get("title") or item["url"])[:200], str(item["url"]))
                for item in items if isinstance(item, dict) and str(item.get("url", "")).startswith(("https://", "http://"))
            )
    return found


def _classify(status: Any, text: str) -> ClaudeError:
    lowered = text.casefold()
    if status in {401, 403} or any(word in lowered for word in ("/login", "not logged in", "authentication", "api key", "oauth")):
        kind = ErrorKind.NOT_AUTHENTICATED
    elif status == 429 or "limit" in lowered:
        kind = ErrorKind.LIMIT_REACHED
    else:
        kind = ErrorKind.OFFLINE
    return ClaudeError(kind, f"status={status}")
