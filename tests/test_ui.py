import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime, timezone

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QLabel

from preditiva.__main__ import create_monitor, data_dir
from preditiva.clients_panel import ClientsPanel
from preditiva.config import AppConfig
from preditiva.diagnosis import MachineState
from preditiva.fleet import Fleet
from preditiva.monitor import VibrationMonitor
from preditiva.sensor_card import CheckState, SampleRateMeter
from preditiva.sources import FLASHING_LABEL, SimulatedSource
from preditiva.ui import (
    MonitorWindow,
    StableAxisLimit,
    format_number,
    format_signed,
    format_thousands,
)

CONFIG = AppConfig()
CALIBRATION_SECONDS = 23.0  # os 20 s da calibração, com folga para encher a primeira janela
BY_ID = {customer.id: customer for customer in CONFIG.customers}
MAHATIMA = BY_ID["mahatima"]
ANA = BY_ID["ana-souza"]
FRAME_SECONDS = 0.1


class Harness:
    """Roda a janela com um relógio falso, sem esperar o tempo real passar."""

    def __init__(self, data_folder) -> None:
        self._now = [0.0]
        self.source = SimulatedSource(CONFIG.acquisition, seed=7, clock=lambda: self._now[0])
        self.fleet = Fleet(CONFIG.customers, data_folder)
        self.monitor = VibrationMonitor(CONFIG, on_fault=self.fleet.register_fault)
        self.window = MonitorWindow(self.source, self.monitor, CONFIG, self.fleet)
        self.tabs = self.window._tabs
        self.clients = self.window._clients_panel

    def advance(self, seconds: float) -> None:
        for _ in range(int(seconds / FRAME_SECONDS)):
            self._now[0] += FRAME_SECONDS
            self.window.refresh()

    def calibrate(self) -> None:
        self.window._calibrate_button.click()
        self.advance(CALIBRATION_SECONDS)

    def run_at_speed(self, speed: int, seconds: float = 4.0) -> None:
        self.source.speed = speed
        self.advance(seconds)

    def texts_in_clients_tab(self) -> list[str]:
        return [label.text() for label in self.clients.findChildren(QLabel)]


@pytest.fixture(scope="module")
def application():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def data_folder(tmp_path):
    return tmp_path


@pytest.fixture
def harness(application, data_folder):
    harness = Harness(data_folder)
    yield harness
    harness.window.close()


def test_full_demonstration_flow(harness):
    assert "AGUARDANDO CALIBRAÇÃO" in harness.window.banner_title

    harness.window._calibrate_button.click()
    harness.advance(1.0)
    assert "CALIBRANDO" in harness.window.banner_title
    assert not harness.window._calibrate_button.isEnabled()

    harness.advance(CALIBRATION_SECONDS)
    assert "ROLAMENTO NORMAL" in harness.window.banner_title
    assert harness.window._calibrate_button.isEnabled()

    harness.source.speed = 2
    harness.advance(4.0)
    assert "ROLAMENTO DANIFICADO" in harness.window.banner_title

    harness.source.speed = 1
    harness.advance(4.0)
    assert "ROLAMENTO NORMAL" in harness.window.banner_title

    harness.source.speed = 0
    harness.advance(4.0)
    assert "MÁQUINA PARADA" in harness.window.banner_title


def test_simulation_selector_changes_the_simulated_speed(harness):
    selector = harness.window.findChild(QComboBox)

    selector.setCurrentIndex(selector.findData(2))

    assert harness.source.speed == 2


def test_alert_opens_the_clients_tab_marks_it_and_points_the_globe_at_the_customer(harness):
    clients_index = harness.tabs.indexOf(harness.clients)
    harness.calibrate()
    assert harness.tabs.currentWidget() is not harness.clients
    assert harness.tabs.tabIcon(clients_index).isNull()
    assert not harness.window._globe.camera.focused

    harness.run_at_speed(2)
    assert harness.tabs.currentWidget() is harness.clients
    assert not harness.tabs.tabIcon(clients_index).isNull()
    assert harness.window._globe.camera.focused

    harness.run_at_speed(1)
    assert harness.tabs.tabIcon(clients_index).isNull()
    assert not harness.window._globe.camera.focused


def test_going_back_to_the_charts_is_only_interrupted_by_a_new_alert(harness):
    harness.calibrate()
    harness.run_at_speed(2)

    harness.tabs.setCurrentIndex(0)
    harness.advance(3.0)
    assert harness.tabs.currentIndex() == 0

    harness.run_at_speed(1)
    harness.run_at_speed(2)
    assert harness.tabs.currentWidget() is harness.clients


def test_charts_are_up_to_date_when_going_back_to_their_tab(harness):
    harness.window.show()
    harness.calibrate()
    harness.run_at_speed(2)
    assert harness.tabs.currentWidget() is harness.clients

    samples_while_away = len(harness.window._rms_history_mg)
    harness.advance(2.0)
    assert len(harness.window._rms_history_mg) > samples_while_away
    points_drawn = len(harness.window._trend_curve.getData()[1])

    harness.tabs.setCurrentIndex(0)
    harness.advance(0.5)

    assert len(harness.window._trend_curve.getData()[1]) > points_drawn


@pytest.mark.parametrize("customer", CONFIG.customers, ids=lambda customer: customer.id)
def test_each_customer_tab_shows_its_own_information(harness, customer):
    harness.clients.select_customer(customer)

    texts = harness.texts_in_clients_tab()
    for expected in (
        customer.name,
        customer.machine_type,
        customer.country,
        customer.phone,
        customer.email,
    ):
        assert expected in texts
    assert any("UTC" in text for text in texts)
    assert any("seu horário" in text or "Mesmo horário" in text for text in texts)


def test_clock_follows_the_time_zone_of_the_selected_customer(harness):
    moment = datetime(2026, 11, 1, 20, 0, 5, tzinfo=timezone.utc)

    harness.clients.select_customer(MAHATIMA)
    harness.clients.update_clock(moment)
    assert harness.clients._site_clock.text() == "01:30:05"
    assert "seg, 02/11/2026" in harness.clients._site_date.text()

    harness.clients.select_customer(BY_ID["emma-walker"])
    harness.clients.update_clock(moment)
    assert harness.clients._site_clock.text() == "09:00:05"


def test_only_the_linked_customer_changes_condition_during_the_alert(harness):
    harness.calibrate()
    harness.run_at_speed(2)

    assert harness.clients.selected_customer == MAHATIMA
    assert "ROLAMENTO DANIFICADO" in harness.clients._condition.text()

    harness.clients.select_customer(ANA)
    assert "OPERAÇÃO NORMAL" in harness.clients._condition.text()
    assert "Nenhum erro" in harness.clients.first_error_text


def test_alert_selects_the_linked_customer_even_if_another_one_was_open(harness):
    harness.calibrate()
    harness.clients.select_customer(ANA)

    harness.run_at_speed(2)

    assert harness.clients.selected_customer == MAHATIMA


def test_fleet_summary_counts_the_customer_in_alert(harness):
    assert "13 clientes" in harness.window._fleet_summary.text()
    assert "13 normais" in harness.window._fleet_summary.text()

    harness.calibrate()
    harness.run_at_speed(2)
    assert "12 normais" in harness.window._fleet_summary.text()
    assert "1 em alerta" in harness.window._fleet_summary.text()

    harness.run_at_speed(1)
    assert "13 normais" in harness.window._fleet_summary.text()


class RealSensorStub:
    """Imita a fonte do sensor real: a interface a trata diferente do simulador."""

    def __init__(self) -> None:
        self.error: str | None = "ESP32 não conectado."
        self.status_label = "ESP32 DESCONECTADO"
        self.connected_port: str | None = None
        self.samples = np.empty((0, 3))

    def read(self) -> np.ndarray:
        samples, self.samples = self.samples, np.empty((0, 3))
        return samples

    def answer_without_sensor(self) -> None:
        self.connected_port = "COM4"
        self.status_label = "ESP32 CONECTADO · COM4"
        self.error = "MPU-6050 nao responde"

    def stream(self, source: SimulatedSource, speed: int, seconds: float) -> None:
        self.connected_port = "COM4"
        self.status_label = "ESP32 CONECTADO · COM4"
        self.error = None
        source.speed = speed
        self.samples = source.generate(int(seconds * CONFIG.acquisition.sample_rate_hz))


@pytest.fixture
def real_sensor(application, tmp_path):
    """A janela como no modo real, com a referência gravada em arquivo, como em `main`."""
    stub = RealSensorStub()
    fleet = Fleet(CONFIG.customers, tmp_path)
    window = MonitorWindow(stub, create_monitor(CONFIG, fleet, simulated=False), CONFIG, fleet)
    window._timer.stop()
    window._readout_timer.stop()
    generator = SimulatedSource(CONFIG.acquisition, seed=7)

    def stream(speed: int = 1, seconds: float = 2.0) -> None:
        stub.stream(generator, speed, seconds)
        window.refresh()
        window._update_sensor_parameters()

    yield stub, window, fleet, stream
    window.close()


def test_sensor_card_shows_each_step_on_the_way_to_the_first_reading(real_sensor):
    stub, window, _, stream = real_sensor
    parameters = window._clients_panel.sensor_parameters

    window._update_sensor_parameters()
    assert parameters.board.text == "Não conectado"
    assert parameters.board.state is CheckState.PROBLEM
    assert parameters.sensor.text == "Aguardando o ESP32"
    assert parameters.data_rate.text == "Nenhuma"
    assert parameters.reference.text == "Falta calibrar"
    assert parameters.rms.value == "—"

    stub.status_label = FLASHING_LABEL
    window._update_sensor_parameters()
    assert parameters.board.text == "Gravando firmware"
    assert parameters.board.state is CheckState.WAITING

    stub.answer_without_sensor()
    window.refresh()
    window._update_sensor_parameters()
    assert parameters.board.text == "Conectado · COM4"
    assert parameters.board.state is CheckState.DONE
    assert parameters.sensor.text == "Sem resposta"
    assert parameters.sensor.state is CheckState.PROBLEM
    assert parameters.rms.value == "—"

    stream()
    assert parameters.sensor.text == "Respondendo"
    assert parameters.sensor.state is CheckState.DONE
    assert parameters.rms.value.endswith(" mg")
    assert parameters.rms.caption == "Sem referência"
    assert parameters.frequency.value.endswith(" Hz")
    assert parameters.spectrum_change.value == "—"


def test_sensor_card_shows_gravity_so_a_sensor_at_rest_can_be_checked(real_sensor):
    _, window, _, stream = real_sensor

    stream()

    gravity = window._clients_panel.sensor_parameters.gravity
    assert gravity.value == "1,00 g"
    assert "Z +1,00" in gravity.caption


def test_sensor_card_stops_showing_values_when_the_readings_stop(real_sensor):
    stub, window, _, stream = real_sensor
    stream()
    assert window._clients_panel.sensor_parameters.rms.value != "—"

    stub.answer_without_sensor()
    window.refresh()
    window._update_sensor_parameters()

    parameters = window._clients_panel.sensor_parameters
    assert parameters.rms.value == "—"
    assert parameters.gravity.value == "—"
    assert parameters.data_rate.text == "Nenhuma"


def test_calibrate_button_only_works_while_readings_arrive(real_sensor):
    stub, window, _, stream = real_sensor
    assert not window._calibrate_button.isEnabled()

    stream()
    assert window._calibrate_button.isEnabled()

    stub.answer_without_sensor()
    window.refresh()
    assert not window._calibrate_button.isEnabled()


def test_calibration_is_saved_in_the_linked_customer_and_shown_with_its_limits(real_sensor):
    _, window, fleet, stream = real_sensor
    parameters = window._clients_panel.sensor_parameters
    stream()
    window._calibrate_button.click()

    stream(seconds=4.0)
    assert parameters.reference.text.startswith("Calibrando")
    assert parameters.reference.state is CheckState.WAITING

    stream(seconds=CALIBRATION_SECONDS)
    assert window.status.state is MachineState.NORMAL
    assert parameters.reference.text.startswith("Salva em")
    assert parameters.reference.state is CheckState.DONE
    assert parameters.rms.caption.startswith("Limite")
    assert parameters.frequency.caption.startswith("Referência")
    assert parameters.spectrum_change.value.endswith(" %")
    assert fleet.reference_store(MAHATIMA).reference is not None
    assert fleet.reference_store(ANA).reference is None


def test_window_reopens_with_the_saved_reference_and_detects_the_fault(real_sensor, tmp_path):
    _, window, _, stream = real_sensor
    stream()
    window._calibrate_button.click()
    stream(seconds=CALIBRATION_SECONDS)
    window.close()

    stub = RealSensorStub()
    fleet = Fleet(CONFIG.customers, tmp_path)
    reopened = MonitorWindow(stub, create_monitor(CONFIG, fleet, simulated=False), CONFIG, fleet)
    reopened._timer.stop()
    reopened._readout_timer.stop()
    assert reopened.status.state is MachineState.NORMAL
    assert not reopened.status.receiving_data
    assert "SEM DADOS" in reopened.banner_title

    stub.stream(SimulatedSource(CONFIG.acquisition, seed=9), speed=2, seconds=4.0)
    reopened.refresh()

    assert reopened.status.state is MachineState.BEARING_FAULT
    assert fleet.fault_log(MAHATIMA).record.occurrences == 1
    reopened.close()


def test_linking_loads_the_reference_of_the_new_customer_and_keeps_the_previous_one(real_sensor):
    _, window, fleet, stream = real_sensor
    stream()
    window._calibrate_button.click()
    stream(seconds=CALIBRATION_SECONDS)
    mahatima_reference = fleet.reference_store(MAHATIMA).reference

    window._link_sensor(ANA)
    assert window._monitor.baseline is None
    assert window._clients_panel.sensor_parameters.reference.text == "Falta calibrar"

    window._link_sensor(MAHATIMA)
    assert window._monitor.baseline is mahatima_reference.baseline
    assert window.status.state is MachineState.NORMAL


def test_failure_to_save_the_reference_is_shown(real_sensor, tmp_path, monkeypatch):
    _, window, fleet, stream = real_sensor
    store = fleet.reference_store(MAHATIMA)
    stream()
    window._calibrate_button.click()
    blocked_folder = tmp_path / "ocupado"
    blocked_folder.write_text("um arquivo no lugar da pasta", encoding="utf-8")
    monkeypatch.setattr(store, "_path", blocked_folder / "reference.json")

    stream(seconds=CALIBRATION_SECONDS)

    parameters = window._clients_panel.sensor_parameters
    assert parameters.reference.text == "Não foi salva"
    assert parameters.reference.state is CheckState.PROBLEM


def test_sensor_card_is_labeled_and_only_appears_on_the_linked_customer(harness, real_sensor):
    def chips(panel) -> list[str]:
        return [label.text() for label in panel.sensor_card.findChildren(QLabel)]

    assert "DADOS SIMULADOS" in chips(harness.clients)
    assert "SENSOR REAL" not in chips(harness.clients)
    assert "SENSOR REAL" in chips(real_sensor[1]._clients_panel)
    assert harness.clients.sensor_card.isVisibleTo(harness.clients)

    harness.clients.select_customer(ANA)
    assert not harness.clients.sensor_card.isVisibleTo(harness.clients)

    harness.clients.select_customer(MAHATIMA)
    assert harness.clients.sensor_card.isVisibleTo(harness.clients)


def test_simulated_values_never_look_like_they_came_from_the_board(harness):
    parameters = harness.clients.sensor_parameters
    harness.calibrate()
    harness.window._update_sensor_parameters()

    assert parameters.board.text == "Não usado"
    assert parameters.sensor.text == "Não usado"
    assert parameters.reference.text == "Só nesta sessão"
    assert parameters.rms.value.endswith(" mg")


def test_simulated_calibration_is_not_kept_after_closing(application, tmp_path):
    fleet = Fleet(CONFIG.customers, tmp_path)
    monitor = create_monitor(CONFIG, fleet, simulated=True)
    source = SimulatedSource(CONFIG.acquisition, seed=7)

    monitor.start_calibration()
    monitor.process(source.generate(int(CALIBRATION_SECONDS * CONFIG.acquisition.sample_rate_hz)))

    assert monitor.baseline is not None
    assert fleet.reference_store(MAHATIMA).reference is None
    assert not list(tmp_path.glob("reference_*"))


def test_rate_meter_measures_samples_per_second_in_whole_periods():
    now = [0.0]
    meter = SampleRateMeter(clock=lambda: now[0])
    assert meter.samples_per_s is None

    now[0] = 0.5
    meter.add(500)
    assert meter.samples_per_s is None

    now[0] = 1.0
    meter.add(500)
    assert meter.samples_per_s == pytest.approx(1000.0)

    now[0] = 2.0
    meter.add(300)
    assert meter.samples_per_s == pytest.approx(300.0)

    meter.restart()
    assert meter.samples_per_s is None


def test_low_sample_rate_is_reported_as_a_problem(real_sensor):
    _, window, _, stream = real_sensor
    stream()
    window._sample_rate._samples_per_s = 640.0
    window._update_sensor_parameters()

    data_rate = window._clients_panel.sensor_parameters.data_rate
    assert data_rate.text == "Só 640 por segundo"
    assert data_rate.state is CheckState.PROBLEM

    window._sample_rate._samples_per_s = 1001.0
    window._update_sensor_parameters()
    assert data_rate.text == "1.001 por segundo"
    assert data_rate.state is CheckState.DONE


def test_signed_and_thousands_formats_use_the_brazilian_style():
    assert format_signed(1.004) == "+1,00"
    assert format_signed(-0.5) == "−0,50"
    assert format_thousands(1000.4) == "1.000"


def test_real_sensor_window_waits_for_the_board_and_starts_when_data_arrives(application, tmp_path):
    source = RealSensorStub()
    fleet = Fleet(CONFIG.customers, tmp_path)
    window = MonitorWindow(source, VibrationMonitor(CONFIG), CONFIG, fleet)
    window._timer.stop()
    assert window.simulated_speed is None
    assert window.findChild(QComboBox) is None
    assert "SEM DADOS" in window.banner_title
    assert window._banner._hint.text() == "ESP32 não conectado."
    assert window._source_chip.text() == "ESP32 DESCONECTADO"
    assert not window.status.receiving_data

    source.error = None
    source.status_label = "ESP32 CONECTADO · COM5"
    source.samples = np.zeros((100, 3))
    window.refresh()

    assert "AGUARDANDO CALIBRAÇÃO" in window.banner_title
    assert window._source_chip.text() == "ESP32 CONECTADO · COM5"
    assert window.status.receiving_data

    source.error = "MPU-6050 nao responde"
    window.refresh()
    assert window._banner._hint.text() == "MPU-6050 nao responde"
    window.close()


def test_with_the_real_sensor_only_the_other_customers_can_receive_it(application, tmp_path):
    panel = ClientsPanel(Fleet(CONFIG.customers, tmp_path), simulation_enabled=False)
    assert not panel._link_button.isVisibleTo(panel)
    assert panel._linked_chip.isVisibleTo(panel)
    assert not panel._simulate_button.isVisibleTo(panel)

    panel.select_customer(ANA)
    assert panel._link_button.isVisibleTo(panel)
    assert not panel._linked_chip.isVisibleTo(panel)
    assert not panel._simulate_button.isVisibleTo(panel)


@pytest.mark.parametrize("customer", CONFIG.customers, ids=lambda customer: customer.id)
def test_every_customer_can_simulate_a_fault_without_calibrating_first(harness, customer):
    harness.clients.select_customer(customer)
    assert harness.clients._simulate_button.isVisibleTo(harness.clients)
    assert not harness.clients._link_button.isVisibleTo(harness.clients)

    harness.clients._simulate_button.click()
    harness.advance(3.0)

    assert harness.fleet.linked == customer
    assert harness.window.status.state is MachineState.BEARING_FAULT
    assert harness.clients.selected_customer == customer
    assert harness.fleet.fault_log(customer).record.occurrences == 1
    assert customer.phone in harness.window._banner._hint.text()
    assert harness.window._linked_place.text() == customer.place


def test_simulation_points_the_globe_at_the_customer_before_the_alert(harness):
    camera = harness.window._globe.camera
    harness.calibrate()
    assert not camera.focused

    harness.clients.select_customer(BY_ID["emma-walker"])
    harness.clients._simulate_button.click()

    assert camera.focused
    assert harness.window.status.state is MachineState.NORMAL
    for _ in range(200):
        camera.advance(0.033)
    assert camera.longitude_deg == pytest.approx(BY_ID["emma-walker"].longitude_deg, abs=0.1)


def test_moving_the_simulation_moves_the_alert_and_keeps_each_record(harness):
    harness.clients._simulate_button.click()
    harness.advance(3.0)
    first_record = harness.fleet.fault_log(MAHATIMA).record

    harness.clients.select_customer(ANA)
    assert harness.clients._simulate_button.text() == "Simular falha neste cliente"
    harness.clients._simulate_button.click()
    assert harness.window.status.state is not MachineState.BEARING_FAULT

    harness.advance(3.0)
    assert harness.window.status.state is MachineState.BEARING_FAULT
    assert harness.fleet.linked == ANA
    assert harness.fleet.fault_log(ANA).record.occurrences == 1
    assert harness.fleet.fault_log(MAHATIMA).record == first_record


def test_stopping_the_simulation_returns_to_normal_and_releases_the_globe(harness):
    camera = harness.window._globe.camera
    harness.clients._simulate_button.click()
    harness.advance(3.0)
    assert harness.clients._simulate_button.text() == "Encerrar simulação"

    harness.clients._simulate_button.click()
    assert harness.source.speed == 1
    assert harness.clients._simulate_button.text() == "Simular falha neste cliente"
    assert camera.focused

    harness.advance(4.0)
    assert harness.window.status.state is MachineState.NORMAL
    assert not camera.focused


def test_stopping_before_the_alert_also_releases_the_globe(harness):
    camera = harness.window._globe.camera
    harness.clients._simulate_button.click()
    assert camera.focused

    harness.window.stop_simulation()

    assert not camera.focused


def test_choosing_the_speed_in_the_top_bar_also_points_the_globe_at_the_customer(harness):
    camera = harness.window._globe.camera
    harness.calibrate()

    harness.window.select_simulated_speed(2)
    assert camera.focused
    assert harness.clients._simulate_button.text() == "Encerrar simulação"

    harness.window.select_simulated_speed(1)
    assert not camera.focused


def test_linking_the_sensor_moves_it_to_the_customer_and_requires_a_new_calibration(harness):
    harness.calibrate()
    harness.run_at_speed(2)
    assert harness.window._globe.camera.focused

    harness.source.speed = 1
    harness.window._link_sensor(ANA)

    assert harness.fleet.linked == ANA
    assert harness.monitor.baseline is None
    assert harness.window.status.state is MachineState.UNCALIBRATED
    assert not harness.window._globe.camera.focused
    assert harness.window._linked_machine.text() == ANA.machine_type
    assert harness.window._linked_place.text() == ANA.place
    assert len(harness.window._rms_history_mg) == 0


def test_faults_after_linking_are_recorded_for_the_new_customer(harness):
    harness.source.speed = 1
    harness.window._link_sensor(ANA)
    harness.calibrate()

    harness.run_at_speed(2)

    assert harness.fleet.fault_log(ANA).record.occurrences == 1
    assert harness.fleet.fault_log(MAHATIMA).record is None
    assert harness.clients.selected_customer == ANA
    assert ANA.phone in harness.window._banner._hint.text()


def test_linking_asks_for_confirmation_only_when_a_calibration_would_be_lost(harness, monkeypatch):
    questions = []

    def refuse(customer):
        questions.append(customer)
        return False

    monkeypatch.setattr(harness.window, "_ask_to_link_sensor", refuse)

    harness.clients.link_requested.emit(ANA)
    assert not questions
    assert harness.fleet.linked == ANA

    harness.calibrate()
    harness.clients.link_requested.emit(MAHATIMA)
    assert questions == [MAHATIMA]
    assert harness.fleet.linked == ANA
    assert harness.monitor.baseline is not None


def test_first_error_is_shown_after_the_alert_and_kept_after_a_restart(
    application, harness, data_folder
):
    assert "Nenhum erro" in harness.clients.first_error_text

    harness.calibrate()
    harness.run_at_speed(2)
    first_error = harness.clients.first_error_text
    assert "IST" in first_error
    assert harness.fleet.fault_log(MAHATIMA).record.occurrences == 1

    restarted = Harness(data_folder)
    assert restarted.clients.first_error_text == first_error
    restarted.window.close()


def test_first_error_does_not_change_with_new_alerts(harness):
    harness.calibrate()
    harness.run_at_speed(2)
    fault_log = harness.fleet.fault_log(MAHATIMA)
    first_moment = fault_log.record.first_at

    harness.run_at_speed(1)
    harness.run_at_speed(2)

    assert fault_log.record.first_at == first_moment
    assert fault_log.record.occurrences == 2


def test_clearing_the_record_needs_confirmation_and_only_affects_that_customer(harness, monkeypatch):
    fault_log = harness.fleet.fault_log(MAHATIMA)
    harness.calibrate()
    harness.run_at_speed(2)

    monkeypatch.setattr(harness.window, "_ask_to_clear_fault_log", lambda customer: False)
    harness.clients.clear_requested.emit(MAHATIMA)
    assert fault_log.record is not None

    monkeypatch.setattr(harness.window, "_ask_to_clear_fault_log", lambda customer: True)
    harness.clients.clear_requested.emit(MAHATIMA)
    assert fault_log.record is None
    assert "Nenhum erro" in harness.clients.first_error_text


def test_banner_shows_the_customer_contact_during_the_alert(harness):
    harness.calibrate()
    harness.run_at_speed(2)

    assert MAHATIMA.phone in harness.window._banner._hint.text()


def test_simulated_errors_are_kept_apart_from_the_real_sensor_record():
    assert data_dir(simulated=True) != data_dir(simulated=False)


def test_axis_limit_rises_immediately_and_never_goes_below_the_minimum():
    limit = StableAxisLimit(minimum=30.0, updates_to_shrink=3)

    assert limit.update(1.0) == 30.0
    assert limit.update(100.0) == 125.0


def test_axis_limit_holds_steady_for_small_variations():
    limit = StableAxisLimit(minimum=30.0, updates_to_shrink=3)
    limit.update(100.0)

    assert {limit.update(peak) for peak in (90.0, 95.0, 80.0, 99.0, 85.0)} == {125.0}


def test_axis_limit_only_shrinks_after_a_sustained_small_signal():
    limit = StableAxisLimit(minimum=30.0, updates_to_shrink=3)
    limit.update(100.0)

    assert limit.update(40.0) == 125.0
    assert limit.update(40.0) == 125.0
    assert limit.update(40.0) == 50.0


def test_format_number_uses_decimal_comma():
    assert format_number(12.34) == "12,3"
    assert format_number(7.6, 0) == "8"
