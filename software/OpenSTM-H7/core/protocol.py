"""STM32H723 SELF/H2 binary protocol frame codec, commands, and event parsers."""

from __future__ import annotations

import binascii
import math
import struct
import time
from dataclasses import dataclass
from enum import IntEnum

from core.converter import ADC_RANGES

SOF = b"\xaa\x55"
MAX_PAYLOAD = 238


class Cmd(IntEnum):
    PING = 0x01
    STOP = 0x02
    RESET = 0x03
    SELF_TEST = 0x04
    SET_STREAM = 0x05
    SET_BOARD = 0x06
    SET_ADC_RANGE = 0x07
    SET_CTRL_CFG = 0x08
    SET_XY_RANGE = 0x09
    DAC_SET_ONE = 0x10
    DAC_SET_ALL = 0x11
    DAC_WAVE_CFG = 0x12
    CROSSTALK = 0x13
    PA4_SAW = 0x14
    MOTOR_MOVE = 0x20
    MOTOR_JOG = 0x21
    MOTOR_ZERO = 0x22
    APPROACH_START = 0x30
    PID_CFG = 0x31
    SCAN_START = 0x32
    IV_START = 0x33


class Evt(IntEnum):
    ACK = 0x80
    PONG = 0x81
    TELEMETRY = 0x82
    SELF_TEST = 0x83
    SCAN_LINE = 0x84
    IV_CHUNK = 0x85
    CROSSTALK = 0x86
    APPROACH_STATUS = 0x87


class DacChannel(IntEnum):
    X = 0
    Y = 1
    Z = 2
    BIAS = 3


class WaveMode(IntEnum):
    OFF = 0
    SAW = 1
    TRIANGLE = 2
    SINE = 3


class CtrlFlag(IntEnum):
    BASELINE_CHECK = 1 << 0
    POLARITY_CHECK = 1 << 1
    # Bit 2 is retired. Never send it to v1.9 boards that still implement it.
    DAC_ALERT = 1 << 3


DEFAULT_CTRL_FLAGS = CtrlFlag.BASELINE_CHECK | CtrlFlag.POLARITY_CHECK
ACTIVE_CTRL_FLAGS = DEFAULT_CTRL_FLAGS | CtrlFlag.DAC_ALERT


CMD_NAMES: dict[int, str] = {
    Cmd.PING: "握手",
    Cmd.STOP: "急停",
    Cmd.RESET: "复位",
    Cmd.SELF_TEST: "硬件自检",
    Cmd.SET_STREAM: "遥测流",
    Cmd.SET_BOARD: "板型切换",
    Cmd.SET_ADC_RANGE: "ADC量程",
    Cmd.SET_CTRL_CFG: "控制配置",
    Cmd.DAC_SET_ONE: "单路DAC",
    Cmd.DAC_SET_ALL: "四路DAC",
    Cmd.DAC_WAVE_CFG: "测试波形",
    Cmd.MOTOR_MOVE: "步进移动",
    Cmd.MOTOR_JOG: "步进点动",
    Cmd.MOTOR_ZERO: "步进清零",
    Cmd.APPROACH_START: "自动逼近",
    Cmd.PID_CFG: "PID恒流",
    Cmd.SCAN_START: "光栅扫描",
    Cmd.IV_START: "I-V扫描",
}

ERR_NAMES = ("正常", "长度错误", "参数无效", "设备忙", "硬件故障", "CRC错误", "未知指令")
SYS_STATES = ("空闲", "步进", "波形", "逼近", "恒流", "扫描", "I-V", "故障")
APPROACH_STAGES = (
    "待机",
    "基线测量",
    "Z 粗搜",
    "Z 精搜",
    "定点确认",
    "Z 回缩",
    "电机进给",
    "等待稳定",
    "恒流反馈",
    "已停止",
)
APPROACH_REASONS = (
    "",
    "手动停止",
    "步数用尽未达标",
    "ADC 采样无效",
    "基线偏高或波动大",
    "超过保护电流",
    "电机指令失败",
    "确认未达标或反号",
    "进给前电流偏高",
    "旧固件低电流回撤",  # Legacy reason 9. Keep subsequent wire IDs unchanged.
    "基线均值/中位数超限",
    "基线噪声超限",
    "回缩连续达标",
    "基线越界",
    "DAC 欠压/供电异常 (DAC_ALERT)",
)

_TLM_STRUCT = struct.Struct("<I5HBiBBB")
_APPROACH_25 = struct.Struct("<HHI3fbHH")
_PID_17 = struct.Struct("<3fHBH")
_SELF_TEST_STRUCT = struct.Struct("<BBBHHH2B")
_PROGRESS_SHORT = struct.Struct("<BBIIH")
_PROGRESS_DETAIL = struct.Struct("<BBII6HBBH")


def build_frame(op: int, seq: int, payload: bytes = b"") -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"帧负载超长: {len(payload)} > {MAX_PAYLOAD}")
    body = bytes((len(payload) + 2, op & 0xFF, seq & 0xFF)) + payload
    crc = binascii.crc_hqx(body, 0xFFFF)
    return SOF + body + struct.pack("<H", crc)


class FrameDecoder:
    """Streaming binary frame parser with CRC16-CCITT verification."""

    def __init__(self) -> None:
        self.buf = bytearray()
        self.crc_errors = 0
        self.last_rx = time.monotonic()

    def reset(self) -> None:
        self.buf.clear()

    def feed(self, data: bytes) -> list[tuple[int, int, bytes]]:
        now = time.monotonic()
        stale = (now - self.last_rx) > 0.12
        if data:
            self.last_rx = now
            self.buf.extend(data)
        frames: list[tuple[int, int, bytes]] = []
        b = self.buf
        while len(b) >= 3:
            idx = b.find(SOF)
            if idx < 0:
                b[:] = b"\xaa" if b[-1] == 0xAA else b""
                break
            if idx > 0:
                del b[:idx]
            if len(b) < 3:
                break
            frame_len = b[2] + 5
            if frame_len < 7 or frame_len > MAX_PAYLOAD + 7:
                del b[0]
                continue
            if len(b) < frame_len:
                if stale:
                    del b[0]
                    stale = False
                    continue
                break
            expected_crc = int.from_bytes(b[frame_len - 2 : frame_len], "little")
            actual_crc = binascii.crc_hqx(b[2 : frame_len - 2], 0xFFFF)
            if actual_crc != expected_crc:
                self.crc_errors += 1
                del b[0]
                continue
            frames.append((b[3], b[4], bytes(b[5 : frame_len - 2])))
            del b[:frame_len]
        return frames


@dataclass(frozen=True)
class PongInfo:
    major: int
    minor: int
    pinout: int
    uptime_ms: int

    @property
    def supports_extended_telemetry(self) -> bool:
        return self.minor >= 5

    @property
    def supports_ctrl_cfg(self) -> bool:
        return self.minor >= 9

    @property
    def version_text(self) -> str:
        return f"H2 v{self.major}.{self.minor} (pin v{self.pinout})"

    @classmethod
    def parse(cls, payload: bytes) -> "PongInfo":
        if len(payload) != 7:
            raise ValueError(f"PONG 长度异常: {len(payload)}")
        major, minor, pinout, uptime = struct.unpack("<BBBI", payload)
        return cls(major, minor, pinout, uptime)


@dataclass(frozen=True)
class TelemetrySample:
    ms: int
    dac: tuple[int, int, int, int]
    raw: int
    flags: int
    stepper_pos: int
    state: int
    wave_ch: int
    wave_mode: int
    q16: int | None = None

    @classmethod
    def parse(cls, payload: bytes) -> "TelemetrySample":
        if len(payload) not in (_TLM_STRUCT.size, _TLM_STRUCT.size + 4):
            raise ValueError(f"遥测帧长度异常: {len(payload)}")
        ts, dx, dy, dz, db, raw, flags, pos, state, wch, wmode = _TLM_STRUCT.unpack_from(payload)
        q16 = struct.unpack("<I", payload[_TLM_STRUCT.size :])[0] if len(payload) > _TLM_STRUCT.size else None
        return cls(ts, (dx, dy, dz, db), raw, flags, pos, state, wch, wmode, q16)

    @property
    def range_idx(self) -> int:
        return (self.flags >> 3) & 3

    @property
    def range_spec(self):
        return ADC_RANGES[self.range_idx]

    @property
    def measured_code(self) -> float:
        return float(self.raw) if self.q16 is None else (self.q16 / 65536.0)

    @property
    def valid(self) -> bool:
        return (
            (self.flags & 0xE7) == 1
            and 0 < self.raw < 65535
            and self.state < 7
            and 0 < self.measured_code < 65535
        )

    @property
    def state_name(self) -> str:
        return SYS_STATES[self.state] if 0 <= self.state < len(SYS_STATES) else f"未知({self.state})"

    @property
    def dac_alert(self) -> bool:
        return bool(self.flags & 0x80)

    @property
    def fault_summary(self) -> str:
        if self.valid:
            return ""
        issues: list[str] = []
        if self.flags & 0x80:
            issues.append("DAC欠压/过温告警(请查±15V)")
        if self.flags & 0x40:
            issues.append("ADC自检失败")
        if self.flags & 0x20:
            issues.append("ADC量程异常(可能掉电复位)")
        if self.flags & 0x02:
            issues.append("ADC AVDD欠压")
        if self.flags & 0x04:
            issues.append("ADC AVDD过压")
        if not (self.flags & 0x01):
            issues.append("RVS无效")
        if self.raw in (0, 65535):
            issues.append("ADC满量程饱和")
        if self.state >= 7:
            issues.append("控制器故障")
        return "、".join(issues)


@dataclass(frozen=True)
class SelfTestReport:
    flags: int
    rvs_low: int
    rvs_high: int
    id_readback: int
    alarm: int
    raw: int
    dac_ok: bool
    motor_ok: bool
    mask: int

    @classmethod
    def parse(cls, payload: bytes, mask: int = 1) -> "SelfTestReport":
        if len(payload) != _SELF_TEST_STRUCT.size:
            raise ValueError(f"自检帧长度异常: {len(payload)}")
        f, lo, hi, ident, alarm, raw, dac, motor = _SELF_TEST_STRUCT.unpack(payload)
        return cls(f, lo, hi, ident, alarm, raw, bool(dac), bool(motor), mask)

    @property
    def adc_ok(self) -> bool:
        return (
            (self.flags & 3) == 3
            and (self.rvs_low, self.rvs_high, self.id_readback) == (0, 1, 10)
            and (self.alarm & 0xC0C0) == 0
            and 0 < self.raw < 65535
        )

    @property
    def passed(self) -> bool:
        ok = True
        if self.mask & 1:
            ok = ok and self.adc_ok
        if self.mask & 2:
            ok = ok and bool(self.flags & 4) and self.dac_ok
        if self.mask & 4:
            ok = ok and bool(self.flags & 8) and self.motor_ok
        return ok


@dataclass(frozen=True)
class ApproachProgress:
    stage: int
    reason: int
    done_steps: int
    total_steps: int
    baseline: int = 0
    mean: int = 0
    span: int = 0
    sigma: int = 0
    peak: int = 0
    target: int = 0
    groups: int = 0
    excursions: int = 0
    core_span: int = 0

    @classmethod
    def parse(cls, payload: bytes) -> "ApproachProgress":
        if len(payload) == _PROGRESS_DETAIL.size:
            return cls(*_PROGRESS_DETAIL.unpack(payload))
        if len(payload) == _PROGRESS_SHORT.size:
            st, rs, done, total, base = _PROGRESS_SHORT.unpack(payload)
            return cls(st, rs, done, total, baseline=base)
        raise ValueError(f"逼近状态帧长度异常: {len(payload)}")

    @property
    def stage_name(self) -> str:
        return APPROACH_STAGES[self.stage] if 0 <= self.stage < len(APPROACH_STAGES) else f"阶段{self.stage}"

    @property
    def reason_text(self) -> str:
        return APPROACH_REASONS[self.reason] if 0 <= self.reason < len(APPROACH_REASONS) else f"原因{self.reason}"


class ScanTransfer:
    """Accumulates paired Z / ADC raster scan chunks (EVT_SCAN_LINE)."""

    def __init__(self, x0: int, x1: int, nx: int, y0: int, y1: int, ny: int, samples: int) -> None:
        self.x0, self.x1, self.nx = x0, x1, nx
        self.y0, self.y1, self.ny = y0, y1, ny
        self.samples = samples
        self.total = nx * ny
        self.z: list[int] = []
        self.adc: list[int] = []
        self.done = False

    def feed(self, payload: bytes) -> bool:
        row, col, count, ch = struct.unpack_from("<HHBB", payload)
        if row == 65535:
            if len(self.z) != self.total or len(self.adc) != self.total:
                raise ValueError(f"扫描结束但数据不完整: z={len(self.z)}, adc={len(self.adc)}, expect={self.total}")
            self.done = True
            return True
        if ch not in (0, 1) or len(payload) != 6 + 2 * count:
            raise ValueError("扫描分片格式异常")
        vals = struct.unpack(f"<{count}H", payload[6:])
        (self.z if ch == 0 else self.adc).extend(vals)
        return False


class IvTransfer:
    """Accumulates I-V curve chunks (EVT_IV_CHUNK)."""

    def __init__(self, start_code: int, end_code: int, step: int, samples: int) -> None:
        self.start_code = start_code
        self.end_code = end_code
        self.step = step
        self.samples = samples
        self.total = 1 + math.ceil(abs(end_code - start_code) / step)
        self.bias_codes: list[int] = []
        self.adc_codes: list[int] = []
        self.done = False

    def feed(self, payload: bytes) -> bool:
        offset, count = struct.unpack_from("<HB", payload)
        if len(payload) != 3 + 4 * count:
            raise ValueError("I-V 分片长度异常")
        if count == 0:
            self.done = True
            return True
        if offset != len(self.bias_codes):
            raise ValueError(f"I-V 分片错位: offset={offset}, current={len(self.bias_codes)}")
        for bcode, acode in struct.iter_unpack("<HH", payload[3:]):
            self.bias_codes.append(bcode)
            self.adc_codes.append(acode)
        return False


# --- Command payload builders ---

def payload_stream(extended: bool, rate_hz: int) -> bytes:
    mode = 2 if extended else 1
    return struct.pack("<BH", mode, max(1, min(100, int(rate_hz))))


def payload_stream_off() -> bytes:
    return struct.pack("<BH", 0, 50)


def payload_dac_one(channel: int, code: int) -> bytes:
    return struct.pack("<BH", int(channel), max(0, min(65535, int(code))))


def payload_dac_all(x: int, y: int, z: int, bias: int) -> bytes:
    return struct.pack("<4H", x, y, z, bias)


def payload_wave(channel: int, mode: int, freq_hz: int, amp_mv: int, offset_mv: int) -> bytes:
    return struct.pack("<BBHhh", int(channel), int(mode), int(freq_hz), int(amp_mv), int(offset_mv))


def payload_motor_move(steps: int, delay_us: int) -> bytes:
    delay_us = max(900, min(65535, int(delay_us)))
    return struct.pack("<iH", int(steps), delay_us)


def payload_motor_jog(direction: int, delay_us: int) -> bytes:
    delay_us = max(900, min(65535, int(delay_us)))
    return struct.pack("<bH", int(direction), delay_us)


def payload_approach(
    target_code: int,
    interval_steps: int,
    max_steps: int,
    kp: float,
    ki: float,
    kd: float,
    direction: int,
    hold_ms: int,
    limit_pa: int,
) -> bytes:
    return _APPROACH_25.pack(
        int(target_code),
        int(interval_steps),
        int(max_steps),
        float(kp),
        float(ki),
        float(kd),
        int(direction),
        max(5, min(50, int(hold_ms))),
        max(1, min(5000, int(limit_pa))),
    )


def payload_pid(kp: float, ki: float, kd: float, target_code: int, enable: bool, limit_pa: int = 3000) -> bytes:
    if not enable:
        return struct.pack("<3fHB", 0.0, 0.0, 0.0, 0, 0)
    return _PID_17.pack(
        float(kp),
        float(ki),
        float(kd),
        int(target_code),
        1,
        max(1, min(5000, int(limit_pa))),
    )


def payload_scan(x0: int, x1: int, nx: int, y0: int, y1: int, ny: int, samples: int) -> bytes:
    return struct.pack("<7H", x0, x1, nx, y0, y1, ny, samples)


def payload_iv(start_code: int, end_code: int, step: int, samples: int) -> bytes:
    return struct.pack("<4H", start_code, end_code, step, samples)


def payload_ctrl_cfg(z_polarity: int, z_min: int, z_max: int, flags: int) -> bytes:
    pol = 1 if z_polarity >= 0 else -1
    return struct.pack("<bHHB", pol, max(0, min(65534, int(z_min))), max(1, min(65535, int(z_max))), int(flags) & ACTIVE_CTRL_FLAGS)
