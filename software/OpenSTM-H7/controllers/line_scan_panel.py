"""Tab 2: Dedicated Line Scan panel with dual Current + Z plots (Dimsmary tab_5 equivalent)."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.converter import HardwareConverter
from core.protocol import ScanTransfer
from core.transport import H7Device


class LineScanPanel(QWidget):
    def __init__(self, device: H7Device, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.device = device
        self._listening = False
        self._line_x: list[float] = []
        self._line_z: list[int] = []
        self._line_i: list[float] = []

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # Left: Dual line plots (Current + Z Topography)
        plots = QVBoxLayout()
        plots.setSpacing(6)
        self.plot_i = self._make_plot("线扫隧穿电流 (nA)", "位置 (DAC code)")
        self.curve_i = self.plot_i.plot([], [], pen=pg.mkPen(color=(220, 38, 38), width=2))

        self.plot_z = self._make_plot("线扫 Z 形貌 (code)", "位置 (DAC code)")
        self.curve_z = self.plot_z.plot([], [], pen=pg.mkPen(color=(2, 132, 199), width=2))

        plots.addWidget(self.plot_i, 1)
        plots.addWidget(self.plot_z, 1)
        root.addLayout(plots, 3)

        # Right: Line Test controls (Dimsmary Line Scan tab)
        right = QVBoxLayout()
        right.setSpacing(8)

        box = QGroupBox("单线扫描参数 (Line Test)")
        g = QGridLayout(box)

        axis_row = QHBoxLayout()
        self.rb_x = QRadioButton("X 轴")
        self.rb_y = QRadioButton("Y 轴")
        self.rb_x.setChecked(True)
        self._axis_grp = QButtonGroup(self)
        self._axis_grp.addButton(self.rb_x)
        self._axis_grp.addButton(self.rb_y)
        axis_row.addWidget(self.rb_x)
        axis_row.addWidget(self.rb_y)
        g.addWidget(QLabel("扫描方向:"), 0, 0)
        g.addLayout(axis_row, 0, 1, 1, 3)

        g.addWidget(QLabel("原点 X (code):"), 1, 0)
        self.spin_ox = QSpinBox()
        self.spin_ox.setRange(0, 65535)
        self.spin_ox.setValue(32768)
        g.addWidget(self.spin_ox, 1, 1)

        g.addWidget(QLabel("原点 Y (code):"), 1, 2)
        self.spin_oy = QSpinBox()
        self.spin_oy.setRange(0, 65535)
        self.spin_oy.setValue(32768)
        g.addWidget(self.spin_oy, 1, 3)

        g.addWidget(QLabel("跨度 (code):"), 2, 0)
        self.spin_span = QSpinBox()
        self.spin_span.setRange(-32768, 32768)
        self.spin_span.setValue(2000)
        g.addWidget(self.spin_span, 2, 1)

        g.addWidget(QLabel("点数:"), 2, 2)
        self.spin_pts = QSpinBox()
        self.spin_pts.setRange(2, 512)
        self.spin_pts.setValue(64)
        g.addWidget(self.spin_pts, 2, 3)

        g.addWidget(QLabel("每点采样组数:"), 3, 0)
        self.spin_samples = QSpinBox()
        self.spin_samples.setRange(1, 128)
        self.spin_samples.setValue(4)
        g.addWidget(self.spin_samples, 3, 1)

        self.lbl_mode = QLabel("模式: 按当前 PID 状态 (CH/CC)")
        self.lbl_mode.setObjectName("mutedLabel")
        g.addWidget(self.lbl_mode, 3, 2, 1, 2)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        g.addWidget(self.progress, 4, 0, 1, 4)

        btns = QHBoxLayout()
        self.btn_start = QPushButton("开始线扫")
        self.btn_start.setObjectName("primaryButton")
        self.btn_stop = QPushButton("中止")
        self.btn_stop.setObjectName("dangerButton")
        self.btn_save = QPushButton("保存 CSV")
        btns.addWidget(self.btn_start, 2)
        btns.addWidget(self.btn_stop, 1)
        btns.addWidget(self.btn_save, 1)
        g.addLayout(btns, 5, 0, 1, 4)

        right.addWidget(box)
        right.addStretch()
        root.addLayout(right, 2)

        self.btn_start.clicked.connect(self._start_line)
        self.btn_stop.clicked.connect(self._stop_line)
        self.btn_save.clicked.connect(self._save_csv)
        self.device.scan_progress.connect(self._on_progress)
        self.device.scan_updated.connect(self._on_updated)
        self.device.scan_finished.connect(self._on_finished)
        self.apply_theme(dark=False)

    @staticmethod
    def _make_plot(ylabel: str, xlabel: str) -> pg.PlotWidget:
        pw = pg.PlotWidget()
        pw.showGrid(x=True, y=True, alpha=0.25)
        pw.getAxis("left").enableAutoSIPrefix(False)
        pw.getAxis("bottom").enableAutoSIPrefix(False)
        pw.setLabel("left", ylabel)
        pw.setLabel("bottom", xlabel)
        return pw

    def apply_theme(self, dark: bool) -> None:
        bg = "#161b22" if dark else "#ffffff"
        fg = "#cbd5e1" if dark else "#334155"
        for pw in (self.plot_i, self.plot_z):
            pw.setBackground(bg)
            pw.getAxis("left").setTextPen(fg)
            pw.getAxis("bottom").setTextPen(fg)

    def _start_line(self) -> None:
        if not self.device.is_connected:
            QMessageBox.warning(self, "未连接", "请先连接设备。")
            return
        ox = self.spin_ox.value()
        oy = self.spin_oy.value()
        span = self.spin_span.value()
        pts = self.spin_pts.value()
        if self.rb_x.isChecked():
            x0, x1 = ox, max(0, min(65535, ox + span))
            y0, y1 = oy, oy
            nx, ny = pts, 1
        else:
            x0, x1 = ox, ox
            y0, y1 = oy, max(0, min(65535, oy + span))
            nx, ny = 1, pts

        z_now = self.device.last_sample.dac[2] if self.device.last_sample else 32768
        try:
            for xv in (x0, x1):
                for yv in (y0, y1):
                    HardwareConverter.check_rails(xv, yv, z_now)
            self._listening = True
            self.progress.setValue(0)
            self.device.start_scan(x0, x1, nx, y0, y1, ny, self.spin_samples.value())
            self.device.log_message.emit("LineScan", f"启动线扫: X[{x0}..{x1}]({nx}) Y[{y0}..{y1}]({ny})")
        except Exception as exc:
            self._listening = False
            QMessageBox.warning(self, "线扫启动失败", str(exc))

    def _stop_line(self) -> None:
        self._listening = False
        self.device.emergency_stop()

    def _render_transfer(self, tx: ScanTransfer) -> None:
        n = min(len(tx.z), len(tx.adc))
        if n == 0:
            return
        range_idx = self.device.last_sample.range_idx if self.device.last_sample else 3
        total = max(1, tx.total)
        if tx.nx > 1:
            xs_full = np.linspace(tx.x0, tx.x1, total)
        else:
            xs_full = np.linspace(tx.y0, tx.y1, total)
        self._line_x = xs_full[:n].tolist()
        self._line_z = list(tx.z[:n])
        self._line_i = [
            self.device.converter.adc_code_to_current_na(a, range_idx, demo=self.device.demo_mode)
            for a in tx.adc[:n]
        ]
        self.curve_i.setData(self._line_x, self._line_i)
        self.curve_z.setData(self._line_x, self._line_z)

    def _on_progress(self, done: int, total: int) -> None:
        if self._listening and total > 0:
            self.progress.setValue(min(100, int(done * 100 / total)))

    def _on_updated(self, tx: ScanTransfer) -> None:
        if self._listening and (tx.nx == 1 or tx.ny == 1):
            self._render_transfer(tx)

    def _on_finished(self, tx: ScanTransfer) -> None:
        if self._listening and (tx.nx == 1 or tx.ny == 1):
            self._listening = False
            self.progress.setValue(100)
            self._render_transfer(tx)
            self.device.log_message.emit("LineScan", f"线扫完成 ({len(self._line_i)} 点)")

    def _save_csv(self) -> None:
        if not self._line_x:
            QMessageBox.information(self, "无数据", "尚无线扫数据。")
            return
        out_dir = Path(__file__).resolve().parent.parent / "data"
        out_dir.mkdir(exist_ok=True)
        default = out_dir / f"LineScan_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "保存线扫 CSV", str(default), "CSV Files (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["pos_code", "z_code", "current_nA"])
            for x, z, cur in zip(self._line_x, self._line_z, self._line_i):
                w.writerow([f"{x:.2f}", z, f"{cur:.6f}"])
        self.device.log_message.emit("LineScan", f"线扫数据已保存: {path}")

    def get_config(self) -> dict:
        return {
            "ox": self.spin_ox.value(),
            "oy": self.spin_oy.value(),
            "span": self.spin_span.value(),
            "pts": self.spin_pts.value(),
            "samples": self.spin_samples.value(),
            "axis": "X" if self.rb_x.isChecked() else "Y",
        }

    def load_config(self, cfg: dict) -> None:
        self.spin_ox.setValue(int(cfg.get("ox", 32768)))
        self.spin_oy.setValue(int(cfg.get("oy", 32768)))
        self.spin_span.setValue(int(cfg.get("span", 2000)))
        self.spin_pts.setValue(int(cfg.get("pts", 64)))
        self.spin_samples.setValue(int(cfg.get("samples", 4)))
        self.rb_x.setChecked(cfg.get("axis", "X") == "X")
        self.rb_y.setChecked(cfg.get("axis", "X") != "X")
