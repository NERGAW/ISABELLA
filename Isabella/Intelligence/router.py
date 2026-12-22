"""Fast hybrid intent router for text requests."""

import logging
import re
from collections import deque
from time import perf_counter
import unicodedata

from .models import Intent, SkillRequest


LOGGER = logging.getLogger("ROUTER")
# Only an order may trigger an action. A question that merely mentions "volume",
# "desligar" or "GitHub" is a conversation.
ADDRESS = r"(?:(?:ei|oi|ola|hey|ok)\s+)?(?:isabel+[ae]|izabel+[ae])\b[\s,.:!-]*"
POLITE = (
    r"(?:(?:por favor|por gentileza|agora|entao|ja|voce|pode|poderia|consegue|preciso|quero|queria|gostaria de|"
    r"vamos|me|que voce)\b[\s,]*)*"
)
LEAD = re.compile(rf"^(?:{ADDRESS})?{POLITE}")
QUESTION = re.compile(
    r"^(?:como|o que|que|qual|quais|quem|quando|quanto|quantos|quantas|onde|aonde|por que|porque|pra que|para que|"
    r"explique|explica|conte|conta|fale|fala|defina|descreva|resuma|diga|ensine|ensina|ajude|ajuda)\b"
)
COMMAND = re.compile(
    r"^(?:abra|abre|abrir|inicie|inicia|iniciar|feche|fecha|fechar|encerre|encerrar|entre n[oa]|entrar n[oa]|"
    r"tire|tira|tirar|capture|capturar|captura|screenshot|"
    r"deslig(?:ue|a|ar)|reinici(?:e|a|ar)|suspend(?:a|e|er)|diagnosticos?|diagnostique|"
    r"(?:(?:ative|ativar|mude para|entre em) (?:o )?)?modo (?:normal|engenharia|engineering|privacidade|privacy|offline|movel|mobile))\b"
)
VOLUME_COMMAND = re.compile(
    r"^(?:(?:aumente|aumenta|aumentar|suba|sobe|diminua|diminui|diminuir|abaixe|abaixa|baixe|baixa|ajuste|ajustar|"
    r"coloque|coloca|deixe|deixa|mude|muda|ponha|defina|definir)\b.*\bvolume\b|volume\s+(?:em |para |a |na )?(?:\d|metade))"
)
RUN_DIAGNOSTICS = re.compile(r"^(?:faca|faz|fazer|execute|executar|rode|rodar|mostre|mostrar)\b.*\bdiagnost")
KNOWN_TARGETS = ("discord", "youtube", "github", "steam", "whatsapp", "vscode", "vs code", "chrome", "editor de codigo")
OPEN_KNOWN = re.compile(r"^(?:usar|use|assistir|ver|acessar|acesse)\b")
RESEARCH_PATTERNS = (
    r"\bpesquis\w*\b", r"\bbusque\b", r"\bprocure\b", r"\bconsulte\b",
    r"\bhoje\b", r"\batual(?:mente)?\b", r"\bultim[oa]s?\b", r"\bnoticias?\b",
    r"\bversao atual\b", r"\bversao (?:mais )?recente\b", r"\bcom fontes?\b",
)
VISION_PATTERNS = (
    r"\bolhe (?:a |para a )?minha tela\b", r"\bo que (?:esta|tem) (?:aparecendo )?(?:na(?: minha)?|em minha) tela\b",
    r"\bque erro (?:e|eh) esse\b", r"\bo que significa (?:esse|essa|esta) (?:erro|mensagem)\b",
    r"\bresuma o que esta aberto\b", r"\bdescreva (?:a |minha )?tela\b",
)


class Router:
    def __init__(self) -> None:
        self.latencies_ms: deque[float] = deque(maxlen=200)

    def route(self, text: str) -> Intent:
        started = perf_counter()
        normalized = self.normalize_text(text)
        if any(re.search(pattern, normalized) for pattern in VISION_PATTERNS):
            intent = Intent.VISION
            latency = (perf_counter() - started) * 1000
            self.latencies_ms.append(latency)
            LOGGER.info("input_chars=%d intent=%s latency_ms=%.3f", len(text), intent.value, latency)
            return intent
        if any(re.search(pattern, normalized) for pattern in RESEARCH_PATTERNS):
            intent = Intent.RESEARCH
            latency = (perf_counter() - started) * 1000
            self.latencies_ms.append(latency)
            LOGGER.info("input_chars=%d intent=%s latency_ms=%.3f", len(text), intent.value, latency)
            return intent
        clauses = [part.strip() for part in re.split(r"\b(?:e depois|depois|e entao|e)\b|,", normalized) if part.strip()]
        action_clauses = sum(self._is_action(clause) for clause in clauses)
        if action_clauses >= 2:
            intent = Intent.MULTI_STEP
        elif self._is_action(normalized):
            intent = Intent.SINGLE_SKILL
        else:
            intent = Intent.CONVERSATION
        latency = (perf_counter() - started) * 1000
        self.latencies_ms.append(latency)
        LOGGER.info("input_chars=%d intent=%s latency_ms=%.3f", len(text), intent.value, latency)
        return intent

    @staticmethod
    def _is_action(text: str) -> bool:
        """Accept only orders: the sentence must start with a command verb."""
        order = LEAD.sub("", text, count=1).strip()
        if order.startswith(("http://", "https://")):
            return True
        if QUESTION.match(order) and not VOLUME_COMMAND.match(order):
            return False
        if order.strip(" .!") in KNOWN_TARGETS:
            return True
        return bool(
            COMMAND.match(order) or VOLUME_COMMAND.match(order) or RUN_DIAGNOSTICS.match(order)
            or (OPEN_KNOWN.match(order) and any(target in order for target in KNOWN_TARGETS))
        )

    def is_mixed(self, text: str) -> bool:
        """True when an order comes together with something that is not an order."""
        normalized = self.normalize_text(text)
        clauses = [part.strip() for part in re.split(r"\b(?:e depois|depois|e entao|e)\b|[,;.?!]", normalized) if part.strip()]
        # Courtesy and the name alone say nothing that needs an answer.
        meaningful = [clause for clause in clauses if LEAD.sub("", clause, count=1).strip()]
        orders = sum(self._is_action(clause) for clause in meaningful)
        return 0 < orders < len(meaningful)

    def skill_request(self, text: str) -> SkillRequest:
        normalized = self.normalize_text(text)
        mode_match = re.search(r"\bmodo\s+(normal|engenharia|engineering|privacidade|privacy|offline|movel|mobile)\b", normalized)
        if mode_match:
            return SkillRequest("system.set_mode", {"mode": mode_match.group(1)})
        if "diagnost" in normalized:
            return SkillRequest("system.diagnostics", {"detailed": "detalhad" in normalized})
        if any(term in normalized for term in ("camera", "webcam")) and any(term in normalized for term in ("capture", "captura", "tire", "imagem", "foto")):
            return SkillRequest("vision.capture_camera", {})
        if any(term in normalized for term in ("janela ativa", "janela atual")) and any(term in normalized for term in ("capture", "captura", "tire")):
            return SkillRequest("vision.capture_active_window", {})
        if "tela" in normalized and any(term in normalized for term in ("capture", "captura", "tire")):
            return SkillRequest("vision.capture_screen", {})
        url_match = re.search(r"https?://[^\s]+", normalized)
        if url_match:
            return SkillRequest("browser.open_url", {"url": url_match.group(0).rstrip(".,!?")})
        if "captura" in normalized or "screenshot" in normalized:
            return SkillRequest("system.screenshot", {})
        if "volume" in normalized:
            match = re.search(r"(\d{1,3})", normalized)
            value = int(match.group(1)) if match else (50 if "metade" in normalized else -1)
            return SkillRequest("system.set_volume", {"value": value})
        timer = re.search(r"(?:deslig\w*).+?(\d+)\s*min", normalized)
        if timer:
            return SkillRequest("system.shutdown_timer", {"minutes": int(timer.group(1))})
        for action, skill in (
            ("deslig", "system.shutdown"),
            ("reinici", "system.restart"),
            ("suspend", "system.sleep"),
        ):
            if action in normalized:
                return SkillRequest(skill, {})
        for target in ("youtube", "github", "google"):
            if target in normalized:
                return SkillRequest("browser.open_url", {"target": target})
        aliases = (
            (("discord",), "discord"),
            (("steam",), "steam"),
            (("whatsapp", "whats app"), "whatsapp"),
            (("vs code", "vscode", "visual studio code", "editor de codigo"), "vscode"),
            (("bloco de notas", "notepad"), "notepad"),
            (("calculadora", "calculator", "calc"), "calculator"),
            (("explorador de arquivos", "explorer"), "explorer"),
            (("chrome",), "chrome"),
        )
        name = next((app_id for names, app_id in aliases if any(alias in normalized for alias in names)), None)
        if name is None:
            match = re.search(r"(?:abra|abre|abrir|inicie|iniciar)\s+(?:o|a)?\s*(.+?)(?:\s+para mim)?[.!?]*$", normalized)
            name = match.group(1).strip() if match else normalized
        skill = "applications.close" if any(word in normalized for word in ("feche", "fechar")) else "applications.open"
        return SkillRequest(skill, {"name": name})

    @staticmethod
    def normalize_text(text: str) -> str:
        decomposed = unicodedata.normalize("NFKD", text.strip().lower())
        return "".join(character for character in decomposed if not unicodedata.combining(character))

    @property
    def average_latency_ms(self) -> float:
        return sum(self.latencies_ms) / len(self.latencies_ms) if self.latencies_ms else 0.0
