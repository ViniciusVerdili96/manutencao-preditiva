"""Guarda em arquivo a vibração normal aprendida em um cliente, para valer ao abrir o programa de novo."""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from .diagnosis import Baseline
from .fault_log import parse_moment, utc_now, write_atomically

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SavedReference:
    baseline: Baseline
    learned_at: datetime


class ReferenceStore:
    def __init__(self, path: Path, clock: Callable[[], datetime] = utc_now) -> None:
        self._path = path
        self._clock = clock
        self._save_failed = False
        self._reference = self._load()

    @property
    def reference(self) -> SavedReference | None:
        return self._reference

    @property
    def save_failed(self) -> bool:
        return self._save_failed

    def save(self, baseline: Baseline) -> None:
        self._reference = SavedReference(baseline, self._clock())
        contents = json.dumps(
            {
                "learned_at": self._reference.learned_at.isoformat(),
                "rms_g": baseline.rms_g,
                "rms_limit_g": baseline.rms_limit_g,
                "stopped_rms_g": baseline.stopped_rms_g,
                "dominant_hz": baseline.dominant_hz,
                "spectral_distance_limit": baseline.spectral_distance_limit,
                "spectrum_g": baseline.spectrum_g.tolist(),
            },
            indent=2,
        )
        try:
            write_atomically(self._path, contents)
            self._save_failed = False
        except OSError:
            logger.exception("Não foi possível gravar a referência em %s", self._path)
            self._save_failed = True

    def _load(self) -> SavedReference | None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            spectrum_g = np.array(data["spectrum_g"], dtype=float)
            if spectrum_g.ndim != 1:
                raise ValueError("O espectro precisa ser uma lista de números")
            return SavedReference(
                baseline=Baseline(
                    rms_g=float(data["rms_g"]),
                    rms_limit_g=float(data["rms_limit_g"]),
                    stopped_rms_g=float(data["stopped_rms_g"]),
                    dominant_hz=float(data["dominant_hz"]),
                    spectrum_g=spectrum_g,
                    spectral_distance_limit=float(data["spectral_distance_limit"]),
                ),
                learned_at=parse_moment(data["learned_at"]),
            )
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("Referência ilegível em %s: será preciso calibrar de novo", self._path)
            return None
