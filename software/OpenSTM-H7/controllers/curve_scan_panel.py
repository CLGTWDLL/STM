"""Tab 1: Curve Test (D-I / I-Z and Bias / I-V spectroscopy, Dimsmary CurveScanController)."""

from __future__ import annotations

import csv
import math
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.converter import HardwareConverter
from core.protocol import DacChannel, IvTransfer
from core.transport import H7Device


class CurveScanPanel(QWidget):
    def __init__(self, device: H7Device, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.device = device

        # Accurate Z-confirmed I-Z state machine
        self._iz_running = False
        self._iz_targets: list[int] = []
        self._iz_cursor = 0
        self._iz_start_z = 32768
        self._iz_sent_at = 0.0
        self._iz_matched_at: float | None = None
        self._iz_z: list[int] = []
        self._iz_i: list[float] = []
        self._iz_timer = QTimer(self)
        self._iz_timer.setInterval(15)
        self._iz_timer.timeout.connect(self._iz_poll)

        self._iv_bias_mv: list[float] = []
        self._iv_i_na: list[float] = []

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # ================= LEFT: Plots (Dimsmary graphWidget_4 & 5) =================
        plots_col = QVBoxLayout()
        plots_col.setSpacing(6)
        self.plot_top = self._make_plot("I–Z / I–V 电流 (nA)", "Z (code) / Bias (mV)")
        self.curve_main = self.plot_top.plot([], [], pen=pg.mkPen(color=(220, 38, 38), width=2))

        self.plot_bot = self._make_plot("ln(|I|) / dI/dV (nS)", "Z (code) / Bias (mV)")
        self.curve_sub = self.plot_bot.plot([], [], pen=pg.mkPen(color=(37, 99, 235), width=2))
        self.curve_fit = self.plot_bot.plot(
            [], [], pen=pg.mkPen(color=(22, 163, 74), width=1.6, style=Qt.PenStyle.DashLine)
        )
        plots_col.addWidget(self.plot_top, 1)
        plots_col.addWidget(self.plot_bot, 1)
        root.addLayout(plots_col, 3)

        # ================= RIGHT: D-I Test + Bias Test Controls =================
        ctrl_col = QVBoxLayout()
        ctrl_col.setSpacing(8)

        # D-I (I-Z) Test Box
        iz_box = QGroupBox("D–I / I–Z 距离-电流扫描")
        ig = QGridLayout(iz_box)
        ig.setVerticalSpacing(5)

        ig.addWidget(QLabel("起始 Z (code):"), 0, 0)
        self.spin_iz_start = QSpinBox()
        self.spin_iz_start.setRange(0, 65535)
        self.spin_iz_start.setValue(20000)
        ig.addWidget(self.spin_iz_start, 0, 1)

        ig.addWidget(QLabel("终止 Z (code):"), 0, 2)
        self.spin_iz_end = QSpinBox()
        self.spin_iz_end.setRange(0, 65535)
        self.spin_iz_end.setValue(46000)
        ig.addWidget(self.spin_iz_end, 0, 3)

        ig.addWidget(QLabel("步长 (code):"), 1, 0)
        self.spin_iz_step = QSpinBox()
        self.spin_iz_step.setRange(1, 5000)
        self.spin_iz_step.setValue(200)
        ig.addWidget(self.spin_iz_step, 1, 1)

        ig.addWidget(QLabel("驻留 (ms):"), 1, 2)
        self.spin_iz_dwell = QSpinBox()
        self.spin_iz_dwell.setRange(20, 2000)
        self.spin_iz_dwell.setValue(50)
        ig.addWidget(self.spin_iz_dwell, 1, 3)

        ig.addWidget(QLabel("过流停止 (nA):"), 2, 0)
        self.spin_iz_stop_na = QDoubleSpinBox()
        self.spin_iz_stop_na.setRange(0.1, 45.0)
        self.spin_iz_stop_na.setDecimals(2)
        self.spin_iz_stop_na.setValue(4.0)
        ig.addWidget(self.spin_iz_stop_na, 2, 1)

        self.chk_iz_retract = QCheckBox("结束后退回起始 Z")
        self.chk_iz_retract.setChecked(True)
        ig.addWidget(self.chk_iz_retract, 2, 2, 1, 2)

        self.lbl_iz_meta = QLabel("步长: — | ETA: —")
        self.lbl_iz_meta.setObjectName("mutedLabel")
        ig.addWidget(self.lbl_iz_meta, 3, 0, 1, 4)

        self.lbl_iz_fit = QLabel("ln|I| 拟合: —")
        self.lbl_iz_fit.setObjectName("mutedLabel")
        ig.addWidget(self.lbl_iz_fit, 4, 0, 1, 4)

        iz_btns = QHBoxLayout()
        self.btn_iz_start = QPushButton("开始 I–Z")
        self.btn_iz_start.setObjectName("primaryButton")
        self.btn_iz_save = QPushButton("保存 I–Z CSV")
        iz_btns.addWidget(self.btn_iz_start, 2)
        iz_btns.addWidget(self.btn_iz_save, 1)
        ig.addLayout(iz_btns, 5, 0, 1, 4)
        ctrl_col.addWidget(iz_box)

        # Bias (I-V) Test Box
        iv_box = QGroupBox("Bias / I–V 扫描隧道谱 (硬件原生)")
        bg = QGridLayout(iv_box)
        bg.setVerticalSpacing(5)

        bg.addWidget(QLabel("起始偏压 (mV):"), 0, 0)
        self.spin_iv_start = QDoubleSpinBox()
        self.spin_iv_start.setRange(-9500.0, 9500.0)
        self.spin_iv_start.setValue(-500.0)
        bg.addWidget(self.spin_iv_start, 0, 1)

        bg.addWidget(QLabel("终止偏压 (mV):"), 0, 2)
        self.spin_iv_end = QDoubleSpinBox()
        self.spin_iv_end.setRange(-9500.0, 9500.0)
        self.spin_iv_end.setValue(500.0)
        bg.addWidget(self.spin_iv_end, 0, 3)

        bg.addWidget(QLabel("步长 (code):"), 1, 0)
        self.spin_iv_step = QSpinBox()
        self.spin_iv_step.setRange(1, 4096)
        self.spin_iv_step.setValue(32)
        bg.addWidget(self.spin_iv_step, 1, 1)

        bg.addWidget(QLabel("每点采样:"), 1, 2)
        self.spin_iv_samples = QSpinBox()
        self.spin_iv_samples.setRange(1, 256)
        self.spin_iv_samples.setValue(4)
        bg.addWidget(self.spin_iv_samples, 1, 3)

        self.chk_iv_bipolar = QCheckBox("对称双极性 (-End ~ +End)")
        bg.addWidget(self.chk_iv_bipolar, 2, 0, 1, 2)
        self.lbl_iv_meta = QLabel("步长: —")
        self.lbl_iv_meta.setObjectName("mutedLabel")
        bg.addWidget(self.lbl_iv_meta, 2, 2, 1, 2)

        iv_btns = QHBoxLayout()
        self.btn_iv_start = QPushButton("开始 I–V")
        self.btn_iv_start.setObjectName("primaryButton")
        self.btn_iv_save = QPushButton("保存 I–V CSV")
        iv_btns.addWidget(self.btn_iv_start, 2)
        iv_btns.addWidget(self.btn_iv_save, 1)
        bg.addLayout(iv_btns, 3, 0, 1, 4)
        ctrl_col.addWidget(iv_box)
        ctrl_col.addStretch()

        root.addLayout(ctrl_col, 2)

        # Bindings
        for w in (self.spin_iz_start, self.spin_iz_end, self.spin_iz_step, self.spin_iz_dwell):
            w.valueChanged.connect(self._update_iz_meta)
        self.spin_iv_step.valueChanged.connect(self._update_iv_meta)
        self.spin_iv_end.valueChanged.connect(self._sync_bipolar)
        self.chk_iv_bipolar.toggled.connect(self._sync_bipolar)

        self.btn_iz_start.clicked.connect(self._toggle_iz)
        self.btn_iz_save.clicked.connect(self._save_iz)
        self.btn_iv_start.clicked.connect(self._start_iv)
        self.btn_iv_save.clicked.connect(self._save_iv)
        self.device.iv_finished.connect(self.on_iv_finished)

        self._update_iz_meta()
        self._update_iv_meta()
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
        for pw in (self.plot_top, self.plot_bot):
            pw.setBackground(bg)
            pw.getAxis("left").setTextPen(fg)
            pw.getAxis("bottom").setTextPen(fg)

    def _update_iz_meta(self) -> None:
        span = abs(self.spin_iz_end.value() - self.spin_iz_start.value())
        step = max(1, self.spin_iz_step.value())
        pts = 1 + math.ceil(span / step)
        step_mv = HardwareConverter.single_step_dac_mv(step)
        eta_s = pts * (self.spin_iz_dwell.value() + 20) / 1000.0
        self.lbl_iz_meta.setText(f"步长 {step_mv:.2f} mV · 共 {pts} 点 · 预计 {eta_s:.1f}s")

    def _update_iv_meta(self) -> None:
        mv = HardwareConverter.single_step_dac_mv(self.spin_iv_step.value())
        self.lbl_iv_meta.setText(f"步长约 {mv:.2f} mV/点")

    def _sync_bipolar(self) -> None:
        if self.chk_iv_bipolar.isChecked():
            end_v = abs(self.spin_iv_end.value())
            self.spin_iv_start.setEnabled(False)
            self.spin_iv_start.setValue(-end_v)
        else:
            self.spin_iv_start.setEnabled(True)

    # --- Accurate Z-confirmed I-Z sweep ---

    def _toggle_iz(self) -> None:
        if self._iz_running:
            self._finish_iz("用户中止")
            return
        if not self.device.is_connected:
            QMessageBox.warning(self, "未连接", "请先连接设备。")
            return
        if self.device.last_sample and self.device.last_sample.state == 4:
            ans = QMessageBox.question(
                self,
                "PID 正在运行",
                "当前恒流 PID 处于开启状态，固件不允许手动步进 Z。\n是否先关闭 PID 再开始 I–Z 扫描？",
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            self.device.configure_pid(0.0, 0.0, 0.0, 0, False)

        z0 = self.spin_iz_start.value()
        z1 = self.spin_iz_end.value()
        step = self.spin_iz_step.value()
        if z0 == z1:
            QMessageBox.warning(self, "参数无效", "起始 Z 与终止 Z 不能相同。")
            return
        direction = 1 if z1 > z0 else -1
        pts = list(range(z0, z1, direction * step))
        if not pts or pts[-1] != z1:
            pts.append(z1)

        self._iz_targets = pts
        self._iz_cursor = 0
        self._iz_start_z = z0
        self._iz_z.clear()
        self._iz_i.clear()
        self.plot_top.setLabel("left", "I–Z 电流 (nA)")
        self.plot_top.setLabel("bottom", "Z (code)")
        self.plot_bot.setLabel("left", "ln(|I| / 1 nA)")
        self.plot_bot.setLabel("bottom", "Z (code)")
        self.curve_main.setData([], [])
        self.curve_sub.setData([], [])
        self.curve_fit.setData([], [])
        self.lbl_iz_fit.setText("I–Z 扫描进行中...")

        self._iz_running = True
        self.btn_iz_start.setText("停止 I–Z")
        self.device.log_message.emit("Curve", f"开始 I–Z 扫描: Z {z0} → {z1} (步长 {step}, 共 {len(pts)} 点)")

        if not self._send_iz_target(self._iz_targets[0]):
            return
        self._iz_timer.start()

    def _send_iz_target(self, target_z: int) -> bool:
        try:
            self.device.set_dac_one(DacChannel.Z, target_z)
        except Exception as exc:
            self._finish_iz(f"写入 Z 被拦截: {exc}")
            return False
        self._iz_sent_at = time.monotonic()
        self._iz_matched_at = None
        return True

    def _iz_poll(self) -> None:
        if not self._iz_running or not self.device.is_connected:
            self._finish_iz("连接断开")
            return
        sample = self.device.last_sample
        if sample is None:
            return
        target_z = self._iz_targets[self._iz_cursor]
        now = time.monotonic()

        # Wait until telemetry confirms H7 has actually updated DAC_Z (or 0.4s safety timeout)
        if self._iz_matched_at is None:
            if sample.dac[2] == target_z or (now - self._iz_sent_at) >= 0.4:
                self._iz_matched_at = now
            return

        # Wait configured dwell after Z settles
        if (now - self._iz_matched_at) * 1000.0 < self.spin_iz_dwell.value():
            return

        if sample.valid:
            i_na = self.device.converter.adc_code_to_current_na(
                sample.measured_code, sample.range_idx, demo=self.device.demo_mode
            )
            self._iz_z.append(target_z)
            self._iz_i.append(i_na)
            self._refresh_iz_plots()

            if abs(i_na) >= self.spin_iz_stop_na.value():
                self._finish_iz(f"触发过流停止 |I|={abs(i_na):.3f} nA")
                return

        self._iz_cursor += 1
        if self._iz_cursor >= len(self._iz_targets):
            self._finish_iz("扫描完成")
            return
        self._send_iz_target(self._iz_targets[self._iz_cursor])

    def _refresh_iz_plots(self) -> None:
        self.curve_main.setData(self._iz_z, self._iz_i)
        ln_x, ln_y = [], []
        for z, cur in zip(self._iz_z, self._iz_i):
            if abs(cur) >= 0.02:
                ln_x.append(z)
                ln_y.append(math.log(abs(cur)))
        self.curve_sub.setData(ln_x, ln_y)

        if len(ln_x) >= 5:
            xa = np.asarray(ln_x, dtype=float)
            ya = np.asarray(ln_y, dtype=float)
            slope, intercept = np.polyfit(xa, ya, 1)
            pred = slope * xa + intercept
            ss_res = float(np.sum((ya - pred) ** 2))
            ss_tot = float(np.sum((ya - np.mean(ya)) ** 2))
            r2 = 1.0 - ss_res / ss_tot if ss_tot > 1e-12 else 0.0
            self.curve_fit.setData(xa.tolist(), pred.tolist())
            self.lbl_iz_fit.setText(f"ln|I| 拟合: R²={r2:.4f}, k={slope:.5f}/code ({len(ln_x)} 点)")
        else:
            self.curve_fit.setData([], [])
            self.lbl_iz_fit.setText("ln|I| 拟合: 有效点不足 (<5)")

    def _finish_iz(self, reason: str) -> None:
        self._iz_timer.stop()
        self._iz_running = False
        self.btn_iz_start.setText("开始 I–Z")
        self.device.log_message.emit("Curve", f"I–Z 扫描结束 ({reason})，采集 {len(self._iz_z)} 点")
        if self.chk_iz_retract.isChecked() and self.device.is_connected:
            try:
                self.device.set_dac_one(DacChannel.Z, self._iz_start_z)
            except Exception:
                pass

    def _save_iz(self) -> None:
        if not self._iz_z:
            QMessageBox.information(self, "无数据", "尚无 I–Z 扫描数据。")
            return
        out_dir = Path(__file__).resolve().parent.parent / "data"
        out_dir.mkdir(exist_ok=True)
        default = out_dir / f"IZ_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "导出 I–Z CSV", str(default), "CSV Files (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["z_code", "z_volts", "current_nA", "ln_abs_current"])
            for z, cur in zip(self._iz_z, self._iz_i):
                ln_val = f"{math.log(abs(cur)):.6f}" if abs(cur) > 1e-6 else ""
                w.writerow([z, f"{HardwareConverter.dac_code_to_volts(z):.6f}", f"{cur:.6f}", ln_val])
        self.device.log_message.emit("Curve", f"I–Z 已保存: {path}")

    # --- Native hardware I-V sweep ---

    def _start_iv(self) -> None:
        if not self.device.is_connected:
            QMessageBox.warning(self, "未连接", "请先连接设备。")
            return
        try:
            start_code = HardwareConverter.sample_bias_mv_to_dac_code(self.spin_iv_start.value())
            end_code = HardwareConverter.sample_bias_mv_to_dac_code(self.spin_iv_end.value())
            if start_code == end_code:
                raise ValueError("起始与终止偏压不能相同")
            self.device.start_iv(start_code, end_code, self.spin_iv_step.value(), self.spin_iv_samples.value())
            self.device.log_message.emit(
                "Curve", f"启动硬件 I–V 扫描: {self.spin_iv_start.value():+.1f} → {self.spin_iv_end.value():+.1f} mV"
            )
        except Exception as exc:
            QMessageBox.warning(self, "启动 I–V 失败", str(exc))

    def on_iv_finished(self, tx: IvTransfer) -> None:
        range_idx = self.device.last_sample.range_idx if self.device.last_sample else 3
        self._iv_bias_mv = [HardwareConverter.dac_code_to_sample_bias_mv(c) for c in tx.bias_codes]
        self._iv_i_na = [
            self.device.converter.adc_code_to_current_na(a, range_idx, demo=self.device.demo_mode)
            for a in tx.adc_codes
        ]
        order = np.argsort(self._iv_bias_mv)
        vs = np.asarray(self._iv_bias_mv)[order]
        is_ = np.asarray(self._iv_i_na)[order]

        self.plot_top.setLabel("left", "I–V 隧穿电流 (nA)")
        self.plot_top.setLabel("bottom", "样品偏压 (mV)")
        self.plot_bot.setLabel("left", "微分电导 dI/dV (nS)")
        self.plot_bot.setLabel("bottom", "样品偏压 (mV)")
        self.curve_main.setData(vs.tolist(), is_.tolist())
        self.curve_fit.setData([], [])
        if len(vs) >= 3:
            dv_v = np.gradient(vs / 1000.0)
            di_na = np.gradient(is_)
            with np.errstate(divide="ignore", invalid="ignore"):
                didv = np.where(np.abs(dv_v) > 1e-9, di_na / dv_v, 0.0)
            self.curve_sub.setData(vs.tolist(), didv.tolist())
        self.device.log_message.emit("Curve", f"I–V 扫描完成，共 {len(self._iv_bias_mv)} 点")

    def _save_iv(self) -> None:
        if not self._iv_bias_mv:
            QMessageBox.information(self, "无数据", "尚无 I–V 扫描数据。")
            return
        out_dir = Path(__file__).resolve().parent.parent / "data"
        out_dir.mkdir(exist_ok=True)
        default = out_dir / f"IV_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "导出 I–V CSV", str(default), "CSV Files (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["sample_bias_mV", "current_nA"])
            for v, cur in zip(self._iv_bias_mv, self._iv_i_na):
                w.writerow([f"{v:.4f}", f"{cur:.6f}"])
        self.device.log_message.emit("Curve", f"I–V 已保存: {path}")

    def get_config(self) -> dict:
        return {
            "iz_start": self.spin_iz_start.value(),
            "iz_end": self.spin_iz_end.value(),
            "iz_step": self.spin_iz_step.value(),
            "iz_dwell": self.spin_iz_dwell.value(),
            "iz_stop_na": self.spin_iz_stop_na.value(),
            "iv_start_mv": self.spin_iv_start.value(),
            "iv_end_mv": self.spin_iv_end.value(),
            "iv_step": self.spin_iv_step.value(),
            "iv_samples": self.spin_iv_samples.value(),
            "iv_bipolar": self.chk_iv_bipolar.isChecked(),
        }

    def load_config(self, cfg: dict) -> None:
        self.spin_iz_start.setValue(int(cfg.get("iz_start", 20000)))
        self.spin_iz_end.setValue(int(cfg.get("iz_end", 46000)))
        self.spin_iz_step.setValue(int(cfg.get("iz_step", 200)))
        self.spin_iz_dwell.setValue(int(cfg.get("iz_dwell", 50)))
        self.spin_iz_stop_na.setValue(float(cfg.get("iz_stop_na", 4.0)))
        self.spin_iv_start.setValue(float(cfg.get("iv_start_mv", -500.0)))
        self.spin_iv_end.setValue(float(cfg.get("iv_end_mv", 500.0)))
        self.spin_iv_step.setValue(int(cfg.get("iv_step", 32)))
        self.spin_iv_samples.setValue(int(cfg.get("iv_samples", 4)))
        self.chk_iv_bipolar.setChecked(bool(cfg.get("iv_bipolar", False)))
