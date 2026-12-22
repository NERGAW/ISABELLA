"""Colours, names and style shared by the desktop interface."""

BACKGROUND, PANEL, LINE = "#0A0E14", "#10161F", "#1E2A38"
TEXT, MUTED = "#DCE6F0", "#8393A6"
CYAN, VIOLET = "#54D7E8", "#8F7CFF"
OK, WARNING, DANGER = "#5BD69B", "#F2B84B", "#FF6B6B"

STATE = {
    "IDLE": ("Pronta", CYAN), "LISTENING": ("Ouvindo", OK), "TRANSCRIBING": ("Entendendo", OK),
    "THINKING": ("Pensando", VIOLET), "SEARCHING": ("Pesquisando", VIOLET), "VISION ANALYZING": ("Olhando a tela", VIOLET),
    "PLANNING": ("Planejando", VIOLET), "EXECUTING": ("Executando", WARNING), "SPEAKING": ("Falando", CYAN), "ERROR": ("Algo falhou", DANGER),
}
SYSTEM_NAMES = {
    "CORE": "Núcleo", "CLAUDE": "Claude", "LLM": "Modelo local", "MEMORY": "Memória", "CONTEXT": "Contexto", "VISION": "Visão",
    "RESEARCH": "Pesquisa", "VOICE INPUT": "Microfone", "VOICE OUTPUT": "Voz", "SKILLS": "Ações", "PLANNER": "Planejador", "NODES": "Dispositivos",
}
STATUS_NAMES = {"ONLINE": "ativo", "READY": "ativo", "LOADING": "iniciando", "BUSY": "ocupado", "DEGRADED": "limitado", "OFFLINE": "desligado", "ERROR": "erro"}
MODE_NAMES = {"NORMAL": "Normal", "ENGINEERING": "Engenharia", "PRIVACY": "Privacidade", "OFFLINE": "Offline", "MOBILE": "Móvel"}


def status_kind(status: str) -> str:
    if status in {"ONLINE", "READY"} or status.endswith(" ONLINE"):
        return "ok"
    return "busy" if status in {"LOADING", "BUSY", "DEGRADED"} else "error" if status == "ERROR" else "off"


def status_text(status: str) -> str:
    if status.endswith(" ONLINE"):
        amount = status.split()[0]
        return f"{amount} ativo{'s' if amount != '1' else ''}"
    return STATUS_NAMES.get(status, status.casefold())


STYLE = f"""
QMainWindow, QWidget {{ background:{BACKGROUND}; color:{TEXT}; font:10pt "Segoe UI"; }}
QLabel, QScrollArea, QWidget#column {{ background:transparent; }}
QScrollArea {{ border:none; }}
QFrame#panel {{ background:{PANEL}; border:1px solid {LINE}; border-radius:10px; }}
QFrame#panel QWidget {{ background:transparent; }}
QLabel#brand {{ font:600 15pt "Bahnschrift","Segoe UI"; color:#F2F7FB; }}
QLabel#heading {{ font:600 10pt "Bahnschrift","Segoe UI"; color:{TEXT}; }}
QLabel#state {{ font:600 17pt "Bahnschrift","Segoe UI"; }}
QLabel#number {{ font:600 15pt "Bahnschrift","Segoe UI"; }}
QLabel#muted {{ color:{MUTED}; }}
QLabel[kind="ok"] {{ color:{OK}; }} QLabel[kind="busy"] {{ color:{WARNING}; }}
QLabel[kind="error"] {{ color:{DANGER}; }} QLabel[kind="off"] {{ color:{MUTED}; }}
QLabel#user {{ background:#17324A; border-radius:10px; padding:9px 12px; margin-left:72px; }}
QLabel#assistant {{ background:#151D28; border-left:2px solid {CYAN}; border-radius:4px; padding:9px 12px; margin-right:40px; }}
QLabel#system {{ color:{MUTED}; padding:4px 12px; }}
QLabel#error {{ background:#331A1F; color:#FFB3B3; border-radius:10px; padding:9px 12px; margin-right:40px; }}
QListWidget {{ background:transparent; border:none; outline:none; }}
QListWidget::item {{ border:none; padding:3px; }} QListWidget::item:selected {{ background:transparent; }}
QPlainTextEdit {{ background:#0C121A; border:1px solid {LINE}; border-radius:8px; padding:7px; selection-background-color:#2A5A78; }}
QFrame#panel QPlainTextEdit {{ background:#0C121A; }}
QPlainTextEdit:focus {{ border-color:{CYAN}; }}
QPushButton, QFrame#panel QPushButton {{ background:#182230; border:1px solid #2A3A4D; border-radius:7px; padding:7px 12px; font-weight:600; }}
QPushButton:hover, QFrame#panel QPushButton:hover {{ background:#213044; }}
QPushButton:focus {{ border-color:{CYAN}; }}
QPushButton:checked, QFrame#panel QPushButton:checked {{ background:#14404C; border-color:{CYAN}; color:#E9FBFE; }}
QPushButton#send, QFrame#panel QPushButton#send {{ background:{CYAN}; border-color:{CYAN}; color:#062127; }}
QPushButton:disabled, QFrame#panel QPushButton:disabled, QPlainTextEdit:disabled {{ color:#56677A; background:#121A24; border-color:{LINE}; }}
QLineEdit, QSpinBox, QFrame#panel QLineEdit, QFrame#panel QSpinBox {{ background:#0C121A; border:1px solid {LINE}; border-radius:7px; padding:6px 8px; }}
QLineEdit:focus, QSpinBox:focus {{ border-color:{CYAN}; }}
QTabWidget::pane {{ border:none; }} QTabBar::tab {{ background:transparent; border:none; border-bottom:2px solid transparent; padding:8px 16px; color:{MUTED}; }} QTabBar::tab:selected {{ color:{TEXT}; border-bottom:2px solid {CYAN}; }}
QCheckBox {{ spacing:8px; }} QCheckBox::indicator {{ width:14px; height:14px; border:1px solid #4A5F77; border-radius:4px; background:#0C121A; }}
QCheckBox::indicator:checked {{ background:{CYAN}; border-color:{CYAN}; }} QCheckBox:focus {{ color:{CYAN}; }}
QSlider::groove:horizontal {{ height:6px; background:#1A2532; border-radius:3px; }}
QSlider::sub-page:horizontal {{ background:{CYAN}; border-radius:3px; }}
QSlider::handle:horizontal {{ background:#E9FBFE; width:14px; margin:-4px 0; border-radius:7px; }}
QSlider::sub-page:horizontal:disabled {{ background:#33465A; }} QSlider::handle:horizontal:disabled {{ background:#56677A; }}
QScrollBar:vertical {{ background:transparent; width:9px; }} QScrollBar::handle:vertical {{ background:#26364A; border-radius:4px; min-height:30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background:none; height:0; }}
QMenuBar, QMenu {{ background:{BACKGROUND}; }} QMenuBar::item:selected, QMenu::item:selected {{ background:#182230; }}
QMenu {{ border:1px solid {LINE}; }} QMenu::item {{ padding:6px 22px; }}
"""
