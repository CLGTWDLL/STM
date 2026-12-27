"""Always-visible bottom dock: Approach & PID quick control (Dimsmary groupBox_4 equivalent)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.converter import DAC_MID, HardwareConverter
from core.protocol import ApproachProgress, DacChannel, TelemetrySample
from core.transport import H7Device


class ApproachDock(QGroupBox):
    """Dimsmary-style persistent Approach & PID control box at bottom-center."""

    def __init__(self, device: H7Device, settings_provider, parent: QWidget | None = None) -> None:
        super().__init__("自动逼近与恒流控制 (Approach && PID)", parent)
        self.device = device
        self._settings_provider = settings_provider
        self._is_approaching = False
        self._is_pid_on = False

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 10, 8, 8)
        root.setSpacing(6)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(5)

        grid.addWidget(QLabel("目标电流 (nA):"), 0, 0)
        self.spin_setpoint = QDoubleSpinBox()
        self.spin_setpoint.setRange(0.05, 4.9)
        self.spin_setpoint.setDecimals(3)
        self.spin_setpoint.setSingleStep(0.1)
        self.spin_setpoint.setValue(1.0)
        grid.addWidget(self.spin_setpoint, 0, 1)

        grid.addWidget(QLabel("样品偏压 (mV):"), 0, 2)
        self.spin_bias_mv = QDoubleSpinBox()
        self.spin_bias_mv.setRange(-9500.0, 9500.0)
        self.spin_bias_mv.setDecimals(1)
        self.spin_bias_mv.setValue(100.0)
        grid.addWidget(self.spin_bias_mv, 0, 3)

        grid.addWidget(QLabel("过流保护 (pA):"), 1, 0)
        self.spin_limit_pa = QSpinBox()
        self.spin_limit_pa.setRange(100, 5000)
        self.spin_limit_pa.setSingleStep(100)
        self.spin_limit_pa.setValue(3000)
        grid.addWidget(self.spin_limit_pa, 1, 1)

        grid.addWidget(QLabel("手动微调 (步):"), 1, 2)
        self.spin_step = QSpinBox()
        self.spin_step.setRange(1, 50000)
        self.spin_step.setValue(16)
        grid.addWidget(self.spin_step, 1, 3)
        root.addLayout(grid)

        # Progress row
        prow = QHBoxLayout()
        self.lbl_stage = QLabel("IDLE")
        self.lbl_stage.setObjectName("stageLabel")
        self.lbl_stage.setMinimumWidth(68)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        prow.addWidget(self.lbl_stage)
        prow.addWidget(self.progress, 1)
        root.addLayout(prow)

        self.lbl_info = QLabel("步数: 0/0 | 基线: — | 原因: —")
        self.lbl_info.setObjectName("mutedLabel")
        root.addWidget(self.lbl_info)

        # Buttons row 1 (Dimsmary Forward / Retract / Approach)
        row1 = QHBoxLayout()
        self.btn_fwd = QPushButton("进给 (+)")
        self.btn_ret = QPushButton("回撤 (-)")
        self.btn_approach = QPushButton("开始逼近")
        self.btn_approach.setObjectName("primaryButton")
        row1.addWidget(self.btn_fwd)
        row1.addWidget(self.btn_ret)
        row1.addWidget(self.btn_approach, 2)
        root.addLayout(row1)

        # Buttons row 2 (Direct PID + Apply Bias + Emergency STOP)
        row2 = QHBoxLayout()
        self.btn_bias = QPushButton("写入偏压")
        self.btn_pid = QPushButton("开启 PID")
        self.btn_stop = QPushButton("急停 STOP (Esc)")
        self.btn_stop.setObjectName("dangerButton")
        row2.addWidget(self.btn_bias)
        row2.addWidget(self.btn_pid)
        row2.addWidget(self.btn_stop, 2)
        root.addLayout(row2)

        # Bindings
        self.btn_fwd.clicked.connect(lambda: self._quick_motor(1))
        self.btn_ret.clicked.connect(lambda: self._quick_motor(-1))
        self.btn_approach.clicked.connect(self._toggle_approach)
        self.btn_bias.clicked.connect(self._apply_bias)
        self.btn_pid.clicked.connect(self._toggle_pid)
        self.btn_stop.clicked.connect(self.device.emergency_stop)

        self.device.telemetry_received.connect(self.on_telemetry)
        self.device.approach_progress.connect(self.on_progress)

    def _range_idx(self) -> int:
        return self.device.last_sample.range_idx if self.device.last_sample else 3

    def _apply_bias(self) -> None:
        if not self.device.is_connected:
            QMessageBox.warning(self, "未连接", "请先连接 H7 控制器。")
            return
        mv = self.spin_bias_mv.value()
        try:
            code = HardwareConverter.sample_bias_mv_to_dac_code(mv)
            self.device.set_dac_one(DacChannel.BIAS, code)
            self.device.log_message.emit("Approach", f"样品偏压已设为 {mv:+.1f} mV (DAC={code})")
        except Exception as exc:
            QMessageBox.warning(self, "偏压无效", str(exc))

    def _quick_motor(self, sign: int) -> None:
        if not self.device.is_connected:
            return
        cfg = self._settings_provider()
        direction = int(cfg["direction"]) * sign
        self.device.motor_move(direction * self.spin_step.value(), int(cfg["motor_delay_us"]))

    def _toggle_approach(self) -> None:
        if not self.device.is_connected:
            QMessageBox.warning(self, "未连接", "请先连接 H7 控制器。")
            return
        if self._is_approaching:
            self.device.emergency_stop()
            return
        if abs(self.spin_bias_mv.value()) < 0.5:
            QMessageBox.warning(self, "偏压为零", "自动逼近前必须设置非零样品偏压。")
            return
        if self.spin_setpoint.value() * 1000.0 >= self.spin_limit_pa.value():
            QMessageBox.warning(self, "参数冲突", "目标电流必须小于过流保护阈值 (Crash Limit)。")
            return
        cfg = self._settings_provider()
        try:
            bias_code = HardwareConverter.sample_bias_mv_to_dac_code(self.spin_bias_mv.value())
            if self.device.last_sample is None or self.device.last_sample.dac[3] != bias_code:
                self.device.set_dac_one(DacChannel.BIAS, bias_code)

            target_code = self.device.converter.target_na_to_adc_code(self.spin_setpoint.value(), self._range_idx())
            self.device.start_approach(
                target_code=target_code,
                interval_steps=int(cfg["batch"]),
                max_steps=int(cfg["max_steps"]),
                kp=float(cfg["kp"]),
                ki=float(cfg["ki"]),
                kd=float(cfg["kd"]),
                direction=int(cfg["direction"]),
                hold_ms=int(cfg["hold_ms"]),
                limit_pa=self.spin_limit_pa.value(),
            )
            self.device.log_message.emit(
                "Approach",
                f"启动逼近 | Setpoint={self.spin_setpoint.value():.3f} nA, Limit={self.spin_limit_pa.value()} pA, "
                f"Dir={cfg['direction']:+d}, Max={cfg['max_steps']}",
            )
        except Exception as exc:
            QMessageBox.warning(self, "启动逼近失败", str(exc))

    def _toggle_pid(self) -> None:
        if not self.device.is_connected:
            QMessageBox.warning(self, "未连接", "请先连接 H7 控制器。")
            return
        if self._is_pid_on:
            self.device.configure_pid(0.0, 0.0, 0.0, 0, False)
            self.device.log_message.emit("Approach", "请求关闭 PID 恒流")
            return
        if self.spin_setpoint.value() * 1000.0 >= self.spin_limit_pa.value():
            QMessageBox.warning(self, "参数冲突", "目标电流必须小于过流保护阈值。")
            return
        cfg = self._settings_provider()
        try:
            bias_code = HardwareConverter.sample_bias_mv_to_dac_code(self.spin_bias_mv.value())
            if bias_code == DAC_MID:
                raise ValueError("PID 恒流需要非零样品偏压")
            if self.device.last_sample is None or self.device.last_sample.dac[3] != bias_code:
                self.device.set_dac_one(DacChannel.BIAS, bias_code)
            target_code = self.device.converter.target_na_to_adc_code(self.spin_setpoint.value(), self._range_idx())
            self.device.configure_pid(
                float(cfg["kp"]),
                float(cfg["ki"]),
                float(cfg["kd"]),
                target_code,
                True,
                self.spin_limit_pa.value(),
            )
            self.device.log_message.emit("Approach", f"请求开启 PID 恒流 (Target={self.spin_setpoint.value():.3f} nA)")
        except Exception as exc:
            QMessageBox.warning(self, "PID 启动失败", str(exc))

    def on_progress(self, prog: ApproachProgress) -> None:
        self.lbl_stage.setText(prog.stage_name)
        reason = prog.reason_text or "正常"
        self.lbl_info.setText(
            f"步数: {prog.done_steps}/{prog.total_steps} | 基线: {prog.baseline} σ={prog.sigma} | {reason}"
        )
        if prog.stage == 8:
            self.progress.setValue(100)
        elif prog.stage in (0, 9):
            self.progress.setValue(0)
        elif self.device.last_sample is not None:
            zmin, zmax = self.device.z_limits
            z = self.device.last_sample.dac[2]
            span = max(1, zmax - zmin)
            if self.device.z_polarity > 0:
                pct = int((z - zmin) * 100 / span)
            else:
                pct = int((zmax - z) * 100 / span)
            self.progress.setValue(max(0, min(100, pct)))

    def on_telemetry(self, sample: TelemetrySample) -> None:
        approaching = sample.state == 3
        pid_on = sample.state == 4
        if approaching != self._is_approaching:
            self._is_approaching = approaching
            self.btn_approach.setText("停止逼近" if approaching else "开始逼近")
        if pid_on != self._is_pid_on:
            self._is_pid_on = pid_on
            self.btn_pid.setText("关闭 PID" if pid_on else "开启 PID")
            if pid_on:
                self.lbl_stage.setText("PID 锁定")
                self.progress.setValue(100)

    def get_config(self) -> dict:
        return {
            "setpoint_na": self.spin_setpoint.value(),
            "bias_mv": self.spin_bias_mv.value(),
            "limit_pa": self.spin_limit_pa.value(),
            "manual_step": self.spin_step.value(),
        }

    def load_config(self, cfg: dict) -> None:
        self.spin_setpoint.setValue(float(cfg.get("setpoint_na", 1.0)))
        self.spin_bias_mv.setValue(float(cfg.get("bias_mv", 100.0)))
        self.spin_limit_pa.setValue(int(cfg.get("limit_pa", 3000)))
        self.spin_step.setValue(int(cfg.get("manual_step", 16)))
