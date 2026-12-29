"""Cores e estilos da interface, reunidos em um único lugar."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

# Superfícies
PAGE = "#0a0f17"
SURFACE = "#121a26"
SURFACE_RAISED = "#1f2a3a"
BORDER = "rgba(255, 255, 255, 0.10)"
AXIS_LINE = "#465569"

# Texto
INK_PRIMARY = "#f0f3f7"
INK_SECONDARY = "#b9c2cf"
INK_MUTED = "#8593a6"
INK_ON_WARNING = "#0b0b0b"
WHITE = "#ffffff"

# Destaque: botões, aba ativa e país do cliente
ACCENT = "#3987e5"
ACCENT_STRONG = "#256abf"  # fundo de botão: o texto branco precisa de mais contraste
ACCENT_HOVER = "#2a78d6"

# Séries dos gráficos, validadas contra SURFACE para daltonismo e contraste
AXIS_COLORS = {"X": "#3987e5", "Y": "#d95926", "Z": "#199e70"}

# Condição da máquina. Em operação normal, a faixa fica discreta, para o alarme se destacar.
STATUS_GOOD = "#0ca30c"
STATUS_GOOD_QUIET = "#14361f"
STATUS_WARNING = "#fab219"
STATUS_CRITICAL = "#d03b3b"

STYLESHEET = f"""
    #page {{ background: {PAGE}; }}
    QLabel {{ color: {INK_PRIMARY}; }}

    #card, #tile {{
        background: {SURFACE};
        border: 1px solid {BORDER};
        border-radius: 10px;
    }}
    #cardTitle {{ color: {INK_MUTED}; font-size: 11px; font-weight: 700; }}
    #cardSubtitle {{ color: {INK_MUTED}; font-size: 12px; }}
    #chartTitle {{ font-size: 13px; font-weight: 600; }}
    #legendLabel {{ color: {INK_SECONDARY}; font-size: 12px; }}

    #tileLabel {{ color: {INK_SECONDARY}; font-size: 12px; }}
    #tileCaption {{ color: {INK_MUTED}; font-size: 12px; }}
    #tileValue {{ font-size: 24px; font-weight: 600; }}

    #brandTitle {{ font-size: 16px; font-weight: 700; }}
    #brandSubtitle {{ color: {INK_MUTED}; font-size: 12px; }}
    #simulationNotice {{ color: {INK_SECONDARY}; font-size: 12px; }}
    #warningChip, #neutralChip {{
        border-radius: 4px;
        padding: 3px 8px;
        font-size: 11px;
        font-weight: 700;
    }}
    #warningChip {{ background: {STATUS_WARNING}; color: {INK_ON_WARNING}; }}
    #neutralChip {{ background: rgba(255, 255, 255, 0.08); color: {INK_SECONDARY}; }}

    #bannerTitle {{ font-size: 24px; font-weight: 700; }}
    #bannerHint {{ font-size: 13px; }}

    #siteName {{ font-size: 15px; font-weight: 600; }}
    #siteClock {{ font-size: 22px; font-weight: 600; }}

    #heroValue {{ font-size: 24px; font-weight: 700; }}
    #clockValue {{ font-size: 36px; font-weight: 600; }}
    #fieldLabel {{ color: {INK_MUTED}; font-size: 12px; }}
    #fieldValue {{ font-size: 14px; font-weight: 600; }}
    #fieldDetail {{ color: {INK_SECONDARY}; font-size: 12px; }}
    #recordValue {{ font-size: 17px; font-weight: 700; }}
    #lastRecordValue {{ font-size: 14px; font-weight: 600; }}
    #countValue {{ font-size: 28px; font-weight: 700; }}
    #checkValue {{ font-size: 13px; font-weight: 600; }}
    #readingValue {{ font-size: 17px; font-weight: 700; }}
    #saveWarning {{ color: {STATUS_WARNING}; font-size: 12px; }}
    #conditionChip {{ border-radius: 6px; padding: 6px 12px; font-size: 13px; font-weight: 700; }}

    #customerList {{
        background: {SURFACE};
        border: 1px solid {BORDER};
        border-radius: 10px;
        padding: 4px;
        outline: 0;
    }}
    #customerList::item {{ border-radius: 6px; }}
    #customerList::item:hover:!selected {{ background: rgba(255, 255, 255, 0.05); }}
    #customerList::item:selected {{ background: rgba(57, 135, 229, 0.25); }}
    #regionLabel {{ color: {INK_MUTED}; font-size: 11px; font-weight: 700; padding: 6px 0 0 10px; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px 0; }}
    QScrollBar::handle:vertical {{
        background: rgba(255, 255, 255, 0.20);
        border-radius: 4px;
        min-height: 24px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    #rowName {{ font-size: 13px; font-weight: 600; }}
    #rowDetail {{ color: {INK_SECONDARY}; font-size: 11px; }}

    QPushButton {{
        background: {ACCENT_STRONG};
        color: {WHITE};
        border: none;
        border-radius: 6px;
        padding: 9px 16px;
        font-size: 13px;
        font-weight: 600;
    }}
    QPushButton:hover {{ background: {ACCENT_HOVER}; }}
    QPushButton:disabled {{ background: {SURFACE_RAISED}; color: {INK_MUTED}; }}
    QPushButton#ghostButton {{
        background: transparent;
        color: {INK_SECONDARY};
        border: 1px solid {BORDER};
        padding: 5px 12px;
        font-size: 12px;
    }}
    QPushButton#ghostButton:hover {{ background: rgba(255, 255, 255, 0.08); }}

    QTabWidget::pane {{ border: none; }}
    QTabBar {{ qproperty-drawBase: 0; }}
    QTabBar::tab {{
        background: transparent;
        color: {INK_SECONDARY};
        border-bottom: 2px solid transparent;
        padding: 6px 18px;
        font-size: 13px;
        font-weight: 600;
    }}
    QTabBar::tab:hover {{ color: {INK_PRIMARY}; }}
    QTabBar::tab:selected {{ color: {INK_PRIMARY}; border-bottom: 2px solid {ACCENT}; }}

    QMessageBox {{ background: {SURFACE}; }}
"""


def apply_theme(application: QApplication) -> None:
    """Deixa escuros também o que o Windows desenha: barra de título, menus e listas suspensas."""
    application.setStyle("Fusion")
    application.styleHints().setColorScheme(Qt.ColorScheme.Dark)
