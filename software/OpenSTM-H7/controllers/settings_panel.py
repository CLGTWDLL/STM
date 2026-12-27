"""Tab 5: Centralized Settings, PID/Approach tuning, Waveform, and Hardware Self-Test (Dimsmary tab_4)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.protocol import SelfTestReport, WaveMode
from core.transport import H7Device


class SettingsPanel(QWidget):
    """Dimsmary-style Settings tab centralizing AD/DA calibration, PID, Approach, Waveform, and Self-Test."""

    def __init__(self, device: H7Device, monitor_band, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.device = device
        self.monitor_band = monitor_band

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # Column 1: AD/DA & Monitor Curve Settings
        col1 = QVBoxLayout()
        adda_box = QGroupBox("AD/DA 与监控曲线设置")
        ag = QGridLayout(adda_box)

        ag.addWidget(QLabel("遥测帧率 (Hz):"), 0, 0)
        self.spin_hz = QSpinBox()
        self.spin_hz.setRange(1, 100)
        self.spin_hz.setValue(50)
        self.btn_apply_hz = QPushButton("应用")
        ag.addWidget(self.spin_hz, 0, 1)
        ag.addWidget(self.btn_apply_hz, 0, 2)

        ag.addWidget(QLabel("曲线窗口点数:"), 1, 0)
        self.spin_points = QSpinBox()
        self.spin_points.setRange(50, 5000)
        self.spin_points.setSingleStep(50)
        self.spin_points.setValue(300)
        ag.addWidget(self.spin_points, 1, 1, 1, 2)

        ag.addWidget(QLabel("前放反馈电阻 (MΩ):"), 2, 0)
        self.spin_rmohm = QDoubleSpinBox()
        self.spin_rmohm.setRange(1.0, 10000.0)
        self.spin_rmohm.setDecimals(1)
        self.spin_rmohm.setValue(100.0)
        ag.addWidget(self.spin_rmohm, 2, 1, 1, 2)

        ag.addWidget(QLabel("电流手动偏置 (nA):"), 3, 0)
        self.spin_i_offset = QDoubleSpinBox()
        self.spin_i_offset.setRange(-10.0, 10.0)
        self.spin_i_offset.setDecimals(4)
        self.spin_i_offset.setValue(0.0)
        ag.addWidget(self.spin_i_offset, 3, 1, 1, 2)

        self.chk_h2_cal = QCheckBox("启用 H2 四档接地零偏校正")
        self.chk_h2_cal.setChecked(True)
        ag.addWidget(self.chk_h2_cal, 4, 0, 1, 3)

        self.chk_raw = QCheckBox("监控显示单次转换原码（关闭则用板端 Q16.16 平均）")
        ag.addWidget(self.chk_raw, 5, 0, 1, 3)
        col1.addWidget(adda_box)
        col1.addStretch()
        root.addLayout(col1, 1)

        # Column 2: Approach & PID Detailed Settings
        col2 = QVBoxLayout()
        pid_box = QGroupBox("PID 与自动逼近详细参数")
        pg = QGridLayout(pid_box)

        pg.addWidget(QLabel("PID Kp:"), 0, 0)
        self.spin_kp = QDoubleSpinBox()
        self.spin_kp.setRange(0.0, 5000.0)
        self.spin_kp.setDecimals(4)
        self.spin_kp.setValue(10.0)
        pg.addWidget(self.spin_kp, 0, 1)

        pg.addWidget(QLabel("PID Ki:"), 1, 0)
        self.spin_ki = QDoubleSpinBox()
        self.spin_ki.setRange(0.0, 5000.0)
        self.spin_ki.setDecimals(4)
        self.spin_ki.setValue(50.0)
        pg.addWidget(self.spin_ki, 1, 1)

        pg.addWidget(QLabel("PID Kd:"), 2, 0)
        self.spin_kd = QDoubleSpinBox()
        self.spin_kd.setRange(0.0, 5000.0)
        self.spin_kd.setDecimals(4)
        self.spin_kd.setValue(0.0)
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

        # Column 3: Waveform Generator & Hardware Self-Test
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
        self.spin_kp.setValue(float(cfg.get("kp", 10.0)))
        self.spin_ki.setValue(float(cfg.get("ki", 50.0)))
        self.spin_kd.setValue(float(cfg.get("kd", 0.0)))
        self.combo_dir.setCurrentIndex(0 if int(cfg.get("direction", 1)) >= 0 else 1)
        self.spin_batch.setValue(int(cfg.get("batch", 1)))
        self.spin_max_steps.setValue(int(cfg.get("max_steps", 16)))
        self.spin_hold_ms.setValue(int(cfg.get("hold_ms", 15)))
        self.spin_quick_delay.setValue(int(cfg.get("motor_delay_us", 2000)))
        self._sync_converter()
        self.monitor_band.set_window_points(self.spin_points.value())
        self.monitor_band.show_raw = self.chk_raw.isChecked()
