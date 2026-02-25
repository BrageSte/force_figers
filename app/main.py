"""4-Channel Finger Load — Desktop UI (PySide6 + pyqtgraph)."""

import sys
import collections
import time

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QComboBox, QPushButton, QGroupBox, QGridLayout, QFrame, QProgressBar,
    QDoubleSpinBox,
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
        self._raw_mode = True
        self._coarse_view = True
        self._raw_zero_offsets = [0.0, 0.0, 0.0, 0.0]
        self._last_sample_kg: list[float] | None = None
        self._kg_has_signal = False
        self._status_lines = collections.deque(maxlen=8)
        self._workout_active = False
        self._workout_started_s: float | None = None
        self._workout_elapsed_s = 0.0
        self._workout_lifts = 0
        self._workout_best_peak_kg = 0.0
        self._workout_last_peak_kg = 0.0

        # Rolling buffers: deques of floats
        self._time_buf = collections.deque(maxlen=MAX_SAMPLES)
        self._kg_bufs = [collections.deque(maxlen=MAX_SAMPLES) for _ in range(4)]
        self._total_buf = collections.deque(maxlen=MAX_SAMPLES)
        self._t0: float | None = None  # wall-clock reference

        self._build_ui()
        self._connect_signals()
        self._workout_timer = QTimer(self)
        self._workout_timer.setInterval(250)
        self._workout_timer.timeout.connect(self._update_workout_clock)
        self._refresh_workout_labels()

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

        # ─ Middle: readouts + stats + live distribution ─
        mid = QHBoxLayout()

        # Finger readouts
        readout_group = QGroupBox("Live Readouts")
        rg = QGridLayout(readout_group)
        self._finger_labels: list[QLabel] = []
        self._finger_values: list[QLabel] = []
        self._finger_units: list[QLabel] = []
        for i in range(4):
            name_lbl = QLabel(FINGER_NAMES[i])
            name_lbl.setStyleSheet(f"color: {FINGER_COLORS[i]}; font-size: 13px;")
            val_lbl = QLabel("0.000")
            val_lbl.setStyleSheet(f"font-size: 22px; font-weight: bold; color: {FINGER_COLORS[i]};")
            val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            unit = QLabel("cnt")
            unit.setStyleSheet("font-size: 11px; color: #6c7086;")
            rg.addWidget(name_lbl, i, 0)
            rg.addWidget(val_lbl, i, 1)
            rg.addWidget(unit, i, 2)
            self._finger_labels.append(name_lbl)
            self._finger_values.append(val_lbl)
            self._finger_units.append(unit)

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
        self._total_unit = QLabel("cnt")
        self._total_unit.setStyleSheet("font-size: 11px; color: #6c7086;")
        rg.addWidget(self._total_unit, 5, 2)
        mid.addWidget(readout_group, 3)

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

        # Workout section
        sg_sep = QFrame()
        sg_sep.setFrameShape(QFrame.HLine)
        sg_sep.setStyleSheet("color: #45475a;")
        sg.addWidget(sg_sep, 8, 0, 1, 2)

        sg.addWidget(QLabel("Økt status:"), 9, 0)
        self._workout_state_label = QLabel("IKKE STARTET")
        self._workout_state_label.setStyleSheet("font-size: 14px; font-weight: bold; color: #89b4fa;")
        sg.addWidget(self._workout_state_label, 9, 1)

        sg.addWidget(QLabel("Økt tid:"), 10, 0)
        self._workout_time_label = QLabel("00:00")
        sg.addWidget(self._workout_time_label, 10, 1)

        sg.addWidget(QLabel("Løft i økt:"), 11, 0)
        self._workout_lifts_label = QLabel("0")
        sg.addWidget(self._workout_lifts_label, 11, 1)

        sg.addWidget(QLabel("Siste løft:"), 12, 0)
        self._workout_last_label = QLabel("—")
        sg.addWidget(self._workout_last_label, 12, 1)

        sg.addWidget(QLabel("Beste løft:"), 13, 0)
        self._workout_best_label = QLabel("—")
        sg.addWidget(self._workout_best_label, 13, 1)

        workout_btn_row = QWidget()
        workout_btns = QHBoxLayout(workout_btn_row)
        workout_btns.setContentsMargins(0, 0, 0, 0)
        workout_btns.setSpacing(6)
        self._workout_btn = QPushButton("Start Økt")
        self._reset_workout_btn = QPushButton("Reset Økt")
        self._workout_btn.setFixedWidth(95)
        self._reset_workout_btn.setFixedWidth(95)
        workout_btns.addWidget(self._workout_btn)
        workout_btns.addWidget(self._reset_workout_btn)
        sg.addWidget(workout_btn_row, 14, 0, 1, 2)

        mid.addWidget(stats_group, 2)

        # Live distribution panel (vertical bars)
        live_group = QGroupBox("Live Distribution")
        lg = QVBoxLayout(live_group)
        lg.setSpacing(8)

        self._live_total_value = QLabel("0 cnt")
        self._live_total_value.setStyleSheet(f"font-size: 24px; font-weight: bold; color: {TOTAL_COLOR};")
        self._live_total_value.setAlignment(Qt.AlignCenter)
        lg.addWidget(self._live_total_value)
        self._live_scale_label = QLabel("Skala topp: 100.0%")
        self._live_scale_label.setStyleSheet("color: #6c7086; font-size: 11px;")
        self._live_scale_label.setAlignment(Qt.AlignCenter)
        lg.addWidget(self._live_scale_label)

        bars = QHBoxLayout()
        bars.setSpacing(10)
        self._live_pct_labels: list[QLabel] = []
        self._live_bar_labels: list[QLabel] = []
        self._live_bars: list[QProgressBar] = []

        for i in range(4):
            col = QVBoxLayout()
            col.setSpacing(4)

            pct_lbl = QLabel("0.0%")
            pct_lbl.setAlignment(Qt.AlignCenter)
            pct_lbl.setStyleSheet(f"color: {FINGER_COLORS[i]}; font-size: 13px; font-weight: bold;")
            col.addWidget(pct_lbl)

            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setOrientation(Qt.Vertical)
            bar.setTextVisible(False)
            bar.setMinimumHeight(140)
            bar.setStyleSheet(f"""
                QProgressBar {{
                    border: 1px solid #45475a;
                    border-radius: 4px;
                    background: #1f2235;
                }}
                QProgressBar::chunk {{
                    background: {FINGER_COLORS[i]};
                    border-radius: 3px;
                }}
            """)
            col.addWidget(bar, 1)

            name_lbl = QLabel(FINGER_NAMES[i])
            name_lbl.setAlignment(Qt.AlignCenter)
            name_lbl.setStyleSheet(f"color: {FINGER_COLORS[i]}; font-size: 12px;")
            col.addWidget(name_lbl)

            self._live_pct_labels.append(pct_lbl)
            self._live_bar_labels.append(name_lbl)
            self._live_bars.append(bar)
            bars.addLayout(col)

        lg.addLayout(bars)
        mid.addWidget(live_group, 2)
        root.addLayout(mid)

        # ─ Graph ─
        self._plot_widget = pg.PlotWidget()
        self._plot_widget.setBackground(PANEL_BG)
        self._plot_widget.showGrid(x=True, y=True, alpha=0.28)
        self._plot_widget.setLabel("left", "cnt")
        self._plot_widget.setLabel("bottom", "seconds")
        self._plot_widget.addLegend(offset=(10, 10))
        self._plot_widget.setMinimumHeight(220)
        self._zero_line = pg.InfiniteLine(pos=0, angle=0, pen=pg.mkPen("#6c7086", width=1, style=Qt.DotLine))
        self._plot_widget.addItem(self._zero_line)

        self._curves = []
        for i in range(4):
            c = self._plot_widget.plot([], [], pen=pg.mkPen(FINGER_COLORS[i], width=2.5), name=FINGER_NAMES[i])
            self._curves.append(c)
        self._total_curve = self._plot_widget.plot(
            [], [], pen=pg.mkPen(TOTAL_COLOR, width=3, style=Qt.DashLine), name="Total"
        )
        root.addWidget(self._plot_widget)

        # ─ Bottom buttons ─
        btns = QHBoxLayout()
        self._tare_btn = QPushButton("Tare")
        self._mode_btn = QPushButton("Mode: RAW")
        self._precision_btn = QPushButton("Visning: 0.1")
        self._new_lift_btn = QPushButton("Nytt Løft")
        self._reset_btn = QPushButton("Reset Løft")
        self._tare_btn.setFixedWidth(100)
        self._mode_btn.setFixedWidth(110)
        self._precision_btn.setFixedWidth(110)
        self._new_lift_btn.setFixedWidth(100)
        self._reset_btn.setFixedWidth(120)
        btns.addWidget(self._tare_btn)
        btns.addWidget(self._mode_btn)
        btns.addWidget(self._precision_btn)
        btns.addWidget(self._new_lift_btn)
        btns.addWidget(self._reset_btn)
        btns.addStretch()
        root.addLayout(btns)

        # ─ Calibration controls (UI replacement for serial terminal) ─
        cal_group = QGroupBox("Calibration (KG)")
        cg = QGridLayout(cal_group)

        cg.addWidget(QLabel("Channel:"), 0, 0)
        self._cal_channel_combo = QComboBox()
        self._cal_channel_combo.addItems([
            "1 - Index", "2 - Middle", "3 - Ring", "4 - Pinky"
        ])
        self._cal_channel_combo.setFixedWidth(130)
        cg.addWidget(self._cal_channel_combo, 0, 1)

        cg.addWidget(QLabel("Known load (kg):"), 0, 2)
        self._cal_known_spin = QDoubleSpinBox()
        self._cal_known_spin.setDecimals(3)
        self._cal_known_spin.setRange(0.001, 200.0)
        self._cal_known_spin.setSingleStep(0.1)
        self._cal_known_spin.setValue(5.0)
        self._cal_known_spin.setFixedWidth(100)
        cg.addWidget(self._cal_known_spin, 0, 3)

        self._calibrate_btn = QPushButton("Calibrate Channel")
        self._calibrate_btn.setFixedWidth(150)
        cg.addWidget(self._calibrate_btn, 0, 4)

        self._read_factors_btn = QPushButton("Read Factors")
        self._read_factors_btn.setFixedWidth(110)
        cg.addWidget(self._read_factors_btn, 0, 5)

        self._cal_status_label = QLabel("Workflow: Tare -> apply known load -> Calibrate Channel.")
        self._cal_status_label.setStyleSheet("color: #bac2de; font-size: 12px;")
        cg.addWidget(self._cal_status_label, 1, 0, 1, 6)

        self._cal_log_label = QLabel("No firmware messages yet.")
        self._cal_log_label.setWordWrap(True)
        self._cal_log_label.setStyleSheet("color: #6c7086; font-size: 11px;")
        cg.addWidget(self._cal_log_label, 2, 0, 1, 6)

        root.addWidget(cal_group)

    # ── Signals ──────────────────────────────────────────────────

    def _connect_signals(self):
        self._worker.sample_received.connect(self._on_sample)
        self._worker.status_received.connect(self._on_status)
        self._worker.connection_lost.connect(self._on_disconnect)
        self._hand_combo.currentIndexChanged.connect(self._on_hand_changed)
        self._connect_btn.clicked.connect(self._toggle_connection)
        self._refresh_btn.clicked.connect(self._refresh_ports)
        self._tare_btn.clicked.connect(self._tare)
        self._mode_btn.clicked.connect(self._toggle_mode)
        self._precision_btn.clicked.connect(self._toggle_precision)
        self._new_lift_btn.clicked.connect(self._reset_session)
        self._reset_btn.clicked.connect(self._reset_session)
        self._workout_btn.clicked.connect(self._toggle_workout)
        self._reset_workout_btn.clicked.connect(self._reset_workout)
        self._calibrate_btn.clicked.connect(self._calibrate_selected_channel)
        self._read_factors_btn.clicked.connect(self._read_factors)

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
                self._worker.send_command("m raw" if self._raw_mode else "m kg")
                self._connect_btn.setText("Disconnect")
            except ConnectionError as e:
                self._connect_btn.setText("Connect")

    def _on_disconnect(self):
        self._connect_btn.setText("Connect")
        self._append_status("Disconnected from serial port.")
        if self._workout_active:
            self._stop_workout()
        # End session cleanly if active
        if self._session.is_active:
            self._logger.stop()
            self._session_indicator.setText("IDLE (disconnected)")
            self._session_indicator.setStyleSheet("color: #f38ba8; font-size: 12px; font-weight: bold;")

    def _on_status(self, msg: str):
        self._append_status(msg)
        if msg.startswith("err:"):
            self._cal_status_label.setText(f"Calibration error: {msg}")
            self._cal_status_label.setStyleSheet("color: #f38ba8; font-size: 12px; font-weight: bold;")
            return
        if msg.startswith("cal ch"):
            self._cal_status_label.setText(f"Saved: {msg}")
            self._cal_status_label.setStyleSheet("color: #a6e3a1; font-size: 12px; font-weight: bold;")
            self._kg_has_signal = False
            return
        if msg.startswith("tare ok"):
            self._cal_status_label.setText("Tare complete. Apply known load, then press Calibrate Channel.")
            self._cal_status_label.setStyleSheet("color: #89b4fa; font-size: 12px; font-weight: bold;")
            return
        if msg.startswith("mode"):
            self._cal_status_label.setText(f"Firmware {msg}")
            self._cal_status_label.setStyleSheet("color: #f9e2af; font-size: 12px; font-weight: bold;")
            return
        if msg.startswith("warn:"):
            self._cal_status_label.setText(f"Firmware warning: {msg}")
            self._cal_status_label.setStyleSheet("color: #f9e2af; font-size: 12px; font-weight: bold;")
            return

    def _append_status(self, msg: str):
        self._status_lines.append(msg)
        self._cal_log_label.setText("\n".join(self._status_lines))

    # ── Data pipeline ────────────────────────────────────────────

    def _on_sample(self, sample: Sample):
        self._last_sample_kg = list(sample.kg)
        shown_kg = list(sample.kg)
        if self._raw_mode:
            shown_kg = [shown_kg[i] - self._raw_zero_offsets[i] for i in range(4)]
        shown_total = sum(shown_kg)

        display_kg = self._apply_display_smoothing(shown_kg)
        display_total = self._apply_display_smoothing_value(shown_total)
        plot_kg = display_kg if (not self._raw_mode and self._coarse_view) else shown_kg
        plot_total = display_total if (not self._raw_mode and self._coarse_view) else shown_total

        # Buffer management
        if self._t0 is None:
            self._t0 = sample.wall_time_s

        t = sample.wall_time_s - self._t0
        self._time_buf.append(t)
        for i in range(4):
            self._kg_bufs[i].append(plot_kg[i])
        self._total_buf.append(plot_total)

        # Display order (channel index mapping for display)
        disp = self._display_order()

        # Update numeric readouts
        for vi, ci in enumerate(disp):
            self._finger_values[vi].setText(self._fmt_value(display_kg[ci]))
        self._total_value.setText(self._fmt_value(display_total))
        self._update_live_distribution(display_kg, disp, display_total)

        if self._raw_mode:
            self._session_indicator.setText("RAW MODE")
            self._session_indicator.setStyleSheet("color: #f9e2af; font-size: 12px; font-weight: bold;")
            self._update_graph(disp)
            return

        if not self._kg_has_signal:
            self._kg_has_signal = any(abs(v) > 0.002 for v in sample.kg)
        if not self._kg_has_signal:
            self._session_indicator.setText("KG MODE (kalibrer med c <ch> <kg>)")
            self._session_indicator.setStyleSheet("color: #f9e2af; font-size: 12px; font-weight: bold;")

        # Session tracking (always in channel order, not display order)
        prev_state = self._session.state
        new_state = self._session.update(sample.ms, sample.kg, sample.total)

        if self._kg_has_signal and prev_state == State.IDLE and new_state == State.IDLE:
            self._session_indicator.setText("IDLE")
            self._session_indicator.setStyleSheet("color: #6c7086; font-size: 12px; font-weight: bold;")

        if prev_state == State.IDLE and new_state == State.ACTIVE:
            self._logger.start()
            self._session_indicator.setText("RECORDING")
            self._session_indicator.setStyleSheet("color: #a6e3a1; font-size: 12px; font-weight: bold;")

        if self._session.is_active:
            self._logger.write(sample.ms, sample.kg, sample.total)

        if prev_state == State.ACTIVE and new_state == State.IDLE:
            self._logger.stop()
            self._on_lift_completed(self._session.result.peak_total_kg)
            self._session_indicator.setText("IDLE")
            self._session_indicator.setStyleSheet("color: #6c7086; font-size: 12px; font-weight: bold;")

        # Update stats
        r = self._session.result
        if r.peak_total_kg > 0:
            self._peak_label.setText(f"{self._fmt_peak_value(r.peak_total_kg)} kg")
            self._ttp_label.setText(f"{r.time_to_peak_s:.2f} s")
            for vi, ci in enumerate(disp):
                name = FINGER_NAMES[vi]
                pct = r.peak_distribution_pct[ci]
                kg = r.peak_finger_kg[ci]
                self._dist_labels[vi].setText(f"{name}: {self._fmt_peak_value(kg)} kg  ({pct:.1f}%)")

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
            self._curves[vi].setPen(pg.mkPen(FINGER_COLORS[vi], width=2.5))

        total_vis = np.array(self._total_buf)[mask]
        self._total_curve.setData(t_vis, total_vis)
        self._total_curve.setPen(pg.mkPen(TOTAL_COLOR, width=3, style=Qt.DashLine))

        # Dynamic y-range for clearer plot readability
        series = [np.array(self._kg_bufs[ci])[mask] for ci in disp]
        series.append(total_vis)
        y_min = min(float(np.min(s)) for s in series if s.size)
        y_max = max(float(np.max(s)) for s in series if s.size)
        min_span = 0.4 if not self._raw_mode else 500.0
        span = max(y_max - y_min, min_span)
        pad = span * 0.14
        self._plot_widget.setYRange(y_min - pad, y_max + pad, padding=0)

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
            self._live_bar_labels[vi].setText(FINGER_NAMES[vi])
            self._live_pct_labels[vi].setStyleSheet(
                f"color: {FINGER_COLORS[vi]}; font-size: 13px; font-weight: bold;"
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
        if not self._worker.is_connected:
            self._cal_status_label.setText("Not connected: connect serial port first.")
            self._cal_status_label.setStyleSheet("color: #f38ba8; font-size: 12px; font-weight: bold;")
            return
        if self._raw_mode and self._last_sample_kg is not None:
            self._raw_zero_offsets = list(self._last_sample_kg)
        self._worker.send_command("t")
        self._append_status("sent: t")

    def _toggle_mode(self):
        if not self._worker.is_connected:
            self._cal_status_label.setText("Not connected: connect serial port first.")
            self._cal_status_label.setStyleSheet("color: #f38ba8; font-size: 12px; font-weight: bold;")
            return
        self._raw_mode = not self._raw_mode
        if self._raw_mode and self._workout_active:
            self._stop_workout()
        self._worker.send_command("m raw" if self._raw_mode else "m kg")
        self._mode_btn.setText("Mode: RAW" if self._raw_mode else "Mode: KG")
        unit = "cnt" if self._raw_mode else "kg"
        self._kg_has_signal = False
        if self._raw_mode:
            self._raw_zero_offsets = [0.0, 0.0, 0.0, 0.0]
        for u in self._finger_units:
            u.setText(unit)
        self._total_unit.setText(unit)
        self._plot_widget.setLabel("left", unit)
        self._append_status(f"sent: m {'raw' if self._raw_mode else 'kg'}")
        self._reset_session()

    def _toggle_precision(self):
        self._coarse_view = not self._coarse_view
        if self._coarse_view:
            self._precision_btn.setText("Visning: 0.1")
            self._append_status("display: coarse (0.1 kg)")
        else:
            self._precision_btn.setText("Visning: 0.001")
            self._append_status("display: fine (0.001 kg)")

    def _calibrate_selected_channel(self):
        if not self._worker.is_connected:
            self._cal_status_label.setText("Not connected: connect serial port first.")
            self._cal_status_label.setStyleSheet("color: #f38ba8; font-size: 12px; font-weight: bold;")
            return
        ch = self._cal_channel_combo.currentIndex() + 1
        known = self._cal_known_spin.value()
        cmd = f"c {ch} {known:.3f}"
        self._worker.send_command(cmd)
        self._append_status(f"sent: {cmd}")
        self._cal_status_label.setText(
            f"Calibrating channel {ch} with {known:.3f} kg... check firmware response below."
        )
        self._cal_status_label.setStyleSheet("color: #89b4fa; font-size: 12px; font-weight: bold;")

    def _read_factors(self):
        if not self._worker.is_connected:
            self._cal_status_label.setText("Not connected: connect serial port first.")
            self._cal_status_label.setStyleSheet("color: #f38ba8; font-size: 12px; font-weight: bold;")
            return
        self._worker.send_command("p")
        self._append_status("sent: p")

    def _fmt_value(self, value: float) -> str:
        if self._raw_mode:
            return f"{value:.0f}"
        if self._coarse_view:
            return f"{value:.1f}"
        return f"{value:.3f}"

    def _fmt_peak_value(self, value: float) -> str:
        if self._coarse_view:
            return f"{value:.1f}"
        return f"{value:.2f}"

    def _apply_display_smoothing(self, values: list[float]) -> list[float]:
        if self._raw_mode or not self._coarse_view:
            return list(values)
        return [round(v, 1) for v in values]

    def _apply_display_smoothing_value(self, value: float) -> float:
        if self._raw_mode or not self._coarse_view:
            return value
        return round(value, 1)

    def _update_live_distribution(self, shown_kg: list[float], disp: list[int], shown_total: float):
        unit = "cnt" if self._raw_mode else "kg"
        self._live_total_value.setText(f"{self._fmt_value(shown_total)} {unit}")

        vals = [abs(shown_kg[ci]) for ci in disp]
        total_abs = sum(vals)
        if total_abs < 1e-9:
            for i in range(4):
                self._live_bars[i].setRange(0, 1000)
                self._live_bars[i].setValue(0)
                self._live_pct_labels[i].setText("0.0%")
            self._live_scale_label.setText("Skala topp: 100.0%")
            return

        pcts = [(v / total_abs) * 100.0 for v in vals]
        max_pct = max(pcts)
        dynamic_top = max(5.0, min(100.0, max_pct * 1.1))
        scale = max(1, int(round(dynamic_top * 10)))
        self._live_scale_label.setText(f"Skala topp: {dynamic_top:.1f}%")

        for i, pct in enumerate(pcts):
            self._live_bars[i].setRange(0, scale)
            self._live_bars[i].setValue(max(0, min(scale, int(round(pct * 10)))))
            self._live_pct_labels[i].setText(f"{pct:.1f}%")

    def _toggle_workout(self):
        if self._raw_mode:
            self._cal_status_label.setText("Bytt til KG mode for å starte økt.")
            self._cal_status_label.setStyleSheet("color: #f9e2af; font-size: 12px; font-weight: bold;")
            return
        if self._workout_active:
            self._stop_workout()
            return
        self._workout_active = True
        self._workout_started_s = time.monotonic()
        self._workout_btn.setText("Stopp Økt")
        self._workout_state_label.setText("AKTIV")
        self._workout_state_label.setStyleSheet("font-size: 14px; font-weight: bold; color: #a6e3a1;")
        self._workout_timer.start()
        self._append_status("workout: started")
        self._update_workout_clock()

    def _stop_workout(self):
        if not self._workout_active:
            return
        if self._workout_started_s is not None:
            self._workout_elapsed_s += max(0.0, time.monotonic() - self._workout_started_s)
        self._workout_active = False
        self._workout_started_s = None
        self._workout_timer.stop()
        self._workout_btn.setText("Start Økt")
        self._workout_state_label.setText("STOPPET")
        self._workout_state_label.setStyleSheet("font-size: 14px; font-weight: bold; color: #f9e2af;")
        self._append_status("workout: stopped")
        self._update_workout_clock()

    def _reset_workout(self):
        self._stop_workout()
        self._workout_elapsed_s = 0.0
        self._workout_lifts = 0
        self._workout_best_peak_kg = 0.0
        self._workout_last_peak_kg = 0.0
        self._workout_state_label.setText("IKKE STARTET")
        self._workout_state_label.setStyleSheet("font-size: 14px; font-weight: bold; color: #89b4fa;")
        self._append_status("workout: reset")
        self._refresh_workout_labels()

    def _on_lift_completed(self, peak_kg: float):
        if not self._workout_active:
            return
        self._workout_lifts += 1
        self._workout_last_peak_kg = peak_kg
        self._workout_best_peak_kg = max(self._workout_best_peak_kg, peak_kg)
        self._refresh_workout_labels()

    def _current_workout_elapsed(self) -> float:
        elapsed = self._workout_elapsed_s
        if self._workout_active and self._workout_started_s is not None:
            elapsed += max(0.0, time.monotonic() - self._workout_started_s)
        return elapsed

    def _update_workout_clock(self):
        elapsed_s = int(self._current_workout_elapsed())
        h = elapsed_s // 3600
        m = (elapsed_s % 3600) // 60
        s = elapsed_s % 60
        if h > 0:
            self._workout_time_label.setText(f"{h:02d}:{m:02d}:{s:02d}")
        else:
            self._workout_time_label.setText(f"{m:02d}:{s:02d}")

    def _refresh_workout_labels(self):
        self._workout_lifts_label.setText(str(self._workout_lifts))
        if self._workout_last_peak_kg > 0:
            self._workout_last_label.setText(f"{self._fmt_peak_value(self._workout_last_peak_kg)} kg")
        else:
            self._workout_last_label.setText("—")
        if self._workout_best_peak_kg > 0:
            self._workout_best_label.setText(f"{self._fmt_peak_value(self._workout_best_peak_kg)} kg")
        else:
            self._workout_best_label.setText("—")
        self._update_workout_clock()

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
        self._live_total_value.setText(f"0 {'cnt' if self._raw_mode else 'kg'}")
        self._live_scale_label.setText("Skala topp: 100.0%")
        for i in range(4):
            self._live_bars[i].setRange(0, 1000)
            self._live_bars[i].setValue(0)
            self._live_pct_labels[i].setText("0.0%")

    # ── Cleanup ──────────────────────────────────────────────────

    def closeEvent(self, event):
        self._stop_workout()
        self._worker.stop()
        self._logger.stop()
        event.accept()


# ── Entry point ──────────────────────────────────────────────────

def main():
    pg.setConfigOptions(antialias=True)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
