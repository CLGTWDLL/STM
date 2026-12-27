"""Qt-integrated serial transport and built-in offline H7 simulator."""

from __future__ import annotations

import math
import random
import struct
import time
from collections import deque

import serial
from serial.tools import list_ports
from PySide6.QtCore import QObject, QTimer, Signal

from core.converter import ADC_RANGES, DAC_MID, HardwareConverter
from core.protocol import (
    CMD_NAMES,
    ERR_NAMES,
    ApproachProgress,
    Cmd,
    DacChannel,
    Evt,
    FrameDecoder,
    IvTransfer,
    PongInfo,
    ScanTransfer,
    SelfTestReport,
    TelemetrySample,
    build_frame,
    payload_approach,
    payload_ctrl_cfg,
    payload_dac_all,
    payload_dac_one,
    payload_iv,
    payload_motor_jog,
    payload_motor_move,
    payload_pid,
    payload_scan,
    payload_stream,
    payload_stream_off,
    payload_wave,
)


def enumerate_ports() -> list[tuple[str, str]]:
    """Return [(device, display_label)] prioritizing STM32 USB CDC (0483:5740)."""
    items = []
    for p in list_ports.comports():
        is_stm = (p.vid == 0x0483 and p.pid == 0x5740) or ("STM" in (p.description or "").upper())
        tag = " [STM32 H7]" if is_stm else ""
        items.append((0 if is_stm else 1, p.device, f"{p.device} - {p.description}{tag}"))
    items.sort(key=lambda x: (x[0], x[1]))
    return [(dev, label) for _, dev, label in items]


class MockH7Link:
    """In-memory H2 v1.7 firmware simulator with progressive scan & realistic tunneling model."""

    def __init__(self) -> None:
        self.t0 = time.monotonic()
        self.rx = FrameDecoder()
        self.out = bytearray()
        self.event_seq = 0
        self.dac = [DAC_MID, DAC_MID, DAC_MID, DAC_MID]
        self.range_idx = 3  # ±5.12 V
        self.stepper_pos = 0
        self.stream_mode = 0
        self.stream_hz = 50
        self.last_stream = time.monotonic()
        self.pid_on = False
        self.pid_target = DAC_MID + 640
        self.state = 0
        self.wave_ch = 0
        self.wave_mode = 0
        self.approach_active = False
        self.approach_step = 0
        self.approach_total = 100
        self.approach_dir = 1
        self.approach_z = 10000
        self.approach_target = 640
        self.z_polarity = 1
        self.z_min = 10000
        self.z_max = 50000
        self.ctrl_flags = 7
        self._scan_job: dict | None = None
        self.rng = random.Random(42)

    @property
    def in_waiting(self) -> int:
        self._tick()
        return len(self.out)

    def read(self, n: int) -> bytes:
        self._tick()
        chunk = bytes(self.out[:n])
        del self.out[:n]
        return chunk

    def write(self, data: bytes) -> int:
        for op, seq, p in self.rx.feed(data):
            self._handle(op, seq, p)
        return len(data)

    def close(self) -> None:
        self.stream_mode = 0

    def _emit(self, evt: int, seq: int, payload: bytes) -> None:
        self.out.extend(build_frame(evt, seq, payload))

    def _emit_async(self, evt: int, payload: bytes) -> None:
        self._emit(evt, self.event_seq, payload)
        self.event_seq = (self.event_seq + 1) & 0xFF

    def _sim_current_na(self, z_code: int, bias_code: int) -> float:
        bias_v = -(bias_code - DAC_MID) * (10.0 / DAC_MID)
        if abs(bias_v) < 1e-4:
            return self.rng.gauss(0.0, 0.002)
        z_phys = z_code if self.z_polarity > 0 else (65535 - z_code)
        z_eff = z_phys + self.stepper_pos * 120
        gap_nm = max(0.05, (48000 - z_eff) / 25000.0)
        cond_ns = 12.0 * math.exp(-8.5 * gap_nm)
        return max(-45.0, min(45.0, bias_v * cond_ns + self.rng.gauss(0.0, 0.003)))

    def _sim_adc_code(self, z_code: int | None = None, bias_code: int | None = None) -> int:
        zc = self.dac[2] if z_code is None else z_code
        bc = self.dac[3] if bias_code is None else bias_code
        i_na = self._sim_current_na(zc, bc)
        v_preamp = -i_na * 0.1
        fs = ADC_RANGES[self.range_idx].fs_v
        code = round(DAC_MID + v_preamp * DAC_MID / fs)
        return max(10, min(65525, code))

    def _emit_scan_row(self, job: dict, r: int) -> None:
        x0, x1, nx = job["x0"], job["x1"], job["nx"]
        y0, y1, ny = job["y0"], job["y1"], job["ny"]
        xv = x0 if nx == 1 else x0 + (x1 - x0) * r / (nx - 1)
        z_row = []
        adc_row = []
        for c in range(ny):
            yv = y0 if ny == 1 else y0 + (y1 - y0) * c / (ny - 1)
            gx = xv / 260.0
            gy = yv / 260.0
            atom = (
                math.cos(gx)
                + math.cos(0.5 * gx + 0.866 * gy)
                + math.cos(-0.5 * gx + 0.866 * gy)
            )
            if self.pid_on:
                zv = max(10000, min(50000, round(32768 + 800 * atom + self.rng.gauss(0, 18))))
                av = max(100, min(65400, round(self.pid_target + self.rng.gauss(0, 25))))
            else:
                zv = self.dac[2]
                av = max(100, min(65400, round(DAC_MID + 900 + 350 * atom + self.rng.gauss(0, 20))))
            z_row.append(zv)
            adc_row.append(av)
        for off in range(0, ny, 64):
            zc = z_row[off : off + 64]
            ac = adc_row[off : off + 64]
            self._emit_async(Evt.SCAN_LINE, struct.pack(f"<HHBB{len(zc)}H", r, off, len(zc), 0, *zc))
            self._emit_async(Evt.SCAN_LINE, struct.pack(f"<HHBB{len(ac)}H", r, off, len(ac), 1, *ac))

    def _handle(self, op: int, seq: int, p: bytes) -> None:
        if op == Cmd.PING:
            ms = int((time.monotonic() - self.t0) * 1000) & 0xFFFFFFFF
            self._emit(Evt.PONG, seq, struct.pack("<BBBI", 1, 9, 2, ms))
            return
        if op == Cmd.STOP:
            self.pid_on = False
            self.approach_active = False
            self._scan_job = None
            self.wave_mode = 0
            self.state = 0
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.RESET:
            self.pid_on = False
            self.approach_active = False
            self._scan_job = None
            self.wave_mode = 0
            self.state = 0
            self.dac = [DAC_MID, DAC_MID, DAC_MID, DAC_MID]
            self.stepper_pos = 0
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.SET_STREAM:
            self.stream_mode, self.stream_hz = struct.unpack("<BH", p)
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.SET_ADC_RANGE:
            if p[0] > 3:
                self._emit(Evt.ACK, seq, bytes((op, 2)))
                return
            self.range_idx = p[0]
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.SET_CTRL_CFG:
            z_pol, z_min, z_max, flags = struct.unpack("<bHHB", p)
            if z_pol not in (-1, 1) or z_min >= z_max or (flags & ~0x0F):
                self._emit(Evt.ACK, seq, bytes((op, 2)))
                return
            self.z_polarity, self.z_min, self.z_max, self.ctrl_flags = z_pol, z_min, z_max, flags
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.SELF_TEST:
            mask = p[0] & 7
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            if mask & 2:
                self.dac = [DAC_MID, DAC_MID, DAC_MID, DAC_MID]
            flags = 3 | (4 if mask & 2 else 0) | (8 if mask & 4 else 0)
            raw = self._sim_adc_code()
            rep = struct.pack("<BBBHHH2B", flags, 0, 1, 10, 0, raw, 1 if mask & 2 else 0, 1 if mask & 4 else 0)
            self._emit_async(Evt.SELF_TEST, rep)
            return
        if op == Cmd.DAC_SET_ONE:
            if self.pid_on or self.approach_active or self._scan_job is not None:
                self._emit(Evt.ACK, seq, bytes((op, 3)))  # ERR_BUSY matches firmware
                return
            ch, val = struct.unpack("<BH", p)
            self.dac[ch] = val
            self.wave_mode = 0
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.DAC_SET_ALL:
            if self.pid_on or self.approach_active or self._scan_job is not None:
                self._emit(Evt.ACK, seq, bytes((op, 3)))
                return
            self.dac = list(struct.unpack("<4H", p))
            self.wave_mode = 0
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.DAC_WAVE_CFG:
            self.wave_ch, self.wave_mode, _, _, _ = struct.unpack("<BBHhh", p)
            self.state = 2 if self.wave_mode else 0
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.MOTOR_MOVE:
            steps, _ = struct.unpack("<iH", p)
            self.stepper_pos += steps
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.MOTOR_JOG:
            direction, _ = struct.unpack("<bH", p)
            self.stepper_pos += direction * 4
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.MOTOR_ZERO:
            self.stepper_pos = 0
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.PID_CFG:
            enable = p[14]
            self.pid_on = bool(enable)
            if enable:
                self.pid_target = struct.unpack_from("<H", p, 12)[0]
                self.state = 4
            else:
                self.state = 0
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.APPROACH_START:
            target, _interval, max_steps, _kp, _ki, _kd, direction, _hold, _limit = struct.unpack("<HHI3fbHH", p)
            self.approach_active = True
            self.approach_step = 0
            self.approach_total = max_steps
            self.approach_dir = direction
            self.approach_z = self.z_min if self.z_polarity > 0 else self.z_max
            self.approach_target = abs(target - DAC_MID)
            self.state = 3
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            return
        if op == Cmd.IV_START:
            start, end, step, _samples = struct.unpack("<4H", p)
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            pts = []
            cur = start
            while True:
                pts.append((cur, self._sim_adc_code(bias_code=cur)))
                if cur == end:
                    break
                cur = min(end, cur + step) if start < end else max(end, cur - step)
            for off in range(0, len(pts), 32):
                chunk = pts[off : off + 32]
                buf = bytearray(struct.pack("<HB", off, len(chunk)))
                for bc, ac in chunk:
                    buf.extend(struct.pack("<HH", bc, ac))
                self._emit_async(Evt.IV_CHUNK, bytes(buf))
            self._emit_async(Evt.IV_CHUNK, struct.pack("<HB", len(pts), 0))
            return
        if op == Cmd.SCAN_START:
            x0, x1, nx, y0, y1, ny, _samples = struct.unpack("<7H", p)
            self._emit(Evt.ACK, seq, bytes((op, 0)))
            self._scan_job = {"x0": x0, "x1": x1, "nx": nx, "y0": y0, "y1": y1, "ny": ny, "row": 0}
            self.state = 5
            return
        self._emit(Evt.ACK, seq, bytes((op, 6)))

    def _tick(self) -> None:
        now = time.monotonic()
        if not self.stream_mode:
            return
        period = 1.0 / max(1, self.stream_hz)
        if now - self.last_stream < period:
            return
        self.last_stream = now

        if self._scan_job is not None:
            # Emit up to 4 rows per tick so progressive rendering is clearly visible and fast
            for _ in range(4):
                if self._scan_job["row"] < self._scan_job["nx"]:
                    self._emit_scan_row(self._scan_job, self._scan_job["row"])
                    self._scan_job["row"] += 1
                else:
                    self._emit_async(Evt.SCAN_LINE, struct.pack("<HHBB", 65535, 0, 0, 0))
                    self._scan_job = None
                    self.state = 4 if self.pid_on else 0
                    break
        elif self.approach_active:
            step_z = 1600 * self.z_polarity
            self.approach_z = max(self.z_min, min(self.z_max, self.approach_z + step_z))
            reached = (
                self.approach_z >= min(self.z_max, 45000)
                if self.z_polarity > 0
                else self.approach_z <= max(self.z_min, 20000)
            )
            if reached:
                self.approach_z = 42000 if self.z_polarity > 0 else 23000
                self.approach_z = max(self.z_min, min(self.z_max, self.approach_z))
                self.dac[2] = self.approach_z
                self.approach_active = False
                self.pid_on = True
                self.state = 4
                prog = struct.pack(
                    "<BBII6HBBH", 8, 0, self.approach_step, self.approach_total,
                    DAC_MID, DAC_MID, 12, 3, 20, self.approach_target, 41, 0, 8,
                )
                self._emit_async(Evt.APPROACH_STATUS, prog)
            else:
                self.dac[2] = self.approach_z
                prog = struct.pack(
                    "<BBII6HBBH", 2, 0, self.approach_step, self.approach_total,
                    DAC_MID, DAC_MID, 12, 3, 20, self.approach_target, 41, 0, 8,
                )
                self._emit_async(Evt.APPROACH_STATUS, prog)
        elif self.pid_on:
            self.dac[2] = max(self.z_min, min(self.z_max, self.dac[2] + round(self.rng.gauss(0, 6))))

        raw = self._sim_adc_code()
        ms = int((now - self.t0) * 1000) & 0xFFFFFFFF
        flags = 1 | (self.range_idx << 3)
        base = struct.pack(
            "<I5HBiBBB",
            ms,
            self.dac[0],
            self.dac[1],
            self.dac[2],
            self.dac[3],
            raw,
            flags,
            self.stepper_pos,
            self.state,
            self.wave_ch,
            self.wave_mode,
        )
        if self.stream_mode == 2:
            base += struct.pack("<I", raw << 16)
        self._emit_async(Evt.TELEMETRY, base)


class H7Device(QObject):
    """Unified serial/mock transport with command coalescing, progressive scan updates, and Qt signals."""

    connected_changed = Signal(bool, str)  # connected, info_text
    telemetry_received = Signal(object)  # TelemetrySample
    self_test_received = Signal(object)  # SelfTestReport
    approach_progress = Signal(object)  # ApproachProgress
    scan_updated = Signal(object)  # ScanTransfer (progressive chunk update!)
    scan_progress = Signal(int, int)  # done_points, total_points
    scan_finished = Signal(object)  # ScanTransfer
    iv_finished = Signal(object)  # IvTransfer
    command_ack = Signal(int, bool, str)  # op, ok, message
    error_banner = Signal(str)  # visible status/error alert
    log_message = Signal(str, str)  # category, message

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.converter = HardwareConverter()
        self._io = None
        self._decoder = FrameDecoder()
        self._seq = 0
        self._pending: tuple[int, int, bytes, float] | None = None
        self._queue: deque[tuple[int, bytes]] = deque()
        self.pong: PongInfo | None = None
        self.last_sample: TelemetrySample | None = None
        self.demo_mode = False
        self.adc_tested_ok = False
        self.stream_hz = 50
        self.z_polarity = 1
        self.z_min = 10000
        self.z_max = 50000
        self.ctrl_flags = 7
        self._self_test_mask = 1
        self._scan_tx: ScanTransfer | None = None
        self._iv_tx: IvTransfer | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(15)
        self._timer.timeout.connect(self._poll)

    @property
    def is_connected(self) -> bool:
        return self._io is not None and self.pong is not None

    @property
    def z_limits(self) -> tuple[int, int]:
        return (self.z_min, self.z_max)

    def connect_serial(self, port_name: str, baudrate: int = 115200) -> None:
        self.disconnect_device()
        port = serial.Serial(port_name, baudrate, timeout=0, write_timeout=0.25)
        try:
            port.dtr = True
            port.rts = True
            port.reset_input_buffer()
        except Exception:
            port.close()
            raise
        self._start_link(port, demo=False, label=port_name)

    def connect_mock(self) -> None:
        self.disconnect_device()
        self._start_link(MockH7Link(), demo=True, label="模拟设备 (Mock H7)")

    def _start_link(self, io_obj, *, demo: bool, label: str) -> None:
        self._io = io_obj
        self.demo_mode = demo
        self._decoder.reset()
        self._pending = None
        self._queue.clear()
        self.pong = None
        self.last_sample = None
        self.adc_tested_ok = False
        self._scan_tx = None
        self._iv_tx = None
        self._timer.start()
        self.log_message.emit("System", f"正在连接 {label}，发送 PING 握手...")
        self._transmit_now(Cmd.PING, b"")

    def disconnect_device(self) -> None:
        self._timer.stop()
        if self._io is not None:
            try:
                if self.pong is not None:
                    self._io.write(build_frame(Cmd.STOP, (self._seq + 1) & 0xFF))
                    self._io.write(build_frame(Cmd.SET_STREAM, (self._seq + 2) & 0xFF, payload_stream_off()))
            except Exception:
                pass
            try:
                self._io.close()
            except Exception:
                pass
        was_open = self._io is not None
        self._io = None
        self.pong = None
        self._pending = None
        self._queue.clear()
        self._scan_tx = None
        self._iv_tx = None
        self.adc_tested_ok = False
        if was_open:
            self.connected_changed.emit(False, "未连接")
            self.log_message.emit("System", "设备已断开")

    # --- High-level command API ---

    def send_command(self, op: int, payload: bytes = b"", *, urgent: bool = False, coalesce_dac: bool = False) -> None:
        if self._io is None:
            raise RuntimeError("设备未连接")
        if urgent or op == Cmd.STOP:
            self._queue.clear()
            self._scan_tx = None
            self._iv_tx = None
            self._pending = None
            self._transmit_now(op, payload)
            return
        if self._pending is None:
            self._transmit_now(op, payload)
            return
        # Coalesce rapid slider DAC writes for the same channel so queue never lags behind
        if coalesce_dac and op == Cmd.DAC_SET_ONE and len(payload) >= 1:
            ch = payload[0]
            for i in range(len(self._queue) - 1, -1, -1):
                q_op, q_p = self._queue[i]
                if q_op == Cmd.DAC_SET_ONE and len(q_p) >= 1 and q_p[0] == ch:
                    self._queue[i] = (op, payload)
                    return
        self._queue.append((op, payload))

    def emergency_stop(self) -> None:
        if self._io is None:
            return
        self.log_message.emit("System", "发送紧急停止 (CMD_STOP)")
        self.send_command(Cmd.STOP, b"", urgent=True)

    def reset_controller(self) -> None:
        self.adc_tested_ok = False
        self.send_command(Cmd.RESET)

    def run_self_test(self, mask: int = 1) -> None:
        self._self_test_mask = mask
        self.send_command(Cmd.SELF_TEST, bytes((mask,)))

    def set_stream_rate(self, rate_hz: int, enabled: bool = True) -> None:
        self.stream_hz = max(1, min(100, int(rate_hz)))
        if not enabled:
            self.send_command(Cmd.SET_STREAM, payload_stream_off())
        else:
            ext = self.pong.supports_extended_telemetry if self.pong else True
            self.send_command(Cmd.SET_STREAM, payload_stream(ext, self.stream_hz))

    def set_adc_range(self, range_idx: int) -> None:
        self.send_command(Cmd.SET_ADC_RANGE, bytes((range_idx & 3,)))

    def set_ctrl_cfg(self, z_polarity: int, z_min: int, z_max: int, flags: int) -> None:
        pol = 1 if z_polarity >= 0 else -1
        if z_min >= z_max:
            raise ValueError("Z 下限必须小于 Z 上限")
        self.z_polarity = pol
        self.z_min = int(z_min)
        self.z_max = int(z_max)
        self.ctrl_flags = int(flags) & 0x0F
        if self.pong and not self.pong.supports_ctrl_cfg:
            self.log_message.emit(
                "System",
                f"提示：当前板端为旧固件 {self.pong.version_text}，请烧录统一固件 v1.9 以启用动态 Z 方向与保护配置",
            )
            return
        self.send_command(Cmd.SET_CTRL_CFG, payload_ctrl_cfg(pol, z_min, z_max, flags))

    def set_dac_one(self, channel: DacChannel, code: int, *, coalesce: bool = False) -> None:
        cur = list(self.last_sample.dac) if self.last_sample else [DAC_MID] * 4
        cur[int(channel)] = code
        if channel in (DacChannel.X, DacChannel.Y, DacChannel.Z):
            self.converter.check_rails(cur[0], cur[1], cur[2])
        self.send_command(Cmd.DAC_SET_ONE, payload_dac_one(channel, code), coalesce_dac=coalesce)

    def set_dac_all(self, x: int, y: int, z: int, bias: int) -> None:
        self.converter.check_rails(x, y, z)
        self.send_command(Cmd.DAC_SET_ALL, payload_dac_all(x, y, z, bias))

    def zero_all_dacs(self) -> None:
        self.set_dac_all(DAC_MID, DAC_MID, DAC_MID, DAC_MID)

    def configure_wave(self, channel: int, mode: int, freq_hz: int, amp_mv: int, offset_mv: int) -> None:
        self.send_command(Cmd.DAC_WAVE_CFG, payload_wave(channel, mode, freq_hz, amp_mv, offset_mv))

    def motor_move(self, steps: int, delay_us: int = 1500) -> None:
        self.send_command(Cmd.MOTOR_MOVE, payload_motor_move(steps, delay_us))

    def motor_jog(self, direction: int, delay_us: int = 1500) -> None:
        self.send_command(Cmd.MOTOR_JOG, payload_motor_jog(direction, delay_us))

    def motor_zero(self) -> None:
        self.send_command(Cmd.MOTOR_ZERO)

    def start_approach(
        self,
        target_code: int,
        interval_steps: int,
        max_steps: int,
        kp: float,
        ki: float,
        kd: float,
        direction: int,
        hold_ms: int,
        limit_pa: int,
    ) -> None:
        p = payload_approach(target_code, interval_steps, max_steps, kp, ki, kd, direction, hold_ms, limit_pa)
        self.send_command(Cmd.APPROACH_START, p)

    def configure_pid(
        self, kp: float, ki: float, kd: float, target_code: int, enable: bool, limit_pa: int = 3000
    ) -> None:
        self.send_command(Cmd.PID_CFG, payload_pid(kp, ki, kd, target_code, enable, limit_pa))

    def start_scan(self, x0: int, x1: int, nx: int, y0: int, y1: int, ny: int, samples: int) -> None:
        self._scan_tx = ScanTransfer(x0, x1, nx, y0, y1, ny, samples)
        self.send_command(Cmd.SCAN_START, payload_scan(x0, x1, nx, y0, y1, ny, samples))

    def start_iv(self, start_code: int, end_code: int, step: int, samples: int) -> None:
        self._iv_tx = IvTransfer(start_code, end_code, step, samples)
        self.send_command(Cmd.IV_START, payload_iv(start_code, end_code, step, samples))

    # --- Internal serial I/O & dispatch ---

    def _transmit_now(self, op: int, payload: bytes) -> None:
        if self._io is None:
            return
        self._seq = (self._seq + 1) & 0xFF
        raw = build_frame(op, self._seq, payload)
        try:
            written = self._io.write(raw)
            if written != len(raw):
                raise OSError("串口写入不完整")
        except Exception as exc:
            msg = f"发送 {CMD_NAMES.get(op, hex(op))} 失败: {exc}"
            self.log_message.emit("Error", msg)
            self.error_banner.emit(msg)
            self.disconnect_device()
            return
        timeout = 3.5 if op in (Cmd.RESET, Cmd.SELF_TEST) else 2.0
        self._pending = (op, self._seq, payload, time.monotonic() + timeout)

    def _pump_queue(self) -> None:
        if self._pending is None and self._queue and self._io is not None:
            op, payload = self._queue.popleft()
            self._transmit_now(op, payload)

    def _poll(self) -> None:
        if self._io is None:
            return
        try:
            waiting = self._io.in_waiting
            data = self._io.read(min(65536, waiting)) if waiting else b""
            for evt, seq, payload in self._decoder.feed(data):
                self._dispatch_event(evt, seq, payload)
        except Exception as exc:
            msg = f"串口读取异常: {exc}"
            self.log_message.emit("Error", msg)
            self.error_banner.emit(msg)
            self.disconnect_device()
            return

        if self._pending and time.monotonic() > self._pending[3]:
            op = self._pending[0]
            self._pending = None
            name = CMD_NAMES.get(op, hex(op))
            msg = f"指令超时: {name}"
            self.log_message.emit("Error", msg)
            self.error_banner.emit(msg)
            self.command_ack.emit(op, False, msg)
            if op == Cmd.PING:
                self.disconnect_device()
                return
            self._pump_queue()

    def _dispatch_event(self, evt: int, seq: int, payload: bytes) -> None:
        if evt == Evt.PONG:
            if self._pending and self._pending[0] == Cmd.PING and self._pending[1] == seq:
                self._pending = None
                info = PongInfo.parse(payload)
                if info.major != 1 or info.pinout != 2:
                    msg = f"不兼容的固件版本: {info.version_text}"
                    self.log_message.emit("Error", msg)
                    self.error_banner.emit(msg)
                    self.disconnect_device()
                    return
                self.pong = info
                mode_tag = " [模拟]" if self.demo_mode else ""
                self.connected_changed.emit(True, f"{info.version_text}{mode_tag}")
                self.log_message.emit("System", f"握手成功: {info.version_text}，启动 {self.stream_hz} Hz 遥测")
                self.set_stream_rate(self.stream_hz, True)
            return

        if evt == Evt.ACK:
            if len(payload) != 2:
                return
            acked_op, err = payload[0], payload[1]
            if self._pending and self._pending[1] == seq and self._pending[0] == acked_op:
                self._pending = None
            ok = err == 0
            err_msg = ERR_NAMES[err] if err < len(ERR_NAMES) else f"错误码 {err}"
            name = CMD_NAMES.get(acked_op, hex(acked_op))
            if not ok:
                if acked_op == Cmd.SCAN_START:
                    self._scan_tx = None
                elif acked_op == Cmd.IV_START:
                    self._iv_tx = None
                full = f"{name} 失败: {err_msg}"
                self.log_message.emit("Error", full)
                self.error_banner.emit(full)
            self.command_ack.emit(acked_op, ok, err_msg)
            self._pump_queue()
            return

        if evt == Evt.TELEMETRY:
            try:
                sample = TelemetrySample.parse(payload)
            except ValueError as exc:
                self.log_message.emit("Error", str(exc))
                return
            self.last_sample = sample
            self.telemetry_received.emit(sample)
            return

        if evt == Evt.SELF_TEST:
            report = SelfTestReport.parse(payload, self._self_test_mask)
            if report.mask & 1:
                self.adc_tested_ok = report.adc_ok
            status = "通过" if report.passed else "异常"
            self.log_message.emit(
                "SelfTest",
                f"自检{status} | ID={report.id_readback} RVS=({report.rvs_low},{report.rvs_high}) "
                f"Alarm=0x{report.alarm:04X} Raw={report.raw}",
            )
            self.self_test_received.emit(report)
            return

        if evt == Evt.APPROACH_STATUS:
            prog = ApproachProgress.parse(payload)
            self.approach_progress.emit(prog)
            return

        if evt == Evt.SCAN_LINE and self._scan_tx is not None:
            try:
                done = self._scan_tx.feed(payload)
            except ValueError as exc:
                self.log_message.emit("Scan", f"扫描帧异常: {exc}")
                self._scan_tx = None
                return
            self.scan_progress.emit(len(self._scan_tx.adc), self._scan_tx.total)
            if done:
                tx = self._scan_tx
                self._scan_tx = None
                self.scan_finished.emit(tx)
            elif len(self._scan_tx.z) == len(self._scan_tx.adc) and len(self._scan_tx.adc) > 0:
                self.scan_updated.emit(self._scan_tx)
            return

        if evt == Evt.IV_CHUNK and self._iv_tx is not None:
            try:
                done = self._iv_tx.feed(payload)
            except ValueError as exc:
                self.log_message.emit("Curve", f"I-V 帧异常: {exc}")
                self._iv_tx = None
                return
            if done:
                tx = self._iv_tx
                self._iv_tx = None
                self.iv_finished.emit(tx)
            return
