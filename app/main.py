"""4-Channel Finger Load — Desktop UI (PySide6 + pyqtgraph)."""

import sys
import collections
import time

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QComboBox, QPushButton, QGroupBox, QGridLayout, QFrame,
)
import serial.tools.list_ports

from serial_worker import SerialWorker, Sample
from session import SessionTracker, State
from logger import SessionLogger

# ── Constants ────────────────────────────────────────────────────

FINGER_NAMES = ["Index", "Middle", "Ring", "Pinky"]
FINGER_COLORS = ["#e74c3c", "#3498db", "#2ecc71", "#f39c12"]  # red, blue, green, orange
TOTAL_COLOR = "#ecf0f1"  # light gray
BUFFER_SECONDS = 20
MAX_SAMPLES = BUFFER_SECONDS * 60  # generous headroom at 50 Hz

DARK_BG = "#1e1e2e"
PANEL_BG = "#2a2a3c"
TEXT_COLOR = "#cdd6f4"
ACCENT = "#89b4fa"


# ── Main Window ──────────────────────────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Finger Load — 4 Channel")
        self.setMinimumSize(900, 620)
        self.setStyleSheet(f"""
            QMainWindow, QWidget {{ background: {DARK_BG}; color: {TEXT_COLOR}; }}
            QGroupBox {{
                background: {PANEL_BG}; border: 1px solid #45475a;
                border-radius: 6px; margin-top: 8px; padding: 10px;
                font-weight: bold;
            }}
            QGroupBox::title {{ color: {ACCENT}; padding: 0 6px; }}
            QLabel {{ color: {TEXT_COLOR}; }}
            QPushButton {{
                background: #45475a; color: {TEXT_COLOR}; border: none;
                border-radius: 4px; padding: 6px 14px; font-weight: bold;
            }}
            QPushButton:hover {{ background: #585b70; }}
            QPushButton:pressed {{ background: {ACCENT}; color: #1e1e2e; }}
            QComboBox {{
                background: #45475a; color: {TEXT_COLOR}; border: none;
                border-radius: 4px; padding: 4px 8px;
            }}
        """)

        # State
        self._worker = SerialWorker()
        self._session = SessionTracker()
        self._logger = SessionLogger()
        self._right_hand = True  # True = Right, False = Left

        # Rolling buffers: deques of floats
        self._time_buf = collections.deque(maxlen=MAX_SAMPLES)
        self._kg_bufs = [collections.deque(maxlen=MAX_SAMPLES) for _ in range(4)]
        self._total_buf = collections.deque(maxlen=MAX_SAMPLES)
        self._t0: float | None = None  # wall-clock reference

        self._build_ui()
        self._connect_signals()

    # ── UI construction ──────────────────────────────────────────

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(8)
        root.setContentsMargins(10, 10, 10, 10)

        # ─ Top bar: hand selector + serial controls ─
        top = QHBoxLayout()
        top.addWidget(QLabel("Hand:"))
        self._hand_combo = QComboBox()
        self._hand_combo.addItems(["Right", "Left"])
        self._hand_combo.setFixedWidth(80)
        top.addWidget(self._hand_combo)
        top.addSpacing(20)

        top.addWidget(QLabel("Port:"))
        self._port_combo = QComboBox()
        self._port_combo.setFixedWidth(160)
        self._refresh_ports()
        top.addWidget(self._port_combo)

        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.setFixedWidth(60)
        top.addWidget(self._refresh_btn)

        top.addWidget(QLabel("Baud:"))
        self._baud_combo = QComboBox()
        self._baud_combo.addItems(["115200", "57600", "9600"])
        self._baud_combo.setFixedWidth(80)
        top.addWidget(self._baud_combo)

        self._connect_btn = QPushButton("Connect")
        self._connect_btn.setFixedWidth(90)
        top.addWidget(self._connect_btn)
        top.addStretch()
        root.addLayout(top)

        # ─ Middle: readouts + stats side by side ─
        mid = QHBoxLayout()

        # Finger readouts
        readout_group = QGroupBox("Live Readouts")
        rg = QGridLayout(readout_group)
        self._finger_labels: list[QLabel] = []
        self._finger_values: list[QLabel] = []
        for i in range(4):
            name_lbl = QLabel(FINGER_NAMES[i])
            name_lbl.setStyleSheet(f"color: {FINGER_COLORS[i]}; font-size: 13px;")
            val_lbl = QLabel("0.000")
            val_lbl.setStyleSheet(f"font-size: 22px; font-weight: bold; color: {FINGER_COLORS[i]};")
            val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            unit = QLabel("kg")
            unit.setStyleSheet("font-size: 11px; color: #6c7086;")
            rg.addWidget(name_lbl, i, 0)
            rg.addWidget(val_lbl, i, 1)
            rg.addWidget(unit, i, 2)
            self._finger_labels.append(name_lbl)
            self._finger_values.append(val_lbl)

        # Total row
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("color: #45475a;")
        rg.addWidget(sep, 4, 0, 1, 3)
        rg.addWidget(QLabel("Total"), 5, 0)
        self._total_value = QLabel("0.000")
        self._total_value.setStyleSheet(f"font-size: 24px; font-weight: bold; color: {TOTAL_COLOR};")
        self._total_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        rg.addWidget(self._total_value, 5, 1)
        rg.addWidget(QLabel("kg"), 5, 2)
        mid.addWidget(readout_group)

        # Stats panel
        stats_group = QGroupBox("Session Stats")
        sg = QGridLayout(stats_group)

        sg.addWidget(QLabel("Peak total:"), 0, 0)
        self._peak_label = QLabel("—")
        self._peak_label.setStyleSheet("font-size: 20px; font-weight: bold;")
        sg.addWidget(self._peak_label, 0, 1)

        sg.addWidget(QLabel("Time to peak:"), 1, 0)
        self._ttp_label = QLabel("—")
        self._ttp_label.setStyleSheet("font-size: 16px;")
        sg.addWidget(self._ttp_label, 1, 1)

        sg.addWidget(QLabel("Distribution at peak:"), 2, 0, 1, 2)
        self._dist_labels: list[QLabel] = []
        for i in range(4):
            dl = QLabel("—")
            dl.setStyleSheet(f"color: {FINGER_COLORS[i]}; font-size: 14px; font-weight: bold;")
            sg.addWidget(dl, 3 + i, 0, 1, 2)
            self._dist_labels.append(dl)

        # Session indicator
        self._session_indicator = QLabel("IDLE")
        self._session_indicator.setStyleSheet("color: #6c7086; font-size: 12px; font-weight: bold;")
        sg.addWidget(self._session_indicator, 7, 0, 1, 2)

        mid.addWidget(stats_group)
        root.addLayout(mid)

        # ─ Graph ─
        self._plot_widget = pg.PlotWidget()
        self._plot_widget.setBackground(PANEL_BG)
        self._plot_widget.showGrid(x=True, y=True, alpha=0.15)
        self._plot_widget.setLabel("left", "kg")
        self._plot_widget.setLabel("bottom", "seconds")
        self._plot_widget.addLegend(offset=(10, 10))
        self._plot_widget.setMinimumHeight(220)

        self._curves = []
        for i in range(4):
            c = self._plot_widget.plot([], [], pen=pg.mkPen(FINGER_COLORS[i], width=2), name=FINGER_NAMES[i])
            self._curves.append(c)
        self._total_curve = self._plot_widget.plot(
            [], [], pen=pg.mkPen(TOTAL_COLOR, width=2, style=Qt.DashLine), name="Total"
        )
        root.addWidget(self._plot_widget)

        # ─ Bottom buttons ─
        btns = QHBoxLayout()
        self._tare_btn = QPushButton("Tare")
        self._reset_btn = QPushButton("Reset Session")
        self._tare_btn.setFixedWidth(100)
        self._reset_btn.setFixedWidth(120)
        btns.addWidget(self._tare_btn)
        btns.addWidget(self._reset_btn)
        btns.addStretch()
        root.addLayout(btns)

    # ── Signals ──────────────────────────────────────────────────

    def _connect_signals(self):
        self._worker.sample_received.connect(self._on_sample)
        self._worker.connection_lost.connect(self._on_disconnect)
        self._hand_combo.currentIndexChanged.connect(self._on_hand_changed)
        self._connect_btn.clicked.connect(self._toggle_connection)
        self._refresh_btn.clicked.connect(self._refresh_ports)
        self._tare_btn.clicked.connect(self._tare)
        self._reset_btn.clicked.connect(self._reset_session)

    # ── Serial connect / disconnect ──────────────────────────────

    def _refresh_ports(self):
        self._port_combo.clear()
        ports = serial.tools.list_ports.comports()
        for p in ports:
            self._port_combo.addItem(p.device)

    def _toggle_connection(self):
        if self._worker.is_connected:
            self._worker.stop()
            self._connect_btn.setText("Connect")
        else:
            port = self._port_combo.currentText()
            baud = int(self._baud_combo.currentText())
            if not port:
                return
            try:
                self._worker.connect_port(port, baud)
                self._worker.start()
                self._connect_btn.setText("Disconnect")
            except ConnectionError as e:
                self._connect_btn.setText("Connect")

    def _on_disconnect(self):
        self._connect_btn.setText("Connect")
        # End session cleanly if active
        if self._session.is_active:
            self._logger.stop()
            self._session_indicator.setText("IDLE (disconnected)")
            self._session_indicator.setStyleSheet("color: #f38ba8; font-size: 12px; font-weight: bold;")

    # ── Data pipeline ────────────────────────────────────────────

    def _on_sample(self, sample: Sample):
        # Buffer management
        if self._t0 is None:
            self._t0 = sample.wall_time_s

        t = sample.wall_time_s - self._t0
        self._time_buf.append(t)
        for i in range(4):
            self._kg_bufs[i].append(sample.kg[i])
        self._total_buf.append(sample.total)

        # Display order (channel index mapping for display)
        disp = self._display_order()

        # Update numeric readouts
        for vi, ci in enumerate(disp):
            self._finger_values[vi].setText(f"{sample.kg[ci]:.3f}")
        self._total_value.setText(f"{sample.total:.3f}")

        # Session tracking (always in channel order, not display order)
        prev_state = self._session.state
        new_state = self._session.update(sample.ms, sample.kg, sample.total)

        if prev_state == State.IDLE and new_state == State.ACTIVE:
            self._logger.start()
            self._session_indicator.setText("RECORDING")
            self._session_indicator.setStyleSheet("color: #a6e3a1; font-size: 12px; font-weight: bold;")

        if self._session.is_active:
            self._logger.write(sample.ms, sample.kg, sample.total)

        if prev_state == State.ACTIVE and new_state == State.IDLE:
            self._logger.stop()
            self._session_indicator.setText("IDLE")
            self._session_indicator.setStyleSheet("color: #6c7086; font-size: 12px; font-weight: bold;")

        # Update stats
        r = self._session.result
        if r.peak_total_kg > 0:
            self._peak_label.setText(f"{r.peak_total_kg:.2f} kg")
            self._ttp_label.setText(f"{r.time_to_peak_s:.2f} s")
            for vi, ci in enumerate(disp):
                name = FINGER_NAMES[vi]
                pct = r.peak_distribution_pct[ci]
                kg = r.peak_finger_kg[ci]
                self._dist_labels[vi].setText(f"{name}: {kg:.2f} kg  ({pct:.1f}%)")

        # Update graph
        self._update_graph(disp)

    def _update_graph(self, disp: list[int]):
        if len(self._time_buf) < 2:
            return
        t = np.array(self._time_buf)
        # Trim to rolling window
        t_min = t[-1] - BUFFER_SECONDS
        mask = t >= t_min
        t_vis = t[mask]

        for vi, ci in enumerate(disp):
            y = np.array(self._kg_bufs[ci])[mask]
            self._curves[vi].setData(t_vis, y)
            self._curves[vi].setPen(pg.mkPen(FINGER_COLORS[vi], width=2))

        total_vis = np.array(self._total_buf)[mask]
        self._total_curve.setData(t_vis, total_vis)

    # ── Hand flipping ────────────────────────────────────────────

    def _display_order(self) -> list[int]:
        """Return channel indices in display order. Right=[0,1,2,3], Left=[3,2,1,0]."""
        if self._right_hand:
            return [0, 1, 2, 3]
        else:
            return [3, 2, 1, 0]

    def _on_hand_changed(self, idx: int):
        self._right_hand = (idx == 0)
        disp = self._display_order()
        for vi, ci in enumerate(disp):
            self._finger_labels[vi].setText(FINGER_NAMES[vi])
            self._finger_labels[vi].setStyleSheet(f"color: {FINGER_COLORS[vi]}; font-size: 13px;")
            self._finger_values[vi].setStyleSheet(
                f"font-size: 22px; font-weight: bold; color: {FINGER_COLORS[vi]};"
            )
        # Re-label legend
        for vi in range(4):
            self._curves[vi].opts["name"] = FINGER_NAMES[vi]
        self._plot_widget.plotItem.legend.clear()
        for vi in range(4):
            self._plot_widget.plotItem.legend.addItem(self._curves[vi], FINGER_NAMES[vi])
        self._plot_widget.plotItem.legend.addItem(self._total_curve, "Total")

    # ── Buttons ──────────────────────────────────────────────────

    def _tare(self):
        self._worker.send_command("t")

    def _reset_session(self):
        self._session.reset()
        self._logger.stop()
        self._time_buf.clear()
        for b in self._kg_bufs:
            b.clear()
        self._total_buf.clear()
        self._t0 = None
        self._peak_label.setText("—")
        self._ttp_label.setText("—")
        for dl in self._dist_labels:
            dl.setText("—")
        self._session_indicator.setText("IDLE")
        self._session_indicator.setStyleSheet("color: #6c7086; font-size: 12px; font-weight: bold;")
        for c in self._curves:
            c.setData([], [])
        self._total_curve.setData([], [])

    # ── Cleanup ──────────────────────────────────────────────────

    def closeEvent(self, event):
        self._worker.stop()
        self._logger.stop()
        event.accept()


# ── Entry point ──────────────────────────────────────────────────

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
