"""Tab 4: Manual Control panel with auto-sync on connect and coalesced slider writes."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.converter import DAC_MID, HardwareConverter
from core.protocol import DacChannel, TelemetrySample
from core.transport import H7Device


class _DacRow:
    def __init__(self, ch: DacChannel, name: str, is_sample_bias: bool = False) -> None:
        self.ch = ch
        self.is_sample_bias = is_sample_bias
        self.label = QLabel(name)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 65535)
        self.slider.setValue(DAC_MID)
        self.spin_code = QSpinBox()
        self.spin_code.setRange(0, 65535)
        self.spin_code.setValue(DAC_MID)
        self.spin_mv = QDoubleSpinBox()
        self.spin_mv.setRange(-10000.0, 10000.0)
        self.spin_mv.setDecimals(2)
        self.spin_mv.setSingleStep(10.0)
        self.spin_mv.setSuffix(" mV")
        self.spin_mv.setValue(0.0)
        self.chk_instant = QCheckBox("即时")
        self.btn_write = QPushButton("写入")
        self.lbl_readback = QLabel("H7: 32768 (0.0 mV)")
        self.lbl_readback.setObjectName("mutedLabel")


class ManualPanel(QWidget):
    def __init__(self, device: H7Device, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.device = device
        self._rows: dict[DacChannel, _DacRow] = {}
        self._syncing = False
        self._synced_once = False
        self._pending_instant: dict[DacChannel, int] = {}

        # Coalesce rapid slider drags into smooth 35 ms updates
        self._instant_timer = QTimer(self)
        self._instant_timer.setSingleShot(True)
        self._instant_timer.setInterval(35)
        self._instant_timer.timeout.connect(self._flush_instant)

        # Keep-alive heartbeat (250 ms) for firmware's 600 ms stepper jog watchdog
        self._jog_dir = 0
        self._jog_timer = QTimer(self)
        self._jog_timer.setInterval(250)
        self._jog_timer.timeout.connect(self._jog_heartbeat)

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # Left: 4-Channel AD5761R Manual Control
        dac_box = QGroupBox("四路 AD5761R 手动控制（±10 V，样品偏压已适配 U10 反相）")
        dlay = QVBoxLayout(dac_box)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        specs = (
            (DacChannel.Z, "DAC Z (高度)", False),
            (DacChannel.X, "DAC X (横扫)", False),
            (DacChannel.Y, "DAC Y (纵扫)", False),
            (DacChannel.BIAS, "样品偏压 (-SAMPLE)", True),
        )
        for r_idx, (ch, title, is_bias) in enumerate(specs):
            row = _DacRow(ch, title, is_bias)
            self._rows[ch] = row
            grid.addWidget(row.label, r_idx, 0)
            grid.addWidget(row.slider, r_idx, 1)
            grid.addWidget(row.spin_code, r_idx, 2)
            grid.addWidget(row.spin_mv, r_idx, 3)
            grid.addWidget(row.chk_instant, r_idx, 4)
            grid.addWidget(row.btn_write, r_idx, 5)
            grid.addWidget(row.lbl_readback, r_idx, 6)

            row.slider.valueChanged.connect(lambda val, c=ch: self._on_slider_changed(c, val))
            row.spin_code.valueChanged.connect(lambda val, c=ch: self._on_code_changed(c, val))
            row.spin_mv.valueChanged.connect(lambda val, c=ch: self._on_mv_changed(c, val))
            row.btn_write.clicked.connect(lambda _=False, c=ch: self._write_channel(c))

        grid.setColumnStretch(1, 3)
        dlay.addLayout(grid)

        act_row = QHBoxLayout()
        self.btn_write_all = QPushButton("四路同步写入")
        self.btn_write_all.setObjectName("primaryButton")
        self.btn_sync_h7 = QPushButton("从 H7 回读同步")
        self.btn_zero_all = QPushButton("全部归零 (0 V)")
        self.btn_reset = QPushButton("硬件复位")
        act_row.addWidget(self.btn_write_all)
        act_row.addWidget(self.btn_sync_h7)
        act_row.addStretch()
        act_row.addWidget(self.btn_zero_all)
        act_row.addWidget(self.btn_reset)
        dlay.addLayout(act_row)

        self.lbl_quadrants = QLabel("五路运放理论输出: —")
        self.lbl_quadrants.setObjectName("mutedLabel")
        dlay.addWidget(self.lbl_quadrants)
        dlay.addStretch()
        root.addWidget(dac_box, 3)

        # Right: Stepper Motor Direct Control
        motor_box = QGroupBox("步进电机手动控制（半步）")
        mlay = QVBoxLayout(motor_box)
        mgrid = QGridLayout()
        mgrid.addWidget(QLabel("当前步数:"), 0, 0)
        self.lbl_motor_pos = QLabel("0")
        self.lbl_motor_pos.setObjectName("monoValue")
        mgrid.addWidget(self.lbl_motor_pos, 0, 1)

        mgrid.addWidget(QLabel("移动步数:"), 1, 0)
        self.spin_steps = QSpinBox()
        self.spin_steps.setRange(1, 100000)
        self.spin_steps.setValue(64)
        mgrid.addWidget(self.spin_steps, 1, 1)

        mgrid.addWidget(QLabel("步间隔 (µs):"), 2, 0)
        self.spin_delay_us = QSpinBox()
        self.spin_delay_us.setRange(900, 65535)
        self.spin_delay_us.setSingleStep(100)
        self.spin_delay_us.setValue(2000)
        mgrid.addWidget(self.spin_delay_us, 2, 1)
        mlay.addLayout(mgrid)

        r1 = QHBoxLayout()
        self.btn_fwd = QPushButton("正向移动 (+)")
        self.btn_rev = QPushButton("反向移动 (-)")
        r1.addWidget(self.btn_fwd)
        r1.addWidget(self.btn_rev)
        mlay.addLayout(r1)

        r2 = QHBoxLayout()
        self.btn_jog_fwd = QPushButton("按住点动 (+)")
        self.btn_jog_rev = QPushButton("按住点动 (-)")
        r2.addWidget(self.btn_jog_fwd)
        r2.addWidget(self.btn_jog_rev)
        mlay.addLayout(r2)

        self.btn_motor_zero = QPushButton("步数计数清零")
        mlay.addWidget(self.btn_motor_zero)
        mlay.addStretch()
        root.addWidget(motor_box, 1)

        # Bindings
        self.btn_write_all.clicked.connect(self._write_all)
        self.btn_sync_h7.clicked.connect(self._sync_from_h7)
        self.btn_zero_all.clicked.connect(self._zero_all)
        self.btn_reset.clicked.connect(self._hw_reset)
        self.btn_fwd.clicked.connect(lambda: self._move_motor(1))
        self.btn_rev.clicked.connect(lambda: self._move_motor(-1))
        self.btn_jog_fwd.pressed.connect(lambda: self._jog_motor(1))
        self.btn_jog_fwd.released.connect(lambda: self._jog_motor(0))
        self.btn_jog_rev.pressed.connect(lambda: self._jog_motor(-1))
        self.btn_jog_rev.released.connect(lambda: self._jog_motor(0))
        self.btn_motor_zero.clicked.connect(self._motor_zero)

        self.device.connected_changed.connect(self._on_conn_changed)
        self.device.telemetry_received.connect(self.on_telemetry)
        self._refresh_quadrant_preview()

    def _on_conn_changed(self, connected: bool, _info: str) -> None:
        if not connected:
            self._synced_once = False
            self._pending_instant.clear()
            self._jog_dir = 0
            self._jog_timer.stop()

    def _code_to_display_mv(self, row: _DacRow, code: int) -> float:
        if row.is_sample_bias:
            return HardwareConverter.dac_code_to_sample_bias_mv(code)
        return HardwareConverter.dac_code_to_mv(code)

    def _display_mv_to_code(self, row: _DacRow, mv: float) -> int:
        if row.is_sample_bias:
            return HardwareConverter.sample_bias_mv_to_dac_code(mv)
        return HardwareConverter.dac_mv_to_code(mv)

    def _on_slider_changed(self, ch: DacChannel, val: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        row = self._rows[ch]
        row.spin_code.setValue(val)
        row.spin_mv.setValue(self._code_to_display_mv(row, val))
        self._syncing = False
        self._refresh_quadrant_preview()
        if row.chk_instant.isChecked() and self.device.is_connected:
            self._pending_instant[ch] = val
            self._instant_timer.start()

    def _flush_instant(self) -> None:
        if not self.device.is_connected:
            self._pending_instant.clear()
            return
        items = list(self._pending_instant.items())
        self._pending_instant.clear()
        for ch, val in items:
            try:
                self.device.set_dac_one(ch, val, coalesce=True)
            except Exception as exc:
                self.device.log_message.emit("Manual", f"即时写入拦截: {exc}")

    def _on_code_changed(self, ch: DacChannel, val: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        row = self._rows[ch]
        row.slider.setValue(val)
        row.spin_mv.setValue(self._code_to_display_mv(row, val))
        self._syncing = False
        self._refresh_quadrant_preview()

    def _on_mv_changed(self, ch: DacChannel, mv: float) -> None:
        if self._syncing:
            return
        self._syncing = True
        row = self._rows[ch]
        code = self._display_mv_to_code(row, mv)
        row.slider.setValue(code)
        row.spin_code.setValue(code)
        self._syncing = False
        self._refresh_quadrant_preview()

    def _refresh_quadrant_preview(self) -> None:
        x = self._rows[DacChannel.X].spin_code.value()
        y = self._rows[DacChannel.Y].spin_code.value()
        z = self._rows[DacChannel.Z].spin_code.value()
        b = self._rows[DacChannel.BIAS].spin_code.value()
        q = HardwareConverter.piezo_quadrant_volts(x, y, z, b)
        text = " | ".join(f"{k}: {v:+.2f}V" for k, v in q.items())
        try:
            HardwareConverter.check_rails(x, y, z)
            self.lbl_quadrants.setStyleSheet("")
            self.lbl_quadrants.setText(f"理论运放输出: {text}")
        except ValueError as exc:
            self.lbl_quadrants.setStyleSheet("color: #dc2626; font-weight: 600;")
            self.lbl_quadrants.setText(f"电源轨警告: {exc}")

    def _write_channel(self, ch: DacChannel) -> None:
        if not self.device.is_connected:
            QMessageBox.warning(self, "未连接", "请先连接设备。")
            return
        try:
            self.device.set_dac_one(ch, self._rows[ch].spin_code.value())
        except Exception as exc:
            QMessageBox.warning(self, "写入拦截", str(exc))

    def _write_all(self) -> None:
        if not self.device.is_connected:
            QMessageBox.warning(self, "未连接", "请先连接设备。")
            return
        try:
            self.device.set_dac_all(
                self._rows[DacChannel.X].spin_code.value(),
                self._rows[DacChannel.Y].spin_code.value(),
                self._rows[DacChannel.Z].spin_code.value(),
                self._rows[DacChannel.BIAS].spin_code.value(),
            )
        except Exception as exc:
            QMessageBox.warning(self, "写入拦截", str(exc))

    def _sync_from_h7(self) -> None:
        s = self.device.last_sample
        if s is None:
            return
        self._syncing = True
        for ch in DacChannel:
            row = self._rows[ch]
            val = s.dac[int(ch)]
            row.slider.setValue(val)
            row.spin_code.setValue(val)
            row.spin_mv.setValue(self._code_to_display_mv(row, val))
        self._syncing = False
        self._refresh_quadrant_preview()

    def _zero_all(self) -> None:
        if not self.device.is_connected:
            return
        self.device.zero_all_dacs()
        self._syncing = True
        for row in self._rows.values():
            row.slider.setValue(DAC_MID)
            row.spin_code.setValue(DAC_MID)
            row.spin_mv.setValue(0.0)
        self._syncing = False
        self._refresh_quadrant_preview()

    def _hw_reset(self) -> None:
        if self.device.is_connected:
            self.device.reset_controller()

    def _move_motor(self, sign: int) -> None:
        if self.device.is_connected:
            self.device.motor_move(sign * self.spin_steps.value(), self.spin_delay_us.value())

    def _jog_motor(self, direction: int) -> None:
        self._jog_dir = direction
        if direction == 0:
            self._jog_timer.stop()
            if self.device.is_connected:
                self.device.motor_jog(0, self.spin_delay_us.value())
            return
        if self.device.is_connected:
            self.device.motor_jog(direction, self.spin_delay_us.value())
            self._jog_timer.start()

    def _jog_heartbeat(self) -> None:
        if self._jog_dir != 0 and self.device.is_connected:
            self.device.motor_jog(self._jog_dir, self.spin_delay_us.value())
        else:
            self._jog_timer.stop()

    def _motor_zero(self) -> None:
        if self.device.is_connected:
            self.device.motor_zero()

    def on_telemetry(self, sample: TelemetrySample) -> None:
        self.lbl_motor_pos.setText(f"{sample.stepper_pos:+d}")
        for ch in DacChannel:
            row = self._rows[ch]
            c = sample.dac[int(ch)]
            mv = self._code_to_display_mv(row, c)
            row.lbl_readback.setText(f"H7: {c} ({mv:+.1f} mV)")
        if not self._synced_once:
            self._synced_once = True
            self._sync_from_h7()

    def get_config(self) -> dict:
        return {
            "motor_steps": self.spin_steps.value(),
            "motor_delay_us": self.spin_delay_us.value(),
        }

    def load_config(self, cfg: dict) -> None:
        self.spin_steps.setValue(int(cfg.get("motor_steps", 64)))
        self.spin_delay_us.setValue(int(cfg.get("motor_delay_us", 2000)))
