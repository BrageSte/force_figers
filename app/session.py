"""Session state machine with peak/stat tracking."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto


class State(Enum):
    IDLE = auto()
    ACTIVE = auto()


@dataclass
class SessionResult:
    start_ms: int = 0
    end_ms: int = 0
    duration_s: float = 0.0
    peak_total_kg: float = 0.0
    time_to_peak_s: float = 0.0
    peak_finger_kg: list[float] = field(default_factory=lambda: [0.0] * 4)
    peak_distribution_pct: list[float] = field(default_factory=lambda: [0.0] * 4)


START_THRESHOLD_KG = 1.00
STOP_THRESHOLD_KG = 0.50
STOP_HOLD_MS = 300


class SessionTracker:
    """Tracks session start/stop and peak statistics."""

    def __init__(self):
        self.state = State.IDLE
        self.result = SessionResult()
        self._start_ms: int = 0
        self._below_since_ms: int | None = None

    def reset(self) -> None:
        self.state = State.IDLE
        self.result = SessionResult()
        self._start_ms = 0
        self._below_since_ms = None

    def update(self, ms: int, kg: list[float], total: float) -> State:
        """Feed a sample. Returns current state after processing."""

        if self.state == State.IDLE:
            if total >= START_THRESHOLD_KG:
                self.state = State.ACTIVE
                self._start_ms = ms
                self._below_since_ms = None
                self.result = SessionResult(start_ms=ms)
                self._update_peak(ms, kg, total)

        elif self.state == State.ACTIVE:
            self._update_peak(ms, kg, total)

            if total < STOP_THRESHOLD_KG:
                if self._below_since_ms is None:
                    self._below_since_ms = ms
                elif (ms - self._below_since_ms) >= STOP_HOLD_MS:
                    # Session ended
                    self.result.end_ms = ms
                    self.result.duration_s = (ms - self._start_ms) / 1000.0
                    self.state = State.IDLE
            else:
                self._below_since_ms = None

        return self.state

    def _update_peak(self, ms: int, kg: list[float], total: float) -> None:
        if total > self.result.peak_total_kg:
            self.result.peak_total_kg = total
            self.result.time_to_peak_s = (ms - self._start_ms) / 1000.0
            self.result.peak_finger_kg = list(kg)
            if total > 0:
                self.result.peak_distribution_pct = [
                    round(k / total * 100, 1) for k in kg
                ]
            else:
                self.result.peak_distribution_pct = [0.0] * 4

    @property
    def is_active(self) -> bool:
        return self.state == State.ACTIVE
