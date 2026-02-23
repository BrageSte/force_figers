"""CSV session logger — one file per detected session."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

LOG_DIR = Path(__file__).parent / "logs"


class SessionLogger:
    """Writes per-sample CSV rows for the duration of a session."""

    def __init__(self):
        self._file = None
        self._path: Path | None = None

    @property
    def is_open(self) -> bool:
        return self._file is not None

    def start(self) -> Path:
        """Open a new CSV file for this session. Returns the file path."""
        self.stop()
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._path = LOG_DIR / f"session_{ts}.csv"
        self._file = open(self._path, "w", newline="")
        self._file.write("ms,kg1,kg2,kg3,kg4,total\n")
        return self._path

    def write(self, ms: int, kg: list[float], total: float) -> None:
        """Append one sample row."""
        if self._file is None:
            return
        row = f"{ms},{kg[0]:.3f},{kg[1]:.3f},{kg[2]:.3f},{kg[3]:.3f},{total:.3f}\n"
        self._file.write(row)

    def stop(self) -> None:
        """Flush and close the current file (safe to call if not open)."""
        if self._file is not None:
            try:
                self._file.flush()
                self._file.close()
            except Exception:
                pass
            self._file = None
