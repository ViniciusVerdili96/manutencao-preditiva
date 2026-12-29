"""Guarda em arquivo quando a falha apareceu pela primeira vez, mesmo com o programa fechado.

Os horários ficam em UTC, para valerem em qualquer fuso, e só são convertidos na hora de mostrar.
"""

import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_moment(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError(f"Horário sem fuso: {text}")
    return moment


def write_atomically(path: Path, contents: str) -> None:
    # Grava em um arquivo à parte e troca de uma vez: uma queda de energia não corrompe o que já existe.
    temporary_path = path.with_suffix(".tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path.write_text(contents, encoding="utf-8")
    os.replace(temporary_path, path)


@dataclass(frozen=True)
class FaultRecord:
    first_at: datetime
    last_at: datetime
    occurrences: int


class FaultLog:
    def __init__(self, path: Path, clock: Callable[[], datetime] = utc_now) -> None:
        self._path = path
        self._clock = clock
        self._save_failed = False
        self._record = self._load()

    @property
    def record(self) -> FaultRecord | None:
        return self._record

    @property
    def save_failed(self) -> bool:
        return self._save_failed

    def register_fault(self) -> None:
        now = self._clock()
        previous = self._record
        self._record = FaultRecord(
            first_at=previous.first_at if previous else now,
            last_at=now,
            occurrences=previous.occurrences + 1 if previous else 1,
        )
        self._save()

    def clear(self) -> None:
        self._record = None
        try:
            self._path.unlink(missing_ok=True)
            self._save_failed = False
        except OSError:
            logger.exception("Não foi possível apagar o registro de falhas em %s", self._path)
            self._save_failed = True

    def _load(self) -> FaultRecord | None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return FaultRecord(
                first_at=parse_moment(data["first_at"]),
                last_at=parse_moment(data["last_at"]),
                occurrences=int(data["occurrences"]),
            )
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("Registro de falhas ilegível em %s: será substituído", self._path)
            return None

    def _save(self) -> None:
        contents = json.dumps(
            {
                "first_at": self._record.first_at.isoformat(),
                "last_at": self._record.last_at.isoformat(),
                "occurrences": self._record.occurrences,
            },
            indent=2,
        )
        try:
            write_atomically(self._path, contents)
            self._save_failed = False
        except OSError:
            logger.exception("Não foi possível gravar o registro de falhas em %s", self._path)
            self._save_failed = True
