import gc
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QSystemTrayIcon

from preditiva.config import AppConfig
from preditiva.diagnosis import MachineState
from preditiva.fleet import Fleet
from preditiva.monitor import VibrationMonitor
from preditiva.sources import SimulatedSource
from preditiva.tray import (
    FAULT_ALERT,
    NO_DATA_ALERT,
    UNCALIBRATED_ALERT,
    TrayMonitor,
    current_alert,
)
from preditiva.ui import MonitorStatus, MonitorWindow

CONFIG = AppConfig()
FRAME_SECONDS = 0.1


def create_window(source: SimulatedSource, data_folder) -> MonitorWindow:
    fleet = Fleet(CONFIG.customers, data_folder)
    monitor = VibrationMonitor(CONFIG, on_fault=fleet.register_fault)
    return MonitorWindow(source, monitor, CONFIG, fleet)


class Harness:
    """Roda a janela com um relógio falso, sem esperar o tempo real passar."""

    def __init__(self, data_folder) -> None:
        self._now = [0.0]
        self.source = SimulatedSource(CONFIG.acquisition, seed=7, clock=lambda: self._now[0])
        self.window = create_window(self.source, data_folder)
        self.window._timer.stop()
        self.tray = TrayMonitor(self.window)
        self.popup = self.tray._popup
        self.icon = self.tray._tray

    def advance(self, seconds: float) -> None:
        for _ in range(int(seconds / FRAME_SECONDS)):
            self._now[0] += FRAME_SECONDS
            self.window.refresh()

    def calibrate(self) -> None:
        self.window._calibrate_button.click()
        self.advance(23.0)  # os 20 s da calibração, com folga para encher a primeira janela
        assert self.window.status.state is MachineState.NORMAL

    def lose_sensor(self) -> None:
        self.window._last_sample_at -= 10.0
        self.window.refresh()

    def trigger_fault(self) -> None:
        self.source.speed = 2
        self.advance(4.0)
        assert self.window.status.state is MachineState.BEARING_FAULT


@pytest.fixture(scope="module")
def application():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def harness(application, tmp_path):
    harness = Harness(tmp_path)
    yield harness
    harness.window.close()


def test_fault_shows_alert_while_hidden_and_recovery_closes_it(harness):
    harness.calibrate()
    assert not harness.popup.isVisible()

    harness.trigger_fault()
    assert harness.popup.isVisible()
    assert harness.popup.title == FAULT_ALERT.title

    harness.source.speed = 1
    harness.advance(4.0)
    assert not harness.popup.isVisible()


def test_no_alert_while_the_window_is_in_front(harness, monkeypatch):
    harness.window.show()
    monkeypatch.setattr(harness.window, "isActiveWindow", lambda: True)
    harness.calibrate()

    harness.trigger_fault()

    assert not harness.popup.isVisible()


def test_alert_appears_when_the_window_is_behind_other_programs(harness, monkeypatch):
    harness.window.show()
    monkeypatch.setattr(harness.window, "isActiveWindow", lambda: False)
    harness.calibrate()

    harness.trigger_fault()

    assert harness.popup.isVisible()


def test_minimizing_during_a_fault_shows_the_alert(harness, application, monkeypatch):
    harness.window.show()
    monkeypatch.setattr(harness.window, "isActiveWindow", lambda: True)
    harness.calibrate()
    harness.trigger_fault()
    assert not harness.popup.isVisible()

    harness.window.showMinimized()
    application.processEvents()

    assert harness.popup.isVisible()


def test_dismissed_alert_only_returns_after_the_condition_repeats(harness):
    harness.calibrate()
    harness.trigger_fault()

    harness.popup.dismissed.emit()
    harness.advance(2.0)
    assert not harness.popup.isVisible()

    harness.source.speed = 1
    harness.advance(4.0)
    harness.trigger_fault()
    assert harness.popup.isVisible()


def test_opening_from_the_alert_closes_it_and_shows_the_window(harness):
    harness.calibrate()
    harness.trigger_fault()

    harness.popup.open_requested.emit()

    assert harness.window.isVisible()
    assert not harness.popup.isVisible()


def test_lost_sensor_raises_an_alert_even_while_calibrated(harness):
    harness.calibrate()

    harness.lose_sensor()

    assert harness.popup.isVisible()
    assert harness.popup.title == NO_DATA_ALERT.title
    assert "SEM DADOS DO SENSOR" in harness.icon.toolTip()


def test_minimizing_without_calibration_warns_that_alerts_are_off(harness, application):
    harness.window.show()
    assert not harness.popup.isVisible()

    harness.window.showMinimized()
    application.processEvents()

    assert harness.popup.isVisible()
    assert harness.popup.title == UNCALIBRATED_ALERT.title


def popup_caption(harness) -> str:
    return harness.popup.findChild(QLabel, "alertCaption").text()


def test_alert_names_the_machine_the_customer_and_the_country(harness):
    harness.calibrate()
    harness.trigger_fault()

    customer = harness.window.linked_customer
    caption = popup_caption(harness)
    for expected in (customer.machine_type, customer.name, customer.country, "MODO SIMULADO"):
        assert expected in caption


def test_alert_follows_the_customer_linked_to_the_sensor(harness):
    other_customer = CONFIG.customers[-1]
    harness.window._link_sensor(other_customer)
    assert other_customer.name in harness.icon.toolTip()

    harness.calibrate()
    harness.trigger_fault()

    assert other_customer.name in popup_caption(harness)


def test_popup_height_follows_the_text_of_each_alert(harness):
    harness.popup.show_alert(FAULT_ALERT, "legenda")
    short_height = harness.popup.height()

    harness.popup.show_alert(UNCALIBRATED_ALERT, "legenda")
    assert harness.popup.height() > short_height

    harness.popup.show_alert(FAULT_ALERT, "legenda")
    assert harness.popup.height() == short_height


def test_alert_rules_ignore_normal_operation_and_a_stopped_machine():
    for state in (MachineState.NORMAL, MachineState.STOPPED, MachineState.CALIBRATING):
        assert current_alert(MonitorStatus(state, receiving_data=True), window_hidden=True) is None


def test_uncalibrated_warning_only_applies_to_a_hidden_window():
    status = MonitorStatus(MachineState.UNCALIBRATED, receiving_data=True)

    assert current_alert(status, window_hidden=False) is None
    assert current_alert(status, window_hidden=True) is UNCALIBRATED_ALERT


def test_tooltip_follows_the_status_and_names_the_simulated_mode(harness):
    assert "AGUARDANDO CALIBRAÇÃO" in harness.icon.toolTip()
    assert "MODO SIMULADO" in harness.icon.toolTip()

    harness.calibrate()
    assert "ROLAMENTO NORMAL" in harness.icon.toolTip()

    harness.trigger_fault()
    assert "ROLAMENTO DANIFICADO" in harness.icon.toolTip()


def test_minimizing_hides_the_window_and_opening_restores_it_maximized(harness, application):
    harness.window.showMaximized()

    harness.window.showMinimized()
    application.processEvents()
    assert not harness.window.isVisible()

    harness.tray.open_window()
    assert harness.window.isVisible()
    assert harness.window.isMaximized()
    assert not harness.window.isMinimized()


def test_clicking_the_icon_opens_the_window(harness):
    harness.icon.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)

    assert harness.window.isVisible()


def test_tray_menu_changes_the_speed_and_keeps_the_window_selector_in_sync(harness):
    simulation_menu = next(action.menu() for action in harness.tray._menu.actions() if action.menu())
    speed_2 = next(action for action in simulation_menu.actions() if action.text() == "Velocidade 2")

    speed_2.trigger()

    assert harness.source.speed == 2
    assert harness.window._speed_selector.currentData() == 2

    harness.window.select_simulated_speed(1)
    simulation_menu.aboutToShow.emit()
    assert not speed_2.isChecked()


def test_analysis_continues_while_hidden_and_drawing_resumes_when_shown(harness):
    harness.advance(3.0)
    assert len(harness.window._rms_history_mg) > 0
    assert harness.window._trend_curve.getData()[0] is None

    harness.window.show()
    harness.advance(1.0)
    assert harness.window._trend_curve.getData()[0] is not None


def test_closing_the_window_removes_the_icon_and_the_alert(harness):
    harness.calibrate()
    harness.trigger_fault()
    assert harness.popup.isVisible()

    harness.window.close()

    assert not harness.popup.isVisible()
    assert not harness.icon.isVisible()


def test_tray_survives_garbage_collection_without_a_python_reference(application, tmp_path):
    window = create_window(SimulatedSource(CONFIG.acquisition, seed=7), tmp_path)
    window._timer.stop()
    TrayMonitor(window)
    gc.collect()

    window.show()
    window.showMinimized()
    application.processEvents()

    assert not window.isVisible()
    window.close()
