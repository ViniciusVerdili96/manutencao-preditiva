"""Mantém o monitor rodando perto do relógio e avisa quando algo sai do normal.

O alerta é uma janela própria, e não uma notificação do Windows, porque o Assistente de
Foco pode esconder notificações justamente quando a tela é duplicada em um projetor.
"""

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
)

from .diagnosis import MachineState
from .icons import IconShape, create_status_icon
from .theme import (
    AXIS_LINE,
    INK_MUTED,
    INK_ON_WARNING,
    INK_PRIMARY,
    INK_SECONDARY,
    STATUS_CRITICAL,
    STATUS_GOOD,
    STATUS_WARNING,
    STYLESHEET,
    SURFACE,
    WHITE,
)
from .ui import SPEED_LABELS, MonitorStatus, MonitorWindow

POPUP_WIDTH = 340
POPUP_MARGIN = 12

POPUP_STYLESHEET = f"""
    #alertPopup {{ background: {SURFACE}; border: 1px solid {AXIS_LINE}; }}
    #alertHeading {{ font-size: 18px; font-weight: 700; }}
    #alertCaption {{ font-size: 12px; }}
    #alertTitle {{ color: {INK_PRIMARY}; font-size: 16px; font-weight: 600; }}
    #alertMessage {{ color: {INK_SECONDARY}; font-size: 13px; }}
    QPushButton#alertDismiss {{ background: transparent; color: {INK_SECONDARY}; }}
    QPushButton#alertDismiss:hover {{ background: rgba(255, 255, 255, 0.08); }}
"""


@dataclass(frozen=True)
class Alert:
    heading: str
    title: str
    message: str
    background: str
    foreground: str = WHITE


FAULT_ALERT = Alert(
    "⚠  ALERTA",
    "Rolamento danificado",
    "A vibração saiu do padrão aprendido.",
    STATUS_CRITICAL,
)
NO_DATA_ALERT = Alert(
    "⚠  ATENÇÃO",
    "Sem dados do sensor",
    "O monitoramento está parado. Abra o monitor para ver o motivo.",
    STATUS_WARNING,
    INK_ON_WARNING,
)
UNCALIBRATED_ALERT = Alert(
    "⚠  ATENÇÃO",
    "Monitor sem referência",
    "Os alertas só funcionam depois da calibração. Abra o monitor e clique em “Calibrar referência”.",
    STATUS_WARNING,
    INK_ON_WARNING,
)


def current_alert(status: MonitorStatus, window_hidden: bool) -> Alert | None:
    if not status.receiving_data:
        return NO_DATA_ALERT
    if status.state is MachineState.BEARING_FAULT:
        return FAULT_ALERT
    if status.state is MachineState.UNCALIBRATED and window_hidden:
        return UNCALIBRATED_ALERT
    return None


STATE_ICONS = {
    MachineState.UNCALIBRATED: (IconShape.CIRCLE, INK_MUTED),
    MachineState.CALIBRATING: (IconShape.CIRCLE, STATUS_WARNING),
    MachineState.NORMAL: (IconShape.CIRCLE, STATUS_GOOD),
    MachineState.BEARING_FAULT: (IconShape.TRIANGLE, STATUS_CRITICAL),
    MachineState.STOPPED: (IconShape.SQUARE, INK_MUTED),
}
NO_DATA_ICON = (IconShape.TRIANGLE, STATUS_WARNING)


class AlertPopup(QFrame):
    """Janela no canto da tela, acima das outras, que aparece sem roubar o foco."""

    open_requested = Signal()
    dismissed = Signal()

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setObjectName("alertPopup")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet(STYLESHEET + POPUP_STYLESHEET)

        self._heading = QLabel(objectName="alertHeading")
        self._caption = QLabel(objectName="alertCaption", wordWrap=True)
        self._title = QLabel(objectName="alertTitle")
        self._message = QLabel(objectName="alertMessage", wordWrap=True)

        self._header = QFrame(objectName="alertHeader")
        header_layout = QVBoxLayout(self._header)
        header_layout.setContentsMargins(16, 10, 16, 10)
        header_layout.setSpacing(0)
        header_layout.addWidget(self._heading)
        header_layout.addWidget(self._caption)

        dismiss_button = QPushButton("Dispensar", objectName="alertDismiss")
        dismiss_button.clicked.connect(self.dismissed)
        open_button = QPushButton("Abrir monitor")
        open_button.clicked.connect(self.open_requested)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(dismiss_button)
        buttons.addWidget(open_button)

        body = QVBoxLayout()
        body.setContentsMargins(16, 12, 16, 14)
        body.setSpacing(4)
        body.addWidget(self._title)
        body.addWidget(self._message)
        body.addSpacing(8)
        body.addLayout(buttons)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)  # deixa a borda da janela aparecer
        layout.setSpacing(0)
        layout.addWidget(self._header)
        layout.addLayout(body)

    @property
    def title(self) -> str:
        return self._title.text()

    def show_alert(self, alert: Alert, caption: str) -> None:
        self._heading.setText(alert.heading)
        self._caption.setText(caption)
        self._title.setText(alert.title)
        self._message.setText(alert.message)
        self._header.setStyleSheet(
            f"#alertHeader {{ background: {alert.background}; }}"
            f"QLabel {{ color: {alert.foreground}; }}"
        )

        self.layout().activate()  # sem isso, a altura calculada seria a do texto anterior
        self.setFixedSize(POPUP_WIDTH, self.layout().totalHeightForWidth(POPUP_WIDTH))
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.width() - POPUP_MARGIN, area.bottom() - self.height() - POPUP_MARGIN)
        self.show()


class TrayMonitor(QObject):
    """Esconde a janela minimizada perto do relógio e mostra os alertas enquanto ela não está à vista."""

    def __init__(self, window: MonitorWindow) -> None:
        super().__init__(window)
        self._window = window
        self._shown_alert: Alert | None = None
        self._alert_dismissed = False

        self._popup = AlertPopup()
        self._popup.open_requested.connect(self.open_window)
        self._popup.dismissed.connect(self._dismiss_alert)

        self._menu = self._build_menu()
        self._tray = QSystemTrayIcon(self)
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_tray_activated)

        # Com a janela escondida, fechar o alerta não pode encerrar o programa: quem encerra é `_shut_down`.
        QApplication.setQuitOnLastWindowClosed(False)
        window.installEventFilter(self)
        window.status_changed.connect(self._on_status_changed)
        self._update_icon()
        self._tray.show()

    def open_window(self) -> None:
        self._popup.hide()
        self._window.setWindowState(self._window.windowState() & ~Qt.WindowState.WindowMinimized)
        self._window.show()
        self._window.raise_()
        self._window.activateWindow()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        event_type = event.type()
        if event_type == QEvent.Type.WindowStateChange and self._window.isMinimized():
            # O Windows ainda está minimizando a janela: esconder agora atrapalharia a restauração.
            QTimer.singleShot(0, self._window.hide)
        elif event_type in (QEvent.Type.Hide, QEvent.Type.WindowActivate):
            self._update_alert()
        elif event_type == QEvent.Type.Close:
            self._shut_down()
        return False

    def _build_menu(self) -> QMenu:
        menu = QMenu()
        menu.addAction("Abrir monitor").triggered.connect(self.open_window)
        if self._window.simulated_speed is not None:
            menu.addMenu(self._build_simulation_menu(menu))
        menu.addSeparator()
        menu.addAction("Sair").triggered.connect(self._window.close)
        return menu

    def _build_simulation_menu(self, parent: QMenu) -> QMenu:
        menu = QMenu("Dados simulados", parent)
        speeds = QActionGroup(menu)
        for speed, label in SPEED_LABELS.items():
            action = speeds.addAction(label)
            action.setData(speed)
            action.setCheckable(True)
            menu.addAction(action)

        def mark_current_speed() -> None:
            for action in speeds.actions():
                action.setChecked(action.data() == self._window.simulated_speed)

        menu.aboutToShow.connect(mark_current_speed)
        speeds.triggered.connect(lambda action: self._window.select_simulated_speed(action.data()))
        return menu

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.open_window()

    def _on_status_changed(self) -> None:
        self._update_icon()
        self._update_alert()

    def _update_icon(self) -> None:
        status = self._window.status
        shape, color = STATE_ICONS[status.state] if status.receiving_data else NO_DATA_ICON
        self._tray.setIcon(create_status_icon(shape, color))
        self._tray.setToolTip(
            f"{self._window.windowTitle()}\n{self._window.linked_customer.summary}\n{status.title}"
        )

    def _update_alert(self) -> None:
        window_visible = self._window.isVisible()
        alert = current_alert(self._window.status, window_hidden=not window_visible)
        if alert != self._shown_alert:
            self._shown_alert = alert
            self._alert_dismissed = False

        # Com a janela em primeiro plano, a faixa colorida dela já mostra a mesma informação.
        window_in_front = window_visible and self._window.isActiveWindow()
        if alert is None or window_in_front or self._alert_dismissed:
            self._popup.hide()
        else:
            self._popup.show_alert(alert, self._popup_caption())

    def _popup_caption(self) -> str:
        summary = self._window.linked_customer.summary
        return summary if self._window.simulated_speed is None else f"{summary} · MODO SIMULADO"

    def _dismiss_alert(self) -> None:
        self._alert_dismissed = True
        self._popup.hide()

    def _shut_down(self) -> None:
        # Sem isso, o evento de esconder a janela ao fechar reabriria o alerta.
        self._window.removeEventFilter(self)
        self._popup.hide()
        self._tray.hide()
        QApplication.quit()
