"""Always-visible middle band: Tunneling Current, PID/Z, and Voltage live curves (Dimsmary CurveController)."""

from __future__ import annotations

import csv
from collections import deque
from datetime import datetime
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.protocol import TelemetrySample
from core.transport import H7Device


class MonitorBand(QGroupBox):
    """Dimsmary-faithful persistent 3-plot live monitor strip."""

    def __init__(self, device: H7Device, parent: QWidget | None = None) -> None:
        super().__init__("实时隧穿监控 (Tunneling Current · PID Z · Preamp Voltage)", parent)
        self.device = device
        self.auto_plot = True
        self.show_raw = False
        self._idx = 0
        self._max_points = 300
        self._x_buf: deque[int] = deque(maxlen=self._max_points)
        self._i_buf: deque[float] = deque(maxlen=self._max_points)
        self._z_buf: deque[int] = deque(maxlen=self._max_points)
        self._v_buf: deque[float] = deque(maxlen=self._max_points)
        self._csv_file = None
        self._csv_writer = None
        self._plot_dirty = False
        self._plot_timer = QTimer(self)
        self._plot_timer.setInterval(50)  # Cap plot repaints to 20 Hz to prevent GUI stutter/freeze
        self._plot_timer.timeout.connect(self._flush_plots)
        self._plot_timer.start()

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 10, 8, 8)
        root.setSpacing(8)

        # Left compact digital readout column (Dimsmary LCD column)
        left = QVBoxLayout()
        left.setSpacing(4)
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)

        def _val_label(obj: str = "monoValue") -> QLabel:
            lbl = QLabel("—")
            lbl.setObjectName(obj)
            lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            lbl.setMinimumWidth(96)
            return lbl

        self.lbl_current = _val_label("currentValue")
        self.lbl_voltage = _val_label()
        self.lbl_adc = _val_label()
        self.lbl_z = _val_label()
        self.lbl_stepper = _val_label()
        self.lbl_state = _val_label("stateBadge")

        rows = (
            ("电流 (nA):", self.lbl_current),
            ("电压 (mV):", self.lbl_voltage),
            ("ADC 码:", self.lbl_adc),
            ("Z 指令:", self.lbl_z),
            ("步进位置:", self.lbl_stepper),
            ("状态:", self.lbl_state),
        )
        for r, (caption, widget) in enumerate(rows):
            c = QLabel(caption)
            c.setObjectName("mutedLabel")
            grid.addWidget(c, r, 0)
            grid.addWidget(widget, r, 1)
        left.addLayout(grid)

        ctrl_row = QHBoxLayout()
        self.chk_auto = QCheckBox("刷新")
        self.chk_auto.setChecked(True)
        self.btn_clear = QPushButton("清空")
        self.btn_record = QPushButton("录制 CSV")
        self.btn_record.setCheckable(True)
        ctrl_row.addWidget(self.chk_auto)
        ctrl_row.addWidget(self.btn_clear)
        ctrl_row.addWidget(self.btn_record)
        left.addLayout(ctrl_row)
        root.addLayout(left, 0)

        # Right 3 side-by-side pyqtgraph plots (Dimsmary graphWidget 1/2/3)
        pg.setConfigOptions(antialias=True)
        self.plot_i = self._make_plot("Tunneling Current (nA)")
        self.plot_z = self._make_plot("Z / PID Output (code)")
        self.plot_v = self._make_plot("Preamp Voltage (mV)")

        self.curve_i = self.plot_i.plot([], [], pen=pg.mkPen(color=(234, 88, 12), width=1.8))
        self.curve_z = self.plot_z.plot([], [], pen=pg.mkPen(color=(2, 132, 199), width=1.8))
        self.curve_v = self.plot_v.plot([], [], pen=pg.mkPen(color=(147, 51, 234), width=1.8))

        root.addWidget(self.plot_i, 1)
        root.addWidget(self.plot_z, 1)
        root.addWidget(self.plot_v, 1)

        # Bindings
        self.chk_auto.toggled.connect(self._on_auto_toggled)
        self.btn_clear.clicked.connect(self.clear_plots)
        self.btn_record.toggled.connect(self._on_record_toggled)
        self.device.telemetry_received.connect(self.on_telemetry)
        self.apply_theme(dark=False)

    @staticmethod
    def _make_plot(title: str) -> pg.PlotWidget:
        pw = pg.PlotWidget()
        pw.setTitle(title, size="10pt")
        pw.showGrid(x=True, y=True, alpha=0.25)
        pw.getAxis("left").enableAutoSIPrefix(False)
        pw.getAxis("bottom").enableAutoSIPrefix(False)
        pw.setMinimumHeight(145)
        return pw

    def apply_theme(self, dark: bool) -> None:
        bg = "#161b22" if dark else "#ffffff"
        fg = "#cbd5e1" if dark else "#334155"
        for pw in (self.plot_i, self.plot_z, self.plot_v):
            pw.setBackground(bg)
            pw.getAxis("left").setTextPen(fg)
            pw.getAxis("bottom").setTextPen(fg)
            pw.getPlotItem().titleLabel.setText(pw.getPlotItem().titleLabel.text, color=fg)

    def set_window_points(self, n: int) -> None:
        self._max_points = max(50, int(n))
        self._x_buf = deque(self._x_buf, maxlen=self._max_points)
        self._i_buf = deque(self._i_buf, maxlen=self._max_points)
        self._z_buf = deque(self._z_buf, maxlen=self._max_points)
        self._v_buf = deque(self._v_buf, maxlen=self._max_points)

    def _on_auto_toggled(self, checked: bool) -> None:
        self.auto_plot = checked

    def clear_plots(self) -> None:
        self._x_buf.clear()
        self._i_buf.clear()
        self._z_buf.clear()
        self._v_buf.clear()
        self._idx = 0
        self.curve_i.setData([], [])
        self.curve_z.setData([], [])
        self.curve_v.setData([], [])

    def _on_record_toggled(self, checked: bool) -> None:
        if checked:
            out_dir = Path(__file__).resolve().parent.parent / "data"
            out_dir.mkdir(exist_ok=True)
            default = out_dir / f"telemetry_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
            path, _ = QFileDialog.getSaveFileName(self, "录制遥测 CSV", str(default), "CSV Files (*.csv)")
            if not path:
                self.btn_record.blockSignals(True)
                self.btn_record.setChecked(False)
                self.btn_record.blockSignals(False)
                return
            self._csv_file = open(path, "w", newline="", encoding="utf-8")
            self._csv_writer = csv.writer(self._csv_file)
            self._csv_writer.writerow(
                ["ms", "dac_x", "dac_y", "dac_z", "dac_bias", "raw", "measured_code", "volts_mV", "current_nA", "stepper", "state", "range_idx", "valid"]
            )
            self.btn_record.setText("停止录制")
            self.device.log_message.emit("Monitor", f"开始录制遥测: {path}")
        else:
            self.stop_recording()

    def stop_recording(self) -> None:
        if self._csv_file is not None:
            self._csv_file.close()
            self._csv_file = None
            self._csv_writer = None
            self.device.log_message.emit("Monitor", "遥测录制已结束")
        self.btn_record.blockSignals(True)
        self.btn_record.setChecked(False)
        self.btn_record.setText("录制 CSV")
        self.btn_record.blockSignals(False)

    def on_telemetry(self, sample: TelemetrySample) -> None:
        code = float(sample.raw) if self.show_raw else sample.measured_code
        volts_mv = self.device.converter.adc_code_to_volts(code, sample.range_idx) * 1000.0
        current_na = self.device.converter.adc_code_to_current_na(
            code, sample.range_idx, demo=self.device.demo_mode
        )

        if sample.valid:
            self.lbl_current.setText(f"{current_na:+.4f}")
            self.lbl_voltage.setText(f"{volts_mv:+.3f}")
        else:
            self.lbl_current.setText("无效")
            self.lbl_voltage.setText(sample.fault_summary or "—")

        self.lbl_adc.setText(f"{code:.1f}")
        self.lbl_z.setText(f"{sample.dac[2]}")
        self.lbl_stepper.setText(f"{sample.stepper_pos:+d}")
        self.lbl_state.setText(f"{sample.state_name}")

        if self._csv_writer is not None:
            self._csv_writer.writerow([
                sample.ms, sample.dac[0], sample.dac[1], sample.dac[2], sample.dac[3],
                sample.raw, f"{sample.measured_code:.4f}", f"{volts_mv:.4f}", f"{current_na:.6f}",
                sample.stepper_pos, sample.state, sample.range_idx, int(sample.valid),
            ])

        if not sample.valid:
            return

        self._idx += 1
        self._x_buf.append(self._idx)
        self._i_buf.append(current_na)
        self._z_buf.append(sample.dac[2])
        self._v_buf.append(volts_mv)

        if self.auto_plot:
            self._plot_dirty = True

    def _flush_plots(self) -> None:
        if not self._plot_dirty or not self.auto_plot:
            return
        self._plot_dirty = False
        xs = list(self._x_buf)
        self.curve_i.setData(xs, list(self._i_buf))
        self.curve_z.setData(xs, list(self._z_buf))
        self.curve_v.setData(xs, list(self._v_buf))
