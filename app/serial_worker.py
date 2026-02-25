"""QThread-based serial worker for reading HX711 CSV stream."""

import time
import threading

import serial
from PySide6.QtCore import QThread, Signal


class Sample:
    """Parsed data sample from the firmware."""
    __slots__ = ("ms", "kg", "total", "wall_time_s")

    def __init__(self, ms: int, kg: list[float], wall_time_s: float):
        self.ms = ms
        self.kg = kg  # length 4, channel order CH1..CH4
        self.total = sum(kg)
        self.wall_time_s = wall_time_s


class SerialWorker(QThread):
    """Reads serial CSV lines and emits parsed Sample objects."""

    sample_received = Signal(object)  # emits Sample
    status_received = Signal(str)     # emits firmware status/debug lines (without '#')
    connection_lost = Signal()
    error_occurred = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._port: serial.Serial | None = None
        self._running = False
        self._lock = threading.Lock()

    @property
    def is_connected(self) -> bool:
        return self._port is not None and self._port.is_open

    def connect_port(self, port_name: str, baud: int = 115200) -> None:
        """Open serial port. Call from main thread before start()."""
        self.disconnect_port()
        try:
            self._port = serial.Serial(port_name, baud, timeout=0.1)
            # flush any stale data
            self._port.reset_input_buffer()
        except serial.SerialException as e:
            self._port = None
            raise ConnectionError(str(e))

    def disconnect_port(self) -> None:
        """Close serial port safely."""
        with self._lock:
            if self._port and self._port.is_open:
                try:
                    self._port.close()
                except Exception:
                    pass
            self._port = None

    def send_command(self, cmd: str) -> None:
        """Thread-safe command write."""
        with self._lock:
            if self._port and self._port.is_open:
                try:
                    self._port.write((cmd.strip() + "\n").encode("ascii"))
                except serial.SerialException:
                    pass

    def run(self) -> None:
        self._running = True
        while self._running:
            if not self._port or not self._port.is_open:
                self.msleep(50)
                continue
            try:
                raw = self._port.readline()
                if not raw:
                    continue
                line = raw.decode("ascii", errors="ignore").strip()
                if line.startswith("#"):
                    self.status_received.emit(line[1:].strip())
                    continue
                sample = self._parse_line(line)
                if sample:
                    self.sample_received.emit(sample)
            except serial.SerialException:
                self.disconnect_port()
                self.connection_lost.emit()
            except Exception:
                continue

    def stop(self) -> None:
        """Request thread stop and wait for exit."""
        self._running = False
        self.wait(2000)
        self.disconnect_port()

    @staticmethod
    def _parse_line(line: str) -> Sample | None:
        """Parse 'ms,kg1,kg2,kg3,kg4' into a Sample, or None if invalid."""
        if line.startswith("#"):
            return None
        parts = line.split(",")
        if len(parts) != 5:
            return None
        try:
            ms = int(parts[0])
            kg = [float(parts[i]) for i in range(1, 5)]
        except ValueError:
            return None
        return Sample(ms=ms, kg=kg, wall_time_s=time.monotonic())
