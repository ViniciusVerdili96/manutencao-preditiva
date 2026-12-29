"""Aba "Clientes": uma lista com a aba de cada cliente e os dados do cliente selecionado."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .customers import Customer
from .fleet import Fleet
from .icons import IconShape, draw_status_shape
from .sensor_card import SensorParameters, SensorReadout
from .site_time import (
    describe_difference,
    format_clock,
    format_date_time,
    format_weekday_and_date,
    format_zone,
    format_zone_name,
)
from .theme import INK_PRIMARY, STATUS_CRITICAL, STATUS_GOOD, STATUS_GOOD_QUIET

NO_FAULT_TEXT = "Nenhum erro registrado"
NORMAL_CONDITION = ("✔  OPERAÇÃO NORMAL", STATUS_GOOD_QUIET, INK_PRIMARY)
CUSTOMER_LIST_WIDTH_PX = 196
ROW_HEIGHT_PX = 44
REGION_HEIGHT_PX = 26
ROW_ICON_SIZE_PX = 12


def create_card(title: str, header_widget: QWidget | None = None) -> tuple[QFrame, QVBoxLayout]:
    header = QHBoxLayout()
    header.addWidget(QLabel(title, objectName="cardTitle"))
    header.addStretch()
    if header_widget:
        header.addWidget(header_widget)

    card = QFrame(objectName="card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 10, 16, 12)
    layout.setSpacing(2)
    layout.addLayout(header)
    return card, layout


def create_selectable_label(object_name: str) -> QLabel:
    """O telefone e o e-mail podem ser selecionados e copiados com o mouse."""
    label = QLabel(objectName=object_name)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class CustomerRow(QWidget):
    """A aba de um cliente na lista: a condição dele, o nome, o país e se está com o sensor."""

    def __init__(self, customer: Customer) -> None:
        super().__init__()
        self._country = customer.country
        self._icon = QLabel()
        self._detail = QLabel(objectName="rowDetail")

        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(QLabel(customer.name, objectName="rowName"))
        text.addWidget(self._detail)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 5, 8, 5)
        layout.setSpacing(9)
        layout.addWidget(self._icon)
        layout.addLayout(text, stretch=1)
        self.show_state(linked=False, alarm=False)

    def show_state(self, linked: bool, alarm: bool) -> None:
        shape, color = (IconShape.TRIANGLE, STATUS_CRITICAL) if alarm else (IconShape.CIRCLE, STATUS_GOOD)
        self._icon.setPixmap(draw_status_shape(shape, color, ROW_ICON_SIZE_PX))
        self._detail.setText(f"{self._country} · sensor" if linked else self._country)


class ClientsPanel(QWidget):
    link_requested = Signal(object)
    clear_requested = Signal(object)
    simulation_requested = Signal(object)
    simulation_stop_requested = Signal()

    def __init__(self, fleet: Fleet, simulation_enabled: bool) -> None:
        """No modo simulado, cada cliente pode simular uma falha. Com o sensor real, pode recebê-lo."""
        super().__init__()
        self._fleet = fleet
        self._simulation_enabled = simulation_enabled
        self._simulation_active = False
        self._selected = fleet.linked
        self._alarm = False
        self._linked_condition = NORMAL_CONDITION
        self._rows: dict[str, CustomerRow] = {}
        self._items: dict[str, QListWidgetItem] = {}

        details = QGridLayout()
        details.setSpacing(10)
        details.addLayout(self._build_condition_strip(), 0, 0, 1, 2)
        details.addWidget(self._build_customer_card(), 1, 0)
        details.addWidget(self._build_location_card(), 1, 1)
        details.addWidget(self._build_sensor_card(), 2, 0, 1, 2)
        details.addWidget(self._build_record_card(), 3, 0, 1, 2)
        details.setRowStretch(1, 3)
        details.setRowStretch(3, 2)
        details.setColumnStretch(0, 1)
        details.setColumnStretch(1, 1)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self._build_customer_list())
        layout.addLayout(details, stretch=1)

        self._refresh_rows()
        self._list.setCurrentItem(self._items[self._selected.id])
        self._show_selected()

    @property
    def selected_customer(self) -> Customer:
        return self._selected

    @property
    def first_error_text(self) -> str:
        return self._first_error.text()

    @property
    def sensor_parameters(self) -> SensorParameters:
        return self._sensor_parameters

    @property
    def sensor_card(self) -> QFrame:
        return self._sensor_card

    def show_sensor_readout(self, readout: SensorReadout) -> None:
        self._sensor_parameters.show_readout(readout)

    def select_customer(self, customer: Customer) -> None:
        self._list.setCurrentItem(self._items[customer.id])

    def show_linked_customer(self) -> None:
        """Atualiza a tela depois de o sensor mudar de cliente."""
        self._refresh_rows()
        self._show_sensor_link()

    def show_linked_condition(self, title: str, background: str, foreground: str) -> None:
        self._linked_condition = (title, background, foreground)
        self._show_sensor_link()

    def show_alarm(self, active: bool) -> None:
        self._alarm = active
        self._refresh_rows()
        self.refresh_record()

    def show_simulation(self, active: bool) -> None:
        self._simulation_active = active
        self._show_sensor_link()

    def update_clock(self, now: datetime) -> None:
        site_now = now.astimezone(ZoneInfo(self._selected.timezone))
        local_now = now.astimezone()
        self._site_clock.setText(format_clock(site_now))
        self._site_date.setText(f"{format_weekday_and_date(site_now)}  ·  {format_zone(site_now)}")
        difference = describe_difference(site_now.utcoffset(), local_now.utcoffset())
        self._difference.setText(f"{difference} ({format_clock(local_now)})")

    def refresh_record(self) -> None:
        fault_log = self._fleet.fault_log(self._selected)
        record = fault_log.record
        self._save_warning.setVisible(fault_log.save_failed)
        if record is None:
            self._first_error.setText(NO_FAULT_TEXT)
            self._first_error_local.clear()
            self._last_error.setText("—")
            self._last_error_local.clear()
            self._occurrences.setText("0")
            return

        self._first_error.setText(self._format_on_site(record.first_at))
        self._first_error_local.setText(self._format_for_operator(record.first_at))
        self._last_error.setText(self._format_on_site(record.last_at))
        self._last_error_local.setText(self._format_for_operator(record.last_at))
        self._occurrences.setText(str(record.occurrences))

    def _build_customer_list(self) -> QListWidget:
        self._list = QListWidget(objectName="customerList")
        self._list.setFixedWidth(CUSTOMER_LIST_WIDTH_PX)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        region = None
        for customer in self._fleet.customers:
            if customer.region != region:
                region = customer.region
                self._add_region_header(region)
            row = CustomerRow(customer)
            item = QListWidgetItem(self._list)
            item.setData(Qt.ItemDataRole.UserRole, customer.id)
            item.setSizeHint(QSize(row.sizeHint().width(), ROW_HEIGHT_PX))
            self._list.setItemWidget(item, row)
            self._rows[customer.id] = row
            self._items[customer.id] = item

        self._list.currentItemChanged.connect(self._on_item_selected)
        return self._list

    def _add_region_header(self, region: str) -> None:
        label = QLabel(region.upper(), objectName="regionLabel")
        item = QListWidgetItem(self._list)
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        # Altura fixa: aqui o estilo da janela ainda não se aplica, e a medida automática sairia menor.
        item.setSizeHint(QSize(label.sizeHint().width(), REGION_HEIGHT_PX))
        self._list.setItemWidget(item, label)

    def _build_condition_strip(self) -> QHBoxLayout:
        self._condition = QLabel(objectName="conditionChip")
        self._linked_chip = QLabel("SENSOR VINCULADO", objectName="neutralChip")
        self._link_button = QPushButton("Vincular sensor a este cliente")
        self._link_button.clicked.connect(lambda: self.link_requested.emit(self._selected))
        self._simulate_button = QPushButton()
        self._simulate_button.clicked.connect(self._on_simulate_clicked)

        strip = QHBoxLayout()
        strip.addWidget(self._condition)
        strip.addStretch()
        strip.addWidget(self._linked_chip, alignment=Qt.AlignmentFlag.AlignVCenter)
        strip.addWidget(self._link_button)
        strip.addWidget(self._simulate_button)
        return strip

    def _build_customer_card(self) -> QFrame:
        self._fictional_chip = QLabel("CADASTRO FICTÍCIO", objectName="neutralChip")
        card, layout = create_card("CLIENTE", self._fictional_chip)
        self._name = QLabel(objectName="heroValue")
        self._machine_type = QLabel(objectName="fieldValue")
        self._phone = create_selectable_label("fieldValue")
        self._email = create_selectable_label("fieldValue")

        layout.addWidget(self._name)
        layout.addStretch(1)
        layout.addWidget(QLabel("Tipo de máquina", objectName="fieldLabel"))
        layout.addWidget(self._machine_type)
        layout.addStretch(1)
        layout.addWidget(QLabel("Telefone", objectName="fieldLabel"))
        layout.addWidget(self._phone)
        layout.addStretch(1)
        layout.addWidget(QLabel("E-mail", objectName="fieldLabel"))
        layout.addWidget(self._email)
        return card

    def _build_location_card(self) -> QFrame:
        card, layout = create_card("PAÍS E FUSO HORÁRIO")
        self._country = QLabel(objectName="heroValue")
        self._site_clock = QLabel(objectName="clockValue")
        self._site_date = QLabel(objectName="fieldDetail")
        self._difference = QLabel(objectName="fieldDetail")

        layout.addWidget(self._country)
        layout.addStretch(1)
        layout.addWidget(QLabel("Agora no cliente", objectName="fieldLabel"))
        layout.addWidget(self._site_clock)
        layout.addWidget(self._site_date)
        layout.addWidget(self._difference)
        layout.addStretch(1)
        return card

    def _build_sensor_card(self) -> QFrame:
        # A etiqueta nunca deixa um dado simulado ser confundido com uma medição de verdade.
        source_chip = (
            QLabel("DADOS SIMULADOS", objectName="warningChip")
            if self._simulation_enabled
            else QLabel("SENSOR REAL", objectName="neutralChip")
        )
        self._sensor_card, layout = create_card("PARÂMETROS DO SENSOR", source_chip)
        self._sensor_parameters = SensorParameters()
        layout.addWidget(self._sensor_parameters)
        return self._sensor_card

    def _build_record_card(self) -> QFrame:
        clear_button = QPushButton("Limpar registro", objectName="ghostButton")
        clear_button.clicked.connect(lambda: self.clear_requested.emit(self._selected))
        card, layout = create_card("REGISTRO DE FALHAS", clear_button)

        self._first_error = QLabel(objectName="recordValue")
        self._first_error_local = QLabel(objectName="fieldDetail")
        self._last_error = QLabel(objectName="lastRecordValue")
        self._last_error_local = QLabel(objectName="fieldDetail")
        self._occurrences = QLabel(objectName="countValue")

        columns = QHBoxLayout()
        columns.setSpacing(16)
        for label, value, detail, stretch in (
            ("Primeiro erro", self._first_error, self._first_error_local, 4),
            ("Último erro", self._last_error, self._last_error_local, 3),
            ("Ocorrências", self._occurrences, None, 1),
        ):
            column = QVBoxLayout()
            column.setSpacing(2)
            column.addWidget(QLabel(label, objectName="fieldLabel"))
            column.addWidget(value)
            if detail:
                column.addWidget(detail)
            column.addStretch()
            columns.addLayout(column, stretch=stretch)
        layout.addLayout(columns, stretch=1)

        self._save_warning = QLabel(
            "⚠  Não foi possível salvar o registro em arquivo.", objectName="saveWarning"
        )
        layout.addWidget(self._save_warning)
        return card

    def _on_item_selected(self, item: QListWidgetItem | None) -> None:
        if item is not None:
            self._selected = self._fleet.customer(item.data(Qt.ItemDataRole.UserRole))
            self._show_selected()

    def _show_selected(self) -> None:
        customer = self._selected
        self._name.setText(customer.name)
        self._machine_type.setText(customer.machine_type)
        self._phone.setText(customer.phone)
        self._email.setText(customer.email)
        self._country.setText(customer.country)
        self._fictional_chip.setVisible(customer.fictional)
        self._show_sensor_link()
        self.refresh_record()
        self.update_clock(datetime.now(timezone.utc))

    def _on_simulate_clicked(self) -> None:
        if self._is_simulating_selected():
            self.simulation_stop_requested.emit()
        else:
            self.simulation_requested.emit(self._selected)

    def _is_simulating_selected(self) -> bool:
        return self._simulation_active and self._selected == self._fleet.linked

    def _show_sensor_link(self) -> None:
        is_linked = self._selected == self._fleet.linked
        self._linked_chip.setVisible(is_linked)
        self._sensor_card.setVisible(is_linked)
        self._link_button.setVisible(not is_linked and not self._simulation_enabled)
        self._simulate_button.setVisible(self._simulation_enabled)
        self._simulate_button.setText(
            "Encerrar simulação" if self._is_simulating_selected() else "Simular falha neste cliente"
        )

        # Só o cliente vinculado recebe leituras: os demais ficam sempre em operação normal.
        title, background, foreground = self._linked_condition if is_linked else NORMAL_CONDITION
        self._condition.setText(title)
        self._condition.setStyleSheet(f"background: {background}; color: {foreground};")

    def _refresh_rows(self) -> None:
        for customer in self._fleet.customers:
            is_linked = customer == self._fleet.linked
            self._rows[customer.id].show_state(is_linked, alarm=is_linked and self._alarm)

    def _format_on_site(self, moment: datetime) -> str:
        on_site = moment.astimezone(ZoneInfo(self._selected.timezone))
        return f"{format_date_time(on_site)} {format_zone_name(on_site)}"

    def _format_for_operator(self, moment: datetime) -> str:
        return f"{format_date_time(moment.astimezone())} no seu horário"
