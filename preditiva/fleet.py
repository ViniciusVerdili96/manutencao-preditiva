"""Os clientes cadastrados e a qual deles o sensor está vinculado.

Só o cliente vinculado recebe as leituras do sensor. Cada cliente tem seu próprio registro de
falhas e sua própria referência, e tudo fica gravado em arquivo para continuar valendo ao abrir
o programa de novo.
"""

import json
import logging
from collections.abc import Sequence
from pathlib import Path

from .customers import Customer
from .diagnosis import Baseline
from .fault_log import FaultLog
from .reference_store import ReferenceStore

logger = logging.getLogger(__name__)


class Fleet:
    def __init__(self, customers: Sequence[Customer], data_dir: Path) -> None:
        self._customers = {customer.id: customer for customer in customers}
        self._fault_logs = {
            customer.id: FaultLog(data_dir / f"fault_log_{customer.id}.json")
            for customer in customers
        }
        self._reference_stores = {
            customer.id: ReferenceStore(data_dir / f"reference_{customer.id}.json")
            for customer in customers
        }
        self._link_path = data_dir / "sensor_link.json"
        self._linked = self._load_link() or customers[0]

    @property
    def customers(self) -> tuple[Customer, ...]:
        return tuple(self._customers.values())

    @property
    def linked(self) -> Customer:
        return self._linked

    def customer(self, customer_id: str) -> Customer:
        return self._customers[customer_id]

    def fault_log(self, customer: Customer) -> FaultLog:
        return self._fault_logs[customer.id]

    def reference_store(self, customer: Customer) -> ReferenceStore:
        return self._reference_stores[customer.id]

    def link_sensor(self, customer: Customer) -> None:
        self._linked = customer
        try:
            self._link_path.parent.mkdir(parents=True, exist_ok=True)
            self._link_path.write_text(json.dumps({"customer_id": customer.id}), encoding="utf-8")
        except OSError:
            logger.exception("Não foi possível gravar o vínculo do sensor em %s", self._link_path)

    def register_fault(self) -> None:
        self.fault_log(self._linked).register_fault()

    def save_reference(self, baseline: Baseline) -> None:
        self.reference_store(self._linked).save(baseline)

    def _load_link(self) -> Customer | None:
        try:
            customer_id = json.loads(self._link_path.read_text(encoding="utf-8"))["customer_id"]
            return self._customers[customer_id]
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("Vínculo do sensor ilegível em %s: usando o cliente padrão", self._link_path)
            return None
