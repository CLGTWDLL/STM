"""Tab 5: Centralized Settings, Z-Polarity & Protection Config, PID tuning, Waveform, and Self-Test."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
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

from core.protocol import CtrlFlag, SelfTestReport, WaveMode
from core.transport import H7Device


class SettingsPanel(QWidget):
    """Unified Settings tab: AD/DA cal, Z polarity & protection flags, PID/Approach, Waveform, Self-Test."""

    def __init__(self, device: H7Device, monitor_band, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.device = device
        self.monitor_band = monitor_band

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # ================= Column 1: AD/DA & Z-Axis / Protection Policy =================
        col1 = QVBoxLayout()

        ctrl_box = QGroupBox("Z 轴物理方向与保护策略（实时下发 H7，无需重烧）")
        cg = QGridLayout(ctrl_box)
        cg.setVerticalSpacing(5)

        cg.addWidget(QLabel("Z 物理方向:"), 0, 0)
        self.combo_z_pol = QComboBox()
        self.combo_z_pol.addItem("+1（Z 增大靠近，减小回撤）", 1)
        self.combo_z_pol.addItem("-1（Z 减小靠近，增大回撤）", -1)
        cg.addWidget(self.combo_z_pol, 0, 1, 1, 2)

        cg.addWidget(QLabel("Z 下限 / 上限:"), 1, 0)
        self.spin_z_min = QSpinBox()
        self.spin_z_min.setRange(0, 65534)
        self.spin_z_min.setValue(10000)
        self.spin_z_max = QSpinBox()
        self.spin_z_max.setRange(1, 65535)
        self.spin_z_max.setValue(50000)
        cg.addWidget(self.spin_z_min, 1, 1)
        cg.addWidget(self.spin_z_max, 1, 2)

        preset_row = QHBoxLayout()
        self.btn_z_std = QPushButton("标准 10k–50k")
        self.btn_z_full = QPushButton("全行程 0–65535")
        self.btn_apply_ctrl = QPushButton("应用到 H7")
        self.btn_apply_ctrl.setObjectName("primaryButton")
        preset_row.addWidget(self.btn_z_std)
        preset_row.addWidget(self.btn_z_full)
        preset_row.addWidget(self.btn_apply_ctrl)
        cg.addLayout(preset_row, 2, 0, 1, 3)

        self.chk_base_check = QCheckBox("回缩基线偏移检查 (≥50% 目标中止)")
        self.chk_base_check.setChecked(True)
        self.chk_pol_check = QCheckBox("定点确认极性一致性检查")
        self.chk_pol_check.setChecked(True)
        self.chk_loss_retract = QCheckBox("恒流掉至一半超 0.5 s 自动回撤")
        self.chk_loss_retract.setChecked(True)
        self.chk_dac_alert = QCheckBox("DAC_ALERT 供电/欠压硬保护 (PG1 飞线至 AD5761R 1脚)")
        self.chk_dac_alert.setChecked(False)
        cg.addWidget(self.chk_base_check, 3, 0, 1, 3)
        cg.addWidget(self.chk_pol_check, 4, 0, 1, 3)
        cg.addWidget(self.chk_loss_retract, 5, 0, 1, 3)
        cg.addWidget(self.chk_dac_alert, 6, 0, 1, 3)
        col1.addWidget(ctrl_box)

        adda_box = QGroupBox("AD/DA 与监控设置")
        ag = QGridLayout(adda_box)
        ag.setVerticalSpacing(4)
        ag.addWidget(QLabel("遥测帧率 (Hz):"), 0, 0)
        self.spin_hz = QSpinBox()
        self.spin_hz.setRange(1, 100)
        self.spin_hz.setValue(50)
        self.btn_apply_hz = QPushButton("应用")
        ag.addWidget(self.spin_hz, 0, 1)
        ag.addWidget(self.btn_apply_hz, 0, 2)

        ag.addWidget(QLabel("曲线点数 / 前放(MΩ):"), 1, 0)
        self.spin_points = QSpinBox()
        self.spin_points.setRange(50, 5000)
        self.spin_points.setSingleStep(50)
        self.spin_points.setValue(300)
        self.spin_rmohm = QDoubleSpinBox()
        self.spin_rmohm.setRange(1.0, 10000.0)
        self.spin_rmohm.setDecimals(1)
        self.spin_rmohm.setValue(100.0)
        ag.addWidget(self.spin_points, 1, 1)
        ag.addWidget(self.spin_rmohm, 1, 2)

        ag.addWidget(QLabel("电流手动偏置 (nA):"), 2, 0)
        self.spin_i_offset = QDoubleSpinBox()
        self.spin_i_offset.setRange(-10.0, 10.0)
        self.spin_i_offset.setDecimals(4)
        self.spin_i_offset.setValue(0.0)
        ag.addWidget(self.spin_i_offset, 2, 1, 1, 2)

        self.chk_h2_cal = QCheckBox("启用 H2 四档接地零偏校正")
        self.chk_h2_cal.setChecked(True)
        self.chk_raw = QCheckBox("显示单次转换原码（关闭则用 Q16.16 平均）")
        ag.addWidget(self.chk_h2_cal, 3, 0, 1, 3)
        ag.addWidget(self.chk_raw, 4, 0, 1, 3)
        col1.addWidget(adda_box)
        col1.addStretch()
        root.addLayout(col1, 1)

        # ================= Column 2: PID & Approach Detailed Settings =================
        col2 = QVBoxLayout()
        pid_box = QGroupBox("PID（19-bit 对数刻度）与步进逼近参数")
        pg = QGridLayout(pid_box)

        pg.addWidget(QLabel("PID Kp (默认 0.05):"), 0, 0)
        self.spin_kp = QDoubleSpinBox()
        self.spin_kp.setRange(0.0, 100.0)
        self.spin_kp.setDecimals(4)
        self.spin_kp.setSingleStep(0.01)
        self.spin_kp.setValue(0.05)
        pg.addWidget(self.spin_kp, 0, 1)

        pg.addWidget(QLabel("PID Ki (默认 0.02):"), 1, 0)
        self.spin_ki = QDoubleSpinBox()
        self.spin_ki.setRange(0.0, 100.0)
        self.spin_ki.setDecimals(4)
        self.spin_ki.setSingleStep(0.005)
        self.spin_ki.setValue(0.02)
        pg.addWidget(self.spin_ki, 1, 1)

        pg.addWidget(QLabel("PID Kd (默认 0.001):"), 2, 0)
        self.spin_kd = QDoubleSpinBox()
        self.spin_kd.setRange(0.0, 100.0)
        self.spin_kd.setDecimals(4)
        self.spin_kd.setSingleStep(0.001)
        self.spin_kd.setValue(0.001)
        pg.addWidget(self.spin_kd, 2, 1)

        pg.addWidget(QLabel("步进进给方向:"), 3, 0)
        self.combo_dir = QComboBox()
        self.combo_dir.addItem("正向 (+1)", 1)
        self.combo_dir.addItem("反向 (-1)", -1)
        pg.addWidget(self.combo_dir, 3, 1)

        pg.addWidget(QLabel("每批半步数:"), 4, 0)
        self.spin_batch = QSpinBox()
        self.spin_batch.setRange(1, 500)
        self.spin_batch.setValue(1)
        pg.addWidget(self.spin_batch, 4, 1)

        pg.addWidget(QLabel("最大步数预算:"), 5, 0)
        self.spin_max_steps = QSpinBox()
        self.spin_max_steps.setRange(1, 200000)
        self.spin_max_steps.setValue(16)
        pg.addWidget(self.spin_max_steps, 5, 1)

        pg.addWidget(QLabel("单步通电 (ms):"), 6, 0)
        self.spin_hold_ms = QSpinBox()
        self.spin_hold_ms.setRange(5, 50)
        self.spin_hold_ms.setValue(15)
        pg.addWidget(self.spin_hold_ms, 6, 1)

        pg.addWidget(QLabel("快捷步进间隔 (µs):"), 7, 0)
        self.spin_quick_delay = QSpinBox()
        self.spin_quick_delay.setRange(900, 65535)
        self.spin_quick_delay.setValue(2000)
        pg.addWidget(self.spin_quick_delay, 7, 1)
        col2.addWidget(pid_box)
        col2.addStretch()
        root.addLayout(col2, 1)

        # ================= Column 3: Waveform Generator & Self-Test =================
        col3 = QVBoxLayout()
        wave_box = QGroupBox("压电测试波形发生器")
        wg = QGridLayout(wave_box)
        wg.addWidget(QLabel("通道:"), 0, 0)
        self.combo_wave_ch = QComboBox()
        self.combo_wave_ch.addItems(["X", "Y", "Z", "BIAS"])
        self.combo_wave_ch.setCurrentIndex(2)
        wg.addWidget(self.combo_wave_ch, 0, 1)

        wg.addWidget(QLabel("波形:"), 0, 2)
        self.combo_wave_mode = QComboBox()
        self.combo_wave_mode.addItems(["锯齿波", "三角波", "正弦波"])
        wg.addWidget(self.combo_wave_mode, 0, 3)

        wg.addWidget(QLabel("频率 (Hz):"), 1, 0)
        self.spin_wave_freq = QSpinBox()
        self.spin_wave_freq.setRange(1, 500)
        self.spin_wave_freq.setValue(20)
        wg.addWidget(self.spin_wave_freq, 1, 1)

        wg.addWidget(QLabel("幅值 (mV):"), 1, 2)
        self.spin_wave_amp = QSpinBox()
        self.spin_wave_amp.setRange(10, 9000)
        self.spin_wave_amp.setSingleStep(100)
        self.spin_wave_amp.setValue(2000)
        wg.addWidget(self.spin_wave_amp, 1, 3)

        wg.addWidget(QLabel("偏置 (mV):"), 2, 0)
        self.spin_wave_off = QSpinBox()
        self.spin_wave_off.setRange(-9000, 9000)
        self.spin_wave_off.setValue(0)
        wg.addWidget(self.spin_wave_off, 2, 1)

        self.btn_wave_start = QPushButton("启动波形")
        self.btn_wave_stop = QPushButton("停止波形")
        wg.addWidget(self.btn_wave_start, 2, 2)
        wg.addWidget(self.btn_wave_stop, 2, 3)
        col3.addWidget(wave_box)

        test_box = QGroupBox("硬件自检 (ADS8685 / AD5761R / 电机)")
        tl = QVBoxLayout(test_box)
        tr = QHBoxLayout()
        self.chk_test_adc = QCheckBox("ADC")
        self.chk_test_adc.setChecked(True)
        self.chk_test_dac = QCheckBox("DAC (归零)")
        self.chk_test_motor = QCheckBox("电机 (往返4步)")
        self.btn_run_test = QPushButton("执行自检")
        tr.addWidget(self.chk_test_adc)
        tr.addWidget(self.chk_test_dac)
        tr.addWidget(self.chk_test_motor)
        tr.addStretch()
        tr.addWidget(self.btn_run_test)
        tl.addLayout(tr)
        self.lbl_test = QLabel("尚未执行自检")
        self.lbl_test.setObjectName("mutedLabel")
        self.lbl_test.setWordWrap(True)
        tl.addWidget(self.lbl_test)
        col3.addWidget(test_box)
        col3.addStretch()
        root.addLayout(col3, 1)

        # Bindings
        self.btn_z_std.clicked.connect(lambda: self._set_z_preset(10000, 50000))
        self.btn_z_full.clicked.connect(lambda: self._set_z_preset(0, 65535))
        self.btn_apply_ctrl.clicked.connect(lambda: self.apply_ctrl_cfg(interactive=True))
        self.btn_apply_hz.clicked.connect(self._apply_hz)
        self.spin_points.valueChanged.connect(self.monitor_band.set_window_points)
        self.spin_rmohm.valueChanged.connect(self._sync_converter)
        self.spin_i_offset.valueChanged.connect(self._sync_converter)
        self.chk_h2_cal.toggled.connect(self._sync_converter)
        self.chk_raw.toggled.connect(self._sync_raw)
        self.btn_wave_start.clicked.connect(self._wave_start)
        self.btn_wave_stop.clicked.connect(self._wave_stop)
        self.btn_run_test.clicked.connect(self._run_test)
        self.device.self_test_received.connect(self.on_self_test)

    def _set_z_preset(self, z_min: int, z_max: int) -> None:
        self.spin_z_min.setValue(z_min)
        self.spin_z_max.setValue(z_max)

    def ctrl_flags(self) -> int:
        f = 0
        if self.chk_base_check.isChecked():
            f |= CtrlFlag.BASELINE_CHECK
        if self.chk_pol_check.isChecked():
            f |= CtrlFlag.POLARITY_CHECK
        if self.chk_loss_retract.isChecked():
            f |= CtrlFlag.LOSS_RETRACT
        if self.chk_dac_alert.isChecked():
            f |= CtrlFlag.DAC_ALERT
        return f

    def apply_ctrl_cfg(self, *, interactive: bool = False) -> None:
        z_pol = int(self.combo_z_pol.currentData())
        z_min = self.spin_z_min.value()
        z_max = self.spin_z_max.value()
        flags = self.ctrl_flags()
        if z_min >= z_max:
            if interactive:
                QMessageBox.warning(self, "参数无效", "Z 下限必须严格小于 Z 上限。")
            return
        if not self.device.is_connected:
            if interactive:
                QMessageBox.warning(self, "未连接", "请先连接 H7 控制器。")
            return
        try:
            self.device.set_ctrl_cfg(z_pol, z_min, z_max, flags)
            self.device.log_message.emit(
                "System",
                f"已下发控制配置: Z方向={'+1(增靠近)' if z_pol > 0 else '-1(减靠近)'}, "
                f"Z范围=[{z_min}, {z_max}], 保护标志=0x{flags:02X}",
            )
        except Exception as exc:
            if interactive:
                QMessageBox.warning(self, "配置下发失败", str(exc))

    def approach_params(self) -> dict:
        return {
            "kp": self.spin_kp.value(),
            "ki": self.spin_ki.value(),
            "kd": self.spin_kd.value(),
            "direction": int(self.combo_dir.currentData()),
            "batch": self.spin_batch.value(),
            "max_steps": self.spin_max_steps.value(),
            "hold_ms": self.spin_hold_ms.value(),
            "motor_delay_us": self.spin_quick_delay.value(),
            "z_polarity": int(self.combo_z_pol.currentData()),
            "z_min": self.spin_z_min.value(),
            "z_max": self.spin_z_max.value(),
            "ctrl_flags": self.ctrl_flags(),
        }

    def _apply_hz(self) -> None:
        if self.device.is_connected:
            self.device.set_stream_rate(self.spin_hz.value(), True)

    def _sync_converter(self) -> None:
        self.device.converter.preamp_mohm = self.spin_rmohm.value()
        self.device.converter.use_h2_cal = self.chk_h2_cal.isChecked()
        self.device.converter.current_offset_na = self.spin_i_offset.value()

    def _sync_raw(self, checked: bool) -> None:
        self.monitor_band.show_raw = checked

    def _wave_start(self) -> None:
        if self.device.is_connected:
            self.device.configure_wave(
                self.combo_wave_ch.currentIndex(),
                self.combo_wave_mode.currentIndex() + 1,
                self.spin_wave_freq.value(),
                self.spin_wave_amp.value(),
                self.spin_wave_off.value(),
            )

    def _wave_stop(self) -> None:
        if self.device.is_connected:
            self.device.configure_wave(self.combo_wave_ch.currentIndex(), WaveMode.OFF, 1, 0, 0)

    def _run_test(self) -> None:
        if not self.device.is_connected:
            return
        mask = (
            (1 if self.chk_test_adc.isChecked() else 0)
            | (2 if self.chk_test_dac.isChecked() else 0)
            | (4 if self.chk_test_motor.isChecked() else 0)
        )
        if mask:
            self.lbl_test.setText("自检进行中...")
            self.device.run_self_test(mask)

    def on_self_test(self, rep: SelfTestReport) -> None:
        tag = "通过" if rep.passed else "失败"
        color = "#16a34a" if rep.passed else "#dc2626"
        self.lbl_test.setStyleSheet(f"color: {color}; font-weight: 600;")
        self.lbl_test.setText(
            f"自检{tag} | ADC={rep.adc_ok} ID={rep.id_readback} RVS=({rep.rvs_low},{rep.rvs_high}) "
            f"Alarm=0x{rep.alarm:04X} Raw={rep.raw}"
        )

    def get_config(self) -> dict:
        return {
            "stream_hz": self.spin_hz.value(),
            "plot_points": self.spin_points.value(),
            "preamp_mohm": self.spin_rmohm.value(),
            "current_offset_na": self.spin_i_offset.value(),
            "use_h2_cal": self.chk_h2_cal.isChecked(),
            "show_raw": self.chk_raw.isChecked(),
            **self.approach_params(),
        }

    def load_config(self, cfg: dict) -> None:
        self.spin_hz.setValue(int(cfg.get("stream_hz", 50)))
        self.spin_points.setValue(int(cfg.get("plot_points", 300)))
        self.spin_rmohm.setValue(float(cfg.get("preamp_mohm", 100.0)))
        self.spin_i_offset.setValue(float(cfg.get("current_offset_na", 0.0)))
        self.chk_h2_cal.setChecked(bool(cfg.get("use_h2_cal", True)))
        self.chk_raw.setChecked(bool(cfg.get("show_raw", False)))
        self.spin_kp.setValue(float(cfg.get("kp", 0.05)))
        self.spin_ki.setValue(float(cfg.get("ki", 0.02)))
        self.spin_kd.setValue(float(cfg.get("kd", 0.001)))
        self.combo_dir.setCurrentIndex(0 if int(cfg.get("direction", 1)) >= 0 else 1)
        self.spin_batch.setValue(int(cfg.get("batch", 1)))
        self.spin_max_steps.setValue(int(cfg.get("max_steps", 16)))
        self.spin_hold_ms.setValue(int(cfg.get("hold_ms", 15)))
        self.spin_quick_delay.setValue(int(cfg.get("motor_delay_us", 2000)))
        self.combo_z_pol.setCurrentIndex(0 if int(cfg.get("z_polarity", 1)) >= 0 else 1)
        self.spin_z_min.setValue(int(cfg.get("z_min", 10000)))
        self.spin_z_max.setValue(int(cfg.get("z_max", 50000)))
        flags = int(cfg.get("ctrl_flags", 7))
        self.chk_base_check.setChecked(bool(flags & CtrlFlag.BASELINE_CHECK))
        self.chk_pol_check.setChecked(bool(flags & CtrlFlag.POLARITY_CHECK))
        self.chk_loss_retract.setChecked(bool(flags & CtrlFlag.LOSS_RETRACT))
        self.chk_dac_alert.setChecked(bool(flags & CtrlFlag.DAC_ALERT))
        self._sync_converter()
        self.monitor_band.set_window_points(self.spin_points.value())
        self.monitor_band.show_raw = self.chk_raw.isChecked()
