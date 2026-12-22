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
    r"(?:tire|tira|tirar)(?=.*\b(?:captura|foto|print|screenshot|imagem)\b)|capture|capturar|captura|screenshot|"
    r"deslig(?:ue|a|ar)|reinici(?:e|a|ar)|suspend(?:a|e|er)|diagnosticos?|diagnostique|"
    r"(?:(?:ative|ativar|mude para|entre em) (?:o )?)?modo (?:normal|engenharia|engineering|privacidade|privacy|offline|movel|mobile))\b"
)
RAISE = r"aument(?:e|a|ar)|sub(?:a|ir)|sobe"
LOWER = r"diminu(?:a|i|ir)|abaix(?:e|a|ar)|baix(?:e|a|ar)|reduz(?:a|ir)?"
DEFINE = r"ajust(?:e|a|ar)|coloqu?(?:e|a|ar)|coloca|deix(?:e|a|ar)|mud(?:e|a|ar)|ponha|poe|bot(?:e|a|ar)|defin(?:a|e|ir)"
AMOUNT = r"(?:\d|metade|maximo|minimo)"
LEVEL_COMMAND = re.compile(
    rf"^(?:(?:{RAISE}|{LOWER})\b.*\b(?:volume|som|brilho)\b"
    rf"|(?:{DEFINE})\b.*\b(?:volume|som|brilho)\b.*{AMOUNT}"
    rf"|(?:volume|brilho)\b(?!.*\b(?:de uma?|do cubo)\b).*{AMOUNT})"
)
MUTE = re.compile(r"^(?:silenci(?:e|a|ar)|mut(?:e|a|ar)|(?:coloque|coloca|deixe|deixa|ative|ativa|ponha)\b.*\bmudo)\b(?: o (?:som|audio|volume|computador|pc))?[ .!]*$")
UNMUTE = re.compile(r"^(?:desmut(?:e|a|ar)|(?:tire|tira|desative|desativa|saia)\b.*\bmudo)\b")
LOCK = re.compile(r"^(?:bloqu(?:eie|eia|ear)|trav(?:e|a|ar))(?:\s+(?:o|a|meu|minha|este|esse))?(?:\s+(?:computador|pc|windows|tela|maquina|sessao))?[ .!]*(?:agora)?[ .!]*$")
SELECT_MONITOR = re.compile(r"^(?:control(?:e|a|ar)|us(?:e|a|ar)|selecion(?:e|a|ar)|escolh(?:a|e|er))\b.*\b(?:monitor(?:es)?|telas?)\b")
TIME_QUESTION = re.compile(r"^(?:que horas sao|que hora e|qual(?: e)? a hora|diga as horas|horas)(?: agora| ai)?[ ?.!]*$")
DATE_QUESTION = re.compile(r"^(?:que dia e hoje|(?:hoje e )?que dia(?: da semana)?(?: e)?(?: hoje)?|qual(?: e)? a data(?: de hoje)?)[ ?.!]*$")
PC_INFO = re.compile(r"^(?:como esta|mostre|mostra|informe|diga|qual(?: e)?)\b.*\b(?:uso|estado|status|situacao|desempenho) d[oa] (?:computador|pc|maquina|processador|cpu|memoria)\b|^como esta o (?:computador|pc)[ ?.!]*$")
ALARM_ON = re.compile(r"^(?:ativ(?:e|a|ar)|lig(?:ue|a|ar)|dispar(?:e|a|ar)|acion(?:e|a|ar)|toqu?(?:e|ar)) (?:o |a )?(?:alarme|sirene)(?: de seguranca)?(?: agora)?[ .!]*$")
ALARM_OFF = re.compile(r"^(?:desativ(?:e|a|ar)|deslig(?:ue|a|ar)|par(?:e|a|ar)|silenci(?:e|a|ar)) (?:o |a )?(?:alarme|sirene)(?: de seguranca)?(?: agora)?[ .!]*$")
GESTURES_ON = re.compile(r"^(?:ativ(?:e|a|ar)|lig(?:ue|a|ar)|habilit(?:e|a|ar))\b.*\bgestos?\b")
GESTURES_OFF = re.compile(r"^(?:desativ(?:e|a|ar)|deslig(?:ue|a|ar)|desabilit(?:e|a|ar)|par(?:e|a|ar))\b.*\bgestos?\b")
SMALL_STEP = 10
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
        asks_clock = bool(DATE_QUESTION.match(LEAD.sub("", normalized, count=1)))
        if not asks_clock and any(re.search(pattern, normalized) for pattern in RESEARCH_PATTERNS):
            intent = Intent.RESEARCH
            latency = (perf_counter() - started) * 1000
            self.latencies_ms.append(latency)
            LOGGER.info("input_chars=%d intent=%s latency_ms=%.3f", len(text), intent.value, latency)
            return intent
        clauses = self._clauses(text, ",")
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
        if TIME_QUESTION.match(order) or DATE_QUESTION.match(order) or PC_INFO.match(order):
            return True
        if QUESTION.match(order):
            return False
        if order.strip(" .!") in KNOWN_TARGETS:
            return True
        return bool(
            COMMAND.match(order) or LEVEL_COMMAND.match(order) or MUTE.match(order) or UNMUTE.match(order)
            or ALARM_ON.match(order) or ALARM_OFF.match(order) or GESTURES_ON.match(order) or GESTURES_OFF.match(order) or LOCK.match(order) or (SELECT_MONITOR.match(order) and _take_monitor(order)[0] is not None) or RUN_DIAGNOSTICS.match(order)
            or (OPEN_KNOWN.match(order) and any(target in order for target in KNOWN_TARGETS))
        )

    def _clauses(self, text: str, punctuation: str) -> list[str]:
        """Split before removing accents, or the verb "é" would be read as the word "e"."""
        composed = unicodedata.normalize("NFC", text.lower())
        parts = re.split(rf"\b(?:e depois|depois|e então|e entao|e)\b|{punctuation}", composed)
        return [clause for clause in map(self.normalize_text, parts) if clause]

    def is_mixed(self, text: str) -> bool:
        """True when an order comes together with something that is not an order."""
        # Courtesy, the name alone and the end of "monitores 1 e 2" need no answer.
        meaningful = [
            clause for clause in self._clauses(text, "[,;.?!]")
            if LEAD.sub("", clause, count=1).strip() and not clause.isdigit()
        ]
        orders = sum(self._is_action(clause) for clause in meaningful)
        return 0 < orders < len(meaningful)

    def skill_request(self, text: str) -> SkillRequest:
        normalized = self.normalize_text(text)
        order = LEAD.sub("", normalized, count=1).strip()
        direct = self._computer_request(order)
        if direct:
            return direct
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
        if any(word in normalized for word in ("captura", "screenshot", "print")):
            return SkillRequest("system.screenshot", {})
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
    def _computer_request(order: str) -> SkillRequest | None:
        if TIME_QUESTION.match(order):
            return SkillRequest("system.datetime", {"part": "time"})
        if DATE_QUESTION.match(order):
            return SkillRequest("system.datetime", {"part": "date"})
        if PC_INFO.match(order):
            return SkillRequest("system.info", {})
        if MUTE.match(order) or UNMUTE.match(order):
            return SkillRequest("system.mute", {"muted": bool(MUTE.match(order))})
        if ALARM_ON.match(order) or ALARM_OFF.match(order):
            return SkillRequest("security.alarm_start" if ALARM_ON.match(order) else "security.alarm_stop", {})
        if GESTURES_ON.match(order) or GESTURES_OFF.match(order):
            return SkillRequest("gestures.enable" if GESTURES_ON.match(order) else "gestures.disable", {})
        if LOCK.match(order):
            return SkillRequest("system.lock", {})
        if LEVEL_COMMAND.match(order):
            return _level_request(order)
        if SELECT_MONITOR.match(order):
            monitor, _ = _take_monitor(order)
            if monitor is not None:
                return SkillRequest("display.select_monitor", {"monitor": monitor})
        return None

    @staticmethod
    def normalize_text(text: str) -> str:
        decomposed = unicodedata.normalize("NFKD", text.strip().lower())
        return "".join(character for character in decomposed if not unicodedata.combining(character))

    @property
    def average_latency_ms(self) -> float:
        return sum(self.latencies_ms) / len(self.latencies_ms) if self.latencies_ms else 0.0


def _take_monitor(order: str) -> tuple[int | None, str]:
    """Read which monitor was named, and return the sentence without it."""
    everything = r"\b(?:(?:os |nos |dos )?(?:dois|ambos(?: os)?|todos os) (?:monitores|telas)|(?:as |nas |das )?duas telas|(?:monitores|telas) (?:1|um) e (?:2|dois)|ambos)\b"
    if re.search(everything, order):
        return 0, re.sub(everything, " ", order)
    words = {"um": 1, "dois": 2, "primeiro": 1, "primeira": 1, "segundo": 2, "segunda": 2}
    named = re.search(r"\b(?:monitor|tela)\s+(\d|um|dois)\b|\b(primeir[oa]|segund[oa])\s+(?:monitor|tela)\b", order)
    if not named:
        return None, order
    word = named.group(1) or named.group(2)
    return words.get(word) or int(word), order[:named.start()] + " " + order[named.end():]


def _level_request(order: str) -> SkillRequest:
    monitor, sentence = _take_monitor(order)
    brightness = "brilho" in sentence
    extra = {"monitor": monitor} if brightness and monitor is not None else {}
    number = re.search(r"\d{1,3}", sentence)
    exact = {"metade": 50, "maximo": 100, "minimo": 0}
    level = next((value for word, value in exact.items() if word in sentence), None)
    raising, lowering = re.match(rf"(?:{RAISE})\b", sentence), re.match(rf"(?:{LOWER})\b", sentence)
    relative = (raising or lowering) and level is None and not re.search(r"\b(?:para|pra|ate)\s+(?:os? )?\d", sentence)
    if relative:
        amount = int(number.group()) if number else SMALL_STEP
        skill = "display.adjust_brightness" if brightness else "system.adjust_volume"
        return SkillRequest(skill, {"delta": amount if raising else -amount, **extra})
    value = int(number.group()) if number else level
    return SkillRequest("display.set_brightness" if brightness else "system.set_volume", {"value": value, **extra})
