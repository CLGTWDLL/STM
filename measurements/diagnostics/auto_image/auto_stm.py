"""Automated STM debugging, safe auto-approach, PID tuning, and 2D CC imaging for H2/STM32H723.

Runs the entire closed-loop workflow inside ONE continuous USB CDC session
(critical because stm_engine.c disables PID whenever the serial port closes).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import serial
from serial.tools import list_ports

OPENSTM_DIR = Path(__file__).resolve().parents[2] / "OpenSTM-H7"
sys.path.insert(0, str(OPENSTM_DIR))

from core.converter import DAC_MID, HardwareConverter
from core.protocol import (
    APPROACH_REASONS,
    APPROACH_STAGES,
    Cmd,
    CtrlFlag,
    DacChannel,
    ERR_NAMES,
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
    payload_dac_one,
    payload_iv,
    payload_motor_move,
    payload_pid,
    payload_scan,
    payload_stream,
    payload_stream_off,
)

BASE_DIR = Path(__file__).resolve().parent
RUNS_DIR = BASE_DIR / "runs"


def plane_level(mat: np.ndarray) -> np.ndarray:
    h, w = mat.shape
    yy, xx = np.mgrid[0:h, 0:w]
    design = np.column_stack([xx.ravel(), yy.ravel(), np.ones(mat.size)])
    coef, *_ = np.linalg.lstsq(design, mat.ravel(), rcond=None)
    return mat - (design @ coef).reshape(h, w)


def row_median_flatten(mat: np.ndarray) -> np.ndarray:
    row_med = np.median(mat, axis=1, keepdims=True)
    return mat - row_med + np.median(mat)


def row_linear_flatten(mat: np.ndarray) -> np.ndarray:
    h, w = mat.shape
    x = np.arange(w, dtype=np.float64)
    out = np.empty_like(mat, dtype=np.float64)
    for r in range(h):
        c = np.polyfit(x, mat[r], 1)
        out[r] = mat[r] - (c[0] * x + c[1])
    return out


def compute_50hz_amp(t_s: np.ndarray, y: np.ndarray, f0: float = 50.0) -> float:
    if len(t_s) < 16:
        return 0.0
    dt = np.diff(t_s)
    dt = dt[dt > 0]
    if len(dt) == 0:
        return 0.0
    fs = 1.0 / float(np.median(dt))
    if abs(fs - f0) < 2.0 or abs(fs - 2 * f0) < 2.0 or fs < 55.0:
        return 0.0
    t = t_s - t_s[0]
    X = np.column_stack([np.ones_like(t), np.cos(2 * np.pi * f0 * t), np.sin(2 * np.pi * f0 * t)])
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    return float(math.hypot(coef[1], coef[2]))


class StmSession:
    """Synchronous, safety-guarded single-session controller for H2/STM32H723."""

    def __init__(self, port_name: str, preamp_mohm: float = 100.0, use_h2_cal: bool = True):
        self.port_name = port_name
        self.ser: serial.Serial | None = None
        self.dc = FrameDecoder()
        self.cv = HardwareConverter(preamp_mohm, use_h2_cal, 0.0)
        self.seq = 0
        self.last_tlm: TelemetrySample | None = None
        self.last_prog = None
        self.last_self_test: SelfTestReport | None = None
        self.tlm_history: list[TelemetrySample] = []
        self.prog_history: list[tuple[float, dict]] = []
        self.log_lines: list[str] = []
        self.t0 = time.monotonic()
        self.stream_on = False
        self.z_min = 10000
        self.z_max = 55000
        self.z_pol = 1

    def log(self, msg: str) -> None:
        dt = time.monotonic() - self.t0
        line = f"[{dt:7.2f}s] {msg}"
        self.log_lines.append(line)
        print(line, flush=True)

    def open(self) -> PongInfo:
        self.ser = serial.Serial(self.port_name, 115200, timeout=0.02, write_timeout=0.5)
        self.dc.reset()
        time.sleep(0.08)
        self.ser.reset_input_buffer()
        pong = self.ping()
        self.log(f"Connected {self.port_name}: {pong.version_text}, uptime={pong.uptime_ms} ms")
        return pong

    def close(self, retract: bool = True) -> None:
        if self.ser is None or not self.ser.is_open:
            return
        try:
            try:
                self.send_cmd(Cmd.STOP, b"", timeout=0.6)
            except Exception as e:
                self.log(f"Warn STOP on close: {e}")
            if retract:
                try:
                    safe_z = self.z_min if self.z_pol > 0 else self.z_max
                    self.set_dac(DacChannel.Z, safe_z)
                    self.log(f"Safe retract on close: Z -> {safe_z}")
                except Exception as e:
                    self.log(f"Warn retract on close: {e}")
            if self.stream_on:
                try:
                    self.send_cmd(Cmd.SET_STREAM, payload_stream_off(), timeout=0.6)
                    self.stream_on = False
                except Exception:
                    pass
        finally:
            self.ser.close()
            self.log(f"Closed {self.port_name}")

    def _next_seq(self) -> int:
        self.seq = (self.seq + 1) & 0xFF
        return self.seq

    def _poll_frames(self, max_bytes: int = 4096) -> list[tuple[int, int, bytes]]:
        assert self.ser is not None
        waiting = self.ser.in_waiting
        chunk = self.ser.read(max(1, min(max_bytes, waiting)) if waiting else 1)
        if not chunk:
            return []
        return self.dc.feed(chunk)

    def _handle_async(self, op: int, pay: bytes) -> None:
        if op == Evt.TELEMETRY:
            t = TelemetrySample.parse(pay)
            self.last_tlm = t
            self.tlm_history.append(t)
        elif op == Evt.SELF_TEST:
            self.last_self_test = SelfTestReport.parse(pay, mask=1)
        elif op == Evt.APPROACH_STATUS:
            from core.protocol import ApproachProgress
            p = ApproachProgress.parse(pay)
            self.last_prog = p
            self.prog_history.append((
                round(time.monotonic() - self.t0, 3),
                dict(
                    stage=p.stage, stage_name=p.stage_name,
                    reason=p.reason, reason_text=p.reason_text,
                    done_steps=p.done_steps, total_steps=p.total_steps,
                    baseline=p.baseline, mean=p.mean, span=p.span,
                    sigma=p.sigma, peak=p.peak, target=p.target,
                    groups=p.groups, excursions=p.excursions, core_span=p.core_span,
                ),
            ))

    def ping(self, timeout: float = 1.5) -> PongInfo:
        assert self.ser is not None
        seq = self._next_seq()
        self.ser.write(build_frame(Cmd.PING, seq))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for op, s, pay in self._poll_frames():
                if op == Evt.PONG and s == seq:
                    return PongInfo.parse(pay)
                self._handle_async(op, pay)
        raise TimeoutError("PING timeout")

    def send_cmd(self, cmd: Cmd, payload: bytes = b"", timeout: float = 1.5) -> int:
        assert self.ser is not None
        seq = self._next_seq()
        self.ser.write(build_frame(cmd, seq, payload))
        deadline = time.monotonic() + timeout
        ack_err: int | None = None
        while time.monotonic() < deadline:
            frames = self._poll_frames()
            for op, s, pay in frames:
                if op == Evt.ACK and s == seq and len(pay) == 2 and pay[0] == cmd:
                    ack_err = pay[1]
                else:
                    self._handle_async(op, pay)
            if ack_err is not None:
                if ack_err != 0:
                    name = ERR_NAMES[ack_err] if ack_err < len(ERR_NAMES) else f"ERR_{ack_err}"
                    raise RuntimeError(f"CMD {cmd.name} failed: {ack_err} ({name})")
                return ack_err
        raise TimeoutError(f"ACK timeout for {cmd.name}")

    def set_stream(self, on: bool, hz: int = 50) -> None:
        if on:
            self.send_cmd(Cmd.SET_STREAM, payload_stream(True, hz))
            self.stream_on = True
        else:
            self.send_cmd(Cmd.SET_STREAM, payload_stream_off())
            self.stream_on = False

    def collect_telemetry(self, duration_s: float) -> list[TelemetrySample]:
        samples: list[TelemetrySample] = []
        deadline = time.monotonic() + duration_s
        while time.monotonic() < deadline:
            for op, s, pay in self._poll_frames():
                self._handle_async(op, pay)
                if op == Evt.TELEMETRY and self.last_tlm is not None:
                    samples.append(self.last_tlm)
        return samples

    def self_test_adc(self, timeout: float = 2.0) -> SelfTestReport:
        self.last_self_test = None
        self.send_cmd(Cmd.SELF_TEST, bytes([1]))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and self.last_self_test is None:
            for op, s, pay in self._poll_frames():
                self._handle_async(op, pay)
        if self.last_self_test is None:
            raise TimeoutError("SELF_TEST timeout")
        rep = self.last_self_test
        self.log(f"ADC self-test: passed={rep.passed} raw={rep.raw} alarm=0x{rep.alarm:04X}")
        return rep

    def set_ctrl_cfg(self, z_pol: int, z_min: int, z_max: int, flags: int) -> None:
        self.send_cmd(Cmd.SET_CTRL_CFG, payload_ctrl_cfg(z_pol, z_min, z_max, flags))
        self.z_pol, self.z_min, self.z_max = z_pol, z_min, z_max
        self.log(f"CTRL_CFG applied: z_pol={z_pol:+d}, z=[{z_min}, {z_max}], flags=0x{flags:02X}")

    def set_dac(self, ch: DacChannel, code: int) -> None:
        self.send_cmd(Cmd.DAC_SET_ONE, payload_dac_one(ch, code))

    def set_bias_mv(self, mv: float) -> int:
        code = HardwareConverter.sample_bias_mv_to_dac_code(mv)
        self.set_dac(DacChannel.BIAS, code)
        self.log(f"Bias set to {mv:+.1f} mV (DAC_BIAS={code})")
        return code

    def current_na(self, t: TelemetrySample, raw: bool = False) -> float:
        code = float(t.raw) if raw else t.measured_code
        return self.cv.adc_code_to_current_na(code, t.range_idx)

    def summarize_samples(self, samples: list[TelemetrySample]) -> dict:
        if not samples:
            return {}
        i_raw = np.array([self.current_na(s, raw=True) for s in samples])
        i_flt = np.array([self.current_na(s, raw=False) for s in samples])
        z_arr = np.array([s.dac[2] for s in samples], dtype=np.float64)
        t_s = np.array([s.ms * 1e-3 for s in samples])
        amp50 = compute_50hz_amp(t_s, i_raw, 50.0)
        return {
            "n": len(samples),
            "state": samples[-1].state,
            "state_name": samples[-1].state_name,
            "dac": list(samples[-1].dac),
            "stepper_pos": samples[-1].stepper_pos,
            "range_idx": samples[-1].range_idx,
            "bias_mv": round(self.cv.dac_code_to_sample_bias_mv(samples[-1].dac[3]), 3),
            "i_raw_med_na": round(float(np.median(i_raw)), 5),
            "i_raw_mean_na": round(float(np.mean(i_raw)), 5),
            "i_raw_std_na": round(float(np.std(i_raw)), 5),
            "i_raw_min_na": round(float(np.min(i_raw)), 5),
            "i_raw_max_na": round(float(np.max(i_raw)), 5),
            "i_flt_med_na": round(float(np.median(i_flt)), 5),
            "i_flt_mean_na": round(float(np.mean(i_flt)), 5),
            "i_flt_std_na": round(float(np.std(i_flt)), 5),
            "amp50_raw_na": round(amp50, 5),
            "z_mean": round(float(np.mean(z_arr)), 1),
            "z_std": round(float(np.std(z_arr)), 2),
            "z_min": int(np.min(z_arr)),
            "z_max": int(np.max(z_arr)),
            "all_valid": all(s.valid for s in samples),
        }

    def run_approach_batch(
        self,
        setpoint_na: float,
        limit_pa: int,
        kp: float,
        ki: float,
        kd: float,
        direction: int,
        batch_steps: int,
        max_steps: int,
        hold_ms: int,
        timeout_s: float = 180.0,
    ) -> dict:
        assert self.last_tlm is not None
        range_idx = self.last_tlm.range_idx
        target_code = self.cv.target_na_to_adc_code(setpoint_na, range_idx)
        self.log(
            f"APPROACH_START: sp={setpoint_na:.3f} nA (target_code={target_code}), "
            f"limit={limit_pa} pA, PID=({kp},{ki},{kd}), dir={direction:+d}, "
            f"batch={batch_steps}, max_steps={max_steps}, hold={hold_ms} ms"
        )
        self.last_prog = None
        pay = payload_approach(target_code, batch_steps, max_steps, kp, ki, kd, direction, hold_ms, limit_pa)
        self.send_cmd(Cmd.APPROACH_START, pay)

        t_start = time.monotonic()
        last_print = 0.0
        last_stage = -1
        last_done = -1
        saw_approach_state = False
        max_abs_i = 0.0
        z_sweep_hits = 0

        while time.monotonic() - t_start < timeout_s:
            for op, s, p in self._poll_frames():
                self._handle_async(op, p)
                if op == Evt.TELEMETRY and self.last_tlm is not None:
                    # Track current only during Z-sweep (Z > z_min + 200) to ignore motor switching transients
                    if self.last_tlm.dac[2] > self.z_min + 200:
                        ai = abs(self.current_na(self.last_tlm))
                        if ai > max_abs_i:
                            max_abs_i = ai
                        if ai >= 0.25:
                            z_sweep_hits += 1
            tlm = self.last_tlm
            prog = self.last_prog
            if tlm is not None and tlm.state == 3:
                saw_approach_state = True
            now = time.monotonic()
            interesting = prog is not None and (
                prog.stage in (3, 4, 8, 9)  # Z精搜, 定点确认, 恒流反馈, 已停止
                or (prog.done_steps != last_done and (prog.done_steps % max(1, batch_steps // 2) == 0 or prog.done_steps == prog.total_steps))
                or (prog.stage != last_stage and now - last_print > 1.5)
                or now - last_print > 4.0
            )
            if interesting:
                z_cur = tlm.dac[2] if tlm else -1
                i_cur = self.current_na(tlm) if tlm else 0.0
                mot = tlm.stepper_pos if tlm else -1
                self.log(
                    f"  [Approach] stage={prog.stage_name} steps={prog.done_steps}/{prog.total_steps} "
                    f"Z={z_cur} mot={mot} I={i_cur:+.4f} nA (zmax={max_abs_i:.3f}) base={prog.baseline} sig={prog.sigma} "
                    f"peak={prog.peak} reason={prog.reason_text or '-'}"
                )
                last_stage = prog.stage
                last_done = prog.done_steps
                last_print = now

            if tlm is not None:
                if tlm.state == 4:  # STATE_CC (PID LOCKED!)
                    self.log(f"TUNNELING LOCKED! Z={tlm.dac[2]}, mot={tlm.stepper_pos}, I={self.current_na(tlm):+.4f} nA")
                    return {
                        "status": "locked", "z": tlm.dac[2], "stepper_pos": tlm.stepper_pos,
                        "max_abs_i": round(max_abs_i, 4), "z_sweep_hits": z_sweep_hits,
                        "done_steps": prog.done_steps if prog else 0,
                        "prog": self.prog_history[-1][1] if self.prog_history else None,
                    }
                if tlm.state == 7:  # STATE_FAULT -> drain companion EVT_APPROACH_STATUS for up to 0.15s
                    drain_until = time.monotonic() + 0.15
                    while time.monotonic() < drain_until and (self.last_prog is None or self.last_prog.reason == 0):
                        for op, s, p in self._poll_frames():
                            self._handle_async(op, p)
                    prog = self.last_prog
                    reason_id = prog.reason if prog else 0
                    reason = prog.reason_text if prog else tlm.fault_summary
                    self.log(f"Approach FAULT (reason={reason_id}): {reason} | fault={tlm.fault_summary} | Z={tlm.dac[2]} mot={tlm.stepper_pos}")
                    return {
                        "status": "fault", "reason_id": reason_id, "reason": reason,
                        "z": tlm.dac[2], "stepper_pos": tlm.stepper_pos,
                        "max_abs_i": round(max_abs_i, 4), "z_sweep_hits": z_sweep_hits,
                        "done_steps": prog.done_steps if prog else 0,
                        "prog": self.prog_history[-1][1] if self.prog_history else None,
                    }
                if saw_approach_state and tlm.state == 0:  # Finished to IDLE (e.g. budget exhausted)
                    drain_until = time.monotonic() + 0.10
                    while time.monotonic() < drain_until and (self.last_prog is None or self.last_prog.stage != 9):
                        for op, s, p in self._poll_frames():
                            self._handle_async(op, p)
                    prog = self.last_prog
                    reason_id = prog.reason if prog else 0
                    reason = prog.reason_text if prog else "IDLE"
                    self.log(f"Approach ended IDLE: {reason} | Z={tlm.dac[2]} mot={tlm.stepper_pos} zmax|I|={max_abs_i:.3f} nA hits={z_sweep_hits}")
                    return {
                        "status": "idle", "reason_id": reason_id, "reason": reason,
                        "z": tlm.dac[2], "stepper_pos": tlm.stepper_pos,
                        "max_abs_i": round(max_abs_i, 4), "z_sweep_hits": z_sweep_hits,
                        "done_steps": prog.done_steps if prog else 0,
                        "prog": self.prog_history[-1][1] if self.prog_history else None,
                    }

        self.send_cmd(Cmd.STOP)
        return {"status": "timeout", "max_abs_i": round(max_abs_i, 4), "z_sweep_hits": z_sweep_hits}

    def gentle_z_lock(self, setpoint_na: float, limit_pa: int, kp: float, ki: float, kd: float, retries: int = 3) -> bool:
        """Slow host-monitored Z-code ramp from z_min -> z_max, with piezo creep pre-soak and early PID handoff."""
        for attempt in range(1, retries + 1):
            self.log(f"GENTLE_Z_LOCK (attempt {attempt}/{retries}): sweeping Z {self.z_min} -> {self.z_max} (target={setpoint_na:.2f} nA)")
            z = self.z_min
            self.set_dac(DacChannel.Z, z)
            self.collect_telemetry(0.15)
            step = 300
            soaked = False
            failed_this_try = False
            while z <= self.z_max:
                self.set_dac(DacChannel.Z, z)
                dwell = 0.025 if step >= 100 else (0.04 if step >= 10 else 0.055)
                samples = self.collect_telemetry(dwell)
                if not samples or not samples[-1].valid:
                    self.set_dac(DacChannel.Z, self.z_min)
                    self.log("GENTLE_Z_LOCK aborted: invalid ADC")
                    failed_this_try = True
                    break
                i_med = float(np.median([self.current_na(s) for s in samples]))
                i_max = float(np.max([abs(self.current_na(s, raw=True)) for s in samples]))
                # Pre-soak piezo at Z ~ 32000 for 2.0s if still at zero current to dissipate fast creep before tunneling
                if not soaked and z >= 32000 and abs(i_med) < 0.08 and i_max < 0.25:
                    soaked = True
                    self.log(f"  [GentleZ] Pre-soaking piezo at Z={z} for 2.0s to dissipate creep...")
                    soak_end = time.monotonic() + 2.0
                    while time.monotonic() < soak_end:
                        ss = self.collect_telemetry(0.25)
                        if ss and float(np.max([abs(self.current_na(s)) for s in ss])) >= 0.20:
                            break
                    samples = self.collect_telemetry(0.05)
                    i_med = float(np.median([self.current_na(s) for s in samples]))
                    i_max = float(np.max([abs(self.current_na(s, raw=True)) for s in samples]))

                if i_max >= limit_pa / 1000.0 * 0.90 or abs(i_med) >= limit_pa / 1000.0 * 0.65:
                    z_back = max(self.z_min, z - 200)
                    self.set_dac(DacChannel.Z, z_back)
                    self.log(f"GENTLE_Z_LOCK spike (med={i_med:+.3f}, max={i_max:.3f} nA) at Z={z} -> backed off to Z={z_back}")
                    s2 = self.collect_telemetry(0.20)
                    i2 = float(np.median([self.current_na(s) for s in s2])) if s2 else 0.0
                    if abs(i2) < limit_pa / 1000.0 * 0.5:
                        z = z_back
                        step = 20 if abs(i2) < 0.12 else 2
                        continue
                    self.set_dac(DacChannel.Z, self.z_min)
                    failed_this_try = True
                    break

                # Engage PID close to setpoint (or >= 0.40 nA) using 20ms-filtered i_med (immune to 50 Hz AC ripple!)
                handoff_na = max(0.35, min(0.80, setpoint_na * 0.50))
                if handoff_na <= abs(i_med) < limit_pa / 1000.0 * 0.65:
                    self.log(f"GENTLE_Z_LOCK reached I={i_med:+.3f} nA at Z={z} -> engaging firmware PID (Kp={kp}, Ki={ki})!")
                    self.set_pid(True, kp, ki, kd, setpoint_na, limit_pa)
                    post = self.collect_telemetry(1.0)
                    if post and post[-1].state == 4:
                        st = self.summarize_samples(post)
                        self.log(f"GENTLE_Z_LOCK PID LOCKED! Z={st['z_mean']:.0f}±{st['z_std']:.1f} I_med={st['i_flt_med_na']:+.4f} nA")
                        return True
                    trace = [(s.dac[2], round(self.current_na(s, True), 2), s.state) for s in post[:10]]
                    self.log(f"GENTLE_Z_LOCK PID did not hold (state={post[-1].state_name if post else 'none'}) trace={trace}")
                    if post and post[-1].state == 7:
                        self.self_test_adc()
                    self.set_dac(DacChannel.Z, self.z_min)
                    failed_this_try = True
                    break

                # Step slowdown driven by 20ms-filtered i_med (ignores 50 Hz raw AC peaks!)
                if abs(i_med) >= 0.22:
                    step = 2
                elif abs(i_med) >= 0.12:
                    step = 10
                elif z >= 36000:
                    step = 50
                else:
                    step = 300
                if z % 5000 < step or step <= 10:
                    self.log(f"  [GentleZ] Z={z} step={step} I_med={i_med:+.4f} nA I_raw_max={i_max:.3f} nA")
                z += step

            if not failed_this_try:
                self.set_dac(DacChannel.Z, self.z_min)
                self.log("GENTLE_Z_LOCK reached z_max without tunneling")
                return False
            time.sleep(0.5)
        return False

    def motor_move_wait(self, steps: int, delay_us: int = 2500, timeout_s: float = 15.0) -> int:
        self.log(f"MOTOR_MOVE: {steps:+d} steps (delay={delay_us} us)")
        self.send_cmd(Cmd.MOTOR_MOVE, payload_motor_move(steps, delay_us))
        deadline = time.monotonic() + timeout_s
        saw_motor = False
        while time.monotonic() < deadline:
            for op, s, p in self._poll_frames():
                self._handle_async(op, p)
            if self.last_tlm is not None:
                if self.last_tlm.state == 1:
                    saw_motor = True
                elif saw_motor and self.last_tlm.state == 0:
                    return self.last_tlm.stepper_pos
                elif self.last_tlm.state == 0 and time.monotonic() - (deadline - timeout_s) > max(0.2, abs(steps) * delay_us * 1e-6 + 0.15):
                    return self.last_tlm.stepper_pos
        return self.last_tlm.stepper_pos if self.last_tlm else 0

    def set_pid(self, enable: bool, kp: float = 0.0, ki: float = 0.0, kd: float = 0.0, setpoint_na: float = 0.8, limit_pa: int = 4000) -> None:
        if not enable:
            self.send_cmd(Cmd.PID_CFG, payload_pid(0, 0, 0, 0, False))
            self.log("PID disabled")
            return
        assert self.last_tlm is not None
        target_code = self.cv.target_na_to_adc_code(setpoint_na, self.last_tlm.range_idx)
        self.send_cmd(Cmd.PID_CFG, payload_pid(kp, ki, kd, target_code, True, limit_pa))
        self.log(f"PID enabled: Kp={kp}, Ki={ki}, Kd={kd}, sp={setpoint_na:.3f} nA, limit={limit_pa} pA")

    def run_iv(self, start_mv: float, end_mv: float, step_codes: int = 32, samples: int = 4, timeout_s: float = 20.0) -> dict:
        c0 = HardwareConverter.sample_bias_mv_to_dac_code(start_mv)
        c1 = HardwareConverter.sample_bias_mv_to_dac_code(end_mv)
        tx = IvTransfer(c0, c1, step_codes, samples)
        self.log(f"IV_START: {start_mv:+.1f}..{end_mv:+.1f} mV (DAC {c0}..{c1}, step={step_codes}, samples={samples})")
        self.send_cmd(Cmd.IV_START, payload_iv(c0, c1, step_codes, samples))
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline and not tx.done:
            for op, s, pay in self._poll_frames():
                if op == Evt.IV_CHUNK:
                    tx.feed(pay)
                else:
                    self._handle_async(op, pay)
                if self.last_tlm and self.last_tlm.state == 7:
                    raise RuntimeError(f"IV aborted with hardware fault: {self.last_tlm.fault_summary}")
        if not tx.done:
            self.send_cmd(Cmd.STOP)
            raise TimeoutError("IV scan timeout")
        range_idx = self.last_tlm.range_idx if self.last_tlm else 3
        bias_mv = [self.cv.dac_code_to_sample_bias_mv(b) for b in tx.bias_codes]
        curr_na = [self.cv.adc_code_to_current_na(a, range_idx) for a in tx.adc_codes]
        slope, intercept = np.polyfit(bias_mv, curr_na, 1) if len(bias_mv) >= 2 else (0.0, 0.0)
        r = float(np.corrcoef(bias_mv, curr_na)[0, 1]) if len(bias_mv) >= 2 and np.std(curr_na) > 1e-12 else 0.0
        self.log(f"IV done: {len(bias_mv)} pts, slope={slope*1000:.2f} pA/mV, r={r:.4f}, I=[{min(curr_na):+.3f}, {max(curr_na):+.3f}] nA")
        return {
            "bias_codes": tx.bias_codes,
            "adc_codes": tx.adc_codes,
            "bias_mv": bias_mv,
            "current_na": curr_na,
            "slope_na_per_mv": float(slope),
            "r": r,
        }

    def run_scan(self, x0: int, x1: int, nx: int, y0: int, y1: int, ny: int, samples: int, timeout_s: float = 180.0) -> dict:
        assert self.last_tlm is not None
        # Verify rail envelope against full Z PID range
        for xv in (self.last_tlm.dac[0], x0, x1):
            for yv in (self.last_tlm.dac[1], y0, y1):
                HardwareConverter.check_rails(xv, yv, self.z_min)
                HardwareConverter.check_rails(xv, yv, self.z_max)

        tx = ScanTransfer(x0, x1, nx, y0, y1, ny, samples)
        self.log(f"SCAN_START: {nx}x{ny} X[{x0}..{x1}] Y[{y0}..{y1}] samples={samples} (state={self.last_tlm.state_name})")
        self.send_cmd(Cmd.SCAN_START, payload_scan(x0, x1, nx, y0, y1, ny, samples))
        t_start = time.monotonic()
        last_pct = -10
        while time.monotonic() - t_start < timeout_s and not tx.done:
            for op, s, pay in self._poll_frames(8192):
                if op == Evt.SCAN_LINE:
                    tx.feed(pay)
                    pct = int(min(len(tx.z), len(tx.adc)) * 100 / max(1, tx.total))
                    if pct >= last_pct + 20:
                        z_cur = self.last_tlm.dac[2] if self.last_tlm else -1
                        i_cur = self.current_na(self.last_tlm) if self.last_tlm else 0.0
                        self.log(f"  [Scan] {pct:3d}% ({len(tx.z)}/{tx.total}) Z={z_cur} I={i_cur:+.3f} nA")
                        last_pct = pct
                else:
                    self._handle_async(op, pay)
                if self.last_tlm and self.last_tlm.state == 7:
                    # Preserve partial complete rows before raising
                    done_rows = min(len(tx.z), len(tx.adc)) // ny
                    partial = None
                    if done_rows >= 8:
                        n_pts = done_rows * ny
                        range_idx = self.last_tlm.range_idx
                        partial = {
                            "x0": x0, "x1": x1, "nx": done_rows, "y0": y0, "y1": y1, "ny": ny, "samples": samples,
                            "elapsed_s": round(time.monotonic() - t_start, 3), "partial": True,
                            "z_mat": np.array(tx.z[:n_pts], dtype=np.float64).reshape((done_rows, ny)),
                            "adc_mat": np.array(tx.adc[:n_pts], dtype=np.uint16).reshape((done_rows, ny)),
                            "i_mat": np.array([self.cv.adc_code_to_current_na(a, range_idx) for a in tx.adc[:n_pts]], dtype=np.float64).reshape((done_rows, ny)),
                        }
                    err = RuntimeError(f"Scan aborted at {len(tx.z)}/{tx.total} ({done_rows}/{nx} rows) with hardware fault: {self.last_tlm.fault_summary}")
                    err.partial_scan = partial  # type: ignore[attr-defined]
                    raise err
        if not tx.done:
            self.send_cmd(Cmd.STOP)
            raise TimeoutError(f"Scan timeout at {len(tx.z)}/{tx.total}")
        elapsed = time.monotonic() - t_start
        range_idx = self.last_tlm.range_idx if self.last_tlm else 3
        z_mat = np.array(tx.z, dtype=np.float64).reshape((nx, ny))
        adc_mat = np.array(tx.adc, dtype=np.uint16).reshape((nx, ny))
        i_mat = np.array([self.cv.adc_code_to_current_na(a, range_idx) for a in tx.adc], dtype=np.float64).reshape((nx, ny))
        self.log(
            f"SCAN_DONE in {elapsed:.2f}s | Z=[{z_mat.min():.0f}, {z_mat.max():.0f}] std={z_mat.std():.1f} | "
            f"I=[{i_mat.min():+.3f}, {i_mat.max():+.3f}] med={np.median(i_mat):+.3f} std={i_mat.std():.3f} nA"
        )
        return {
            "x0": x0, "x1": x1, "nx": nx, "y0": y0, "y1": y1, "ny": ny, "samples": samples,
            "elapsed_s": round(elapsed, 3),
            "z_mat": z_mat, "adc_mat": adc_mat, "i_mat": i_mat,
        }


def save_scan_artifacts(out_dir: Path, scan: dict, title_prefix: str = "") -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    z_mat = scan["z_mat"]
    adc_mat = scan["adc_mat"]
    i_mat = scan["i_mat"]

    np.savetxt(out_dir / "Z.csv", z_mat, delimiter=",", fmt="%.0f")
    np.savetxt(out_dir / "ADC.csv", adc_mat, delimiter=",", fmt="%d")
    np.savetxt(out_dir / "Current_nA.csv", i_mat, delimiter=",", fmt="%.6f")

    z_plane = plane_level(z_mat)
    z_rowmed = row_median_flatten(z_mat)
    z_rowlin = row_linear_flatten(z_mat)

    # Compute 2D FFT of Hann-windowed plane-leveled Z
    h, w = z_mat.shape
    wy = np.hanning(h)[:, None]
    wx = np.hanning(w)[None, :]
    fft_mag = np.log1p(np.abs(np.fft.fftshift(np.fft.fft2((z_rowlin - np.mean(z_rowlin)) * wy * wx))))

    # Adjacent row correlation (measure of spatial continuity vs random noise)
    row_corrs = []
    for r in range(h - 1):
        a, b = z_rowlin[r], z_rowlin[r + 1]
        if np.std(a) > 1e-9 and np.std(b) > 1e-9:
            row_corrs.append(float(np.corrcoef(a, b)[0, 1]))
    adj_row_r = float(np.median(row_corrs)) if row_corrs else 0.0

    # Save individual PNGs
    for name, arr, cmap in [
        ("Z_raw.png", z_mat, "inferno"),
        ("Z_plane.png", z_plane, "inferno"),
        ("Z_linefit.png", z_rowlin, "inferno"),
        ("Current.png", i_mat, "viridis"),
    ]:
        lo, hi = np.percentile(arr, [1, 99])
        if hi <= lo:
            lo, hi = float(arr.min()), float(arr.max()) + 1e-6
        plt.imsave(out_dir / name, np.clip(arr, lo, hi), cmap=cmap)

    # Save 2x3 comprehensive diagnostic report
    fig, axes = plt.subplots(2, 3, figsize=(14, 8.5), dpi=130)
    fig.suptitle(
        f"{title_prefix} {h}x{w} | X[{scan['x0']}..{scan['x1']}] Y[{scan['y0']}..{scan['y1']}] "
        f"| Z=[{z_mat.min():.0f},{z_mat.max():.0f}] | I_med={np.median(i_mat):+.3f}±{i_mat.std():.3f} nA "
        f"| adj_row_r={adj_row_r:+.3f}",
        fontsize=10,
    )
    panels = [
        (axes[0, 0], z_mat, "inferno", "Raw Topography Z (code)", False),
        (axes[0, 1], z_plane, "inferno", "Plane-Leveled Z (code)", True),
        (axes[0, 2], z_rowlin, "inferno", "Row-Linear Flattened Z (code)", True),
        (axes[1, 0], i_mat, "viridis", "Tunneling Current I (nA)", True),
        (axes[1, 1], fft_mag, "magma", "2D FFT log(1+|F(Z)|)", False),
    ]
    for ax, arr, cmap, ttl, clip in panels:
        if clip:
            lo, hi = np.percentile(arr, [1, 99])
            if hi <= lo:
                lo, hi = float(arr.min()), float(arr.max()) + 1e-6
            im = ax.imshow(arr, cmap=cmap, vmin=lo, vmax=hi, origin="upper")
        else:
            im = ax.imshow(arr, cmap=cmap, origin="upper")
        ax.set_title(ttl, fontsize=9)
        plt.colorbar(im, ax=ax, fraction=0.046, pad=0.04)

    ax_prof = axes[1, 2]
    for frac, lbl in [(0.25, "25%"), (0.5, "50%"), (0.75, "75%")]:
        r = min(h - 1, int(h * frac))
        ax_prof.plot(z_rowlin[r], label=f"row {r} ({lbl})", lw=1.0)
    ax_prof.set_title("Cross-Section Profiles (Flattened Z)", fontsize=9)
    ax_prof.set_xlabel("Pixel Y")
    ax_prof.set_ylabel("ΔZ (code)")
    ax_prof.legend(fontsize=8)
    ax_prof.grid(True, alpha=0.3)

    plt.tight_layout()
    fig.savefig(out_dir / "report.png")
    plt.close(fig)

    stats = {
        "x0": scan["x0"], "x1": scan["x1"], "nx": scan["nx"],
        "y0": scan["y0"], "y1": scan["y1"], "ny": scan["ny"],
        "samples": scan["samples"], "elapsed_s": scan["elapsed_s"],
        "z_min": float(z_mat.min()), "z_max": float(z_mat.max()),
        "z_mean": float(z_mat.mean()), "z_std": float(z_mat.std()),
        "z_plane_std": float(z_plane.std()), "z_rowlin_std": float(z_rowlin.std()),
        "i_min_na": float(i_mat.min()), "i_max_na": float(i_mat.max()),
        "i_med_na": float(np.median(i_mat)), "i_std_na": float(i_mat.std()),
        "adj_row_r": round(adj_row_r, 4),
    }
    (out_dir / "meta.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
    return stats


def save_repeat_comparison(out_path: Path, scan_a: dict, scan_b: dict, flip_y: bool = False, flip_x: bool = False) -> dict:
    za = row_linear_flatten(scan_a["z_mat"])
    zb = row_linear_flatten(scan_b["z_mat"])
    if flip_y:
        zb = zb[:, ::-1]
    if flip_x:
        zb = zb[::-1, :]
    zb_raw = scan_b["z_mat"]
    if flip_y:
        zb_raw = zb_raw[:, ::-1]
    if flip_x:
        zb_raw = zb_raw[::-1, :]
    r_raw = float(np.corrcoef(plane_level(scan_a["z_mat"]).ravel(), plane_level(zb_raw).ravel())[0, 1])
    r_flat = float(np.corrcoef(za.ravel(), zb.ravel())[0, 1]) if np.std(za) > 1e-9 and np.std(zb) > 1e-9 else 0.0

    fig, axes = plt.subplots(1, 3, figsize=(13, 4.2), dpi=130)
    fig.suptitle(f"Repeatability Check | r_plane={r_raw:+.3f}, r_flattened={r_flat:+.3f}", fontsize=11)
    lo, hi = np.percentile(np.concatenate([za.ravel(), zb.ravel()]), [2, 98])
    if hi <= lo:
        lo, hi = -1.0, 1.0
    axes[0].imshow(za, cmap="inferno", vmin=lo, vmax=hi)
    axes[0].set_title("Scan 1 (Forward)")
    axes[1].imshow(zb, cmap="inferno", vmin=lo, vmax=hi)
    axes[1].set_title("Scan 2 (Aligned)")
    diff = za - zb
    dmax = max(1.0, float(np.percentile(np.abs(diff), 98)))
    im = axes[2].imshow(diff, cmap="coolwarm", vmin=-dmax, vmax=dmax)
    axes[2].set_title("Difference (1 - 2)")
    plt.colorbar(im, ax=axes[2], fraction=0.046, pad=0.04)
    plt.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return {"r_plane": round(r_raw, 4), "r_flattened": round(r_flat, 4)}


def save_line_plot(out_path: Path, fwd: dict, rev: dict) -> dict:
    zf = fwd["z_mat"].ravel()
    zr = rev["z_mat"].ravel()[::-1]
    if_ = fwd["i_mat"].ravel()
    ir = rev["i_mat"].ravel()[::-1]
    zf_d = zf - np.polyval(np.polyfit(np.arange(len(zf)), zf, 1), np.arange(len(zf)))
    zr_d = zr - np.polyval(np.polyfit(np.arange(len(zr)), zr, 1), np.arange(len(zr)))
    r_raw = float(np.corrcoef(zf, zr)[0, 1]) if np.std(zf) > 1e-9 and np.std(zr) > 1e-9 else 0.0
    r_det = float(np.corrcoef(zf_d, zr_d)[0, 1]) if np.std(zf_d) > 1e-9 and np.std(zr_d) > 1e-9 else 0.0

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9, 6), dpi=130, sharex=True)
    fig.suptitle(f"1D Trace vs Retrace Verification | r_raw={r_raw:+.3f}, r_detrended={r_det:+.3f}")
    ax1.plot(zf, label="Forward Z", lw=1.4)
    ax1.plot(zr, label="Reverse Z (flipped)", lw=1.4, alpha=0.85)
    ax1.set_ylabel("Z (DAC code)")
    ax1.legend()
    ax1.grid(True, alpha=0.3)

    ax2.plot(if_, label="Forward I", lw=1.2)
    ax2.plot(ir, label="Reverse I (flipped)", lw=1.2, alpha=0.85)
    ax2.set_ylabel("Current (nA)")
    ax2.set_xlabel("Pixel index")
    ax2.legend()
    ax2.grid(True, alpha=0.3)
    plt.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return {"r_raw": round(r_raw, 4), "r_detrended": round(r_det, 4), "z_span": float(max(zf.max(), zr.max()) - min(zf.min(), zr.min()))}


def auto_detect_port() -> str:
    ports = [p.device for p in list_ports.comports() if (p.vid, p.pid) == (0x0483, 0x5740)]
    if len(ports) == 1:
        return ports[0]
    raise RuntimeError(f"Expected 1 STM32 CDC port, found: {ports}")


def run_full_pipeline(args: argparse.Namespace) -> None:
    run_dir = RUNS_DIR / datetime.now().strftime("run_%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    port = args.port or auto_detect_port()
    stm = StmSession(port)
    summary: dict = {"run_dir": str(run_dir), "args": vars(args), "stages": {}}

    try:
        pong = stm.open()
        summary["pong"] = dict(version=pong.version_text, uptime_ms=pong.uptime_ms)
        stm.set_stream(True, 79)

        # Stage 1: Pre-flight baseline
        stm.log("=== STAGE 1: PRE-FLIGHT & BASELINE ===")
        tlm = stm.collect_telemetry(1.5)
        pre = stm.summarize_samples(tlm)
        summary["stages"]["preflight"] = pre
        stm.log(f"Pre-flight: {json.dumps(pre, ensure_ascii=False)}")

        if pre.get("state") == 7 or not pre.get("all_valid"):
            stm.log("Controller in FAULT or invalid ADC -> running ADC self-test...")
            rep = stm.self_test_adc()
            if not rep.passed:
                raise RuntimeError(f"ADC self-test FAILED: {rep}")

        # Configure safe Z range & protection flags
        flags = int(CtrlFlag.BASELINE_CHECK | CtrlFlag.POLARITY_CHECK)
        stm.set_ctrl_cfg(args.z_pol, args.z_min, args.z_max, flags)
        stm.set_bias_mv(args.bias_mv)

        # Safely retract Z first, then pre-position X/Y at scan start corner (x0, y0)
        # so SCAN_POSITION slews 0 codes when starting the 2D scan!
        half = args.span // 2
        x0, x1 = args.cx - half, args.cx + half
        if args.y_down:
            y0, y1 = args.cy + half, args.cy - half
        else:
            y0, y1 = args.cy - half, args.cy + half
        safe_z = args.z_min if args.z_pol > 0 else args.z_max
        stm.set_dac(DacChannel.Z, safe_z)
        time.sleep(0.05)
        stm.set_dac(DacChannel.X, x0)
        stm.set_dac(DacChannel.Y, y0)
        time.sleep(0.15)
        base_tlm = stm.collect_telemetry(1.5)
        base_stats = stm.summarize_samples(base_tlm)
        summary["stages"]["retracted_baseline"] = base_stats
        stm.log(f"Retracted baseline @ Z={safe_z}, X={x0}, Y={y0}: I_med={base_stats['i_flt_med_na']:+.4f} nA, "
                f"I_raw_std={base_stats['i_raw_std_na']:.4f} nA, 50Hz={base_stats['amp50_raw_na']:.4f} nA")

        if abs(base_stats["i_flt_med_na"]) > 0.35:
            raise RuntimeError(f"Retracted baseline too high ({base_stats['i_flt_med_na']:+.3f} nA)! Possible short or contact even at Z={safe_z}. Stopping.")

        if args.mode == "status":
            return

        # Optional direct gentle Z-lock attempt before moving motor
        kp, ki, kd = args.kp, args.ki, args.kd
        steps_done = 0
        locked = False
        approach_rounds = []

        if args.try_z_first:
            stm.log("=== STAGE 2a: DIRECT GENTLE Z-CODE LOCK (NO MOTOR MOVE) ===")
            if stm.gentle_z_lock(args.setpoint_na, args.limit_pa, kp, ki, kd):
                locked = True
                approach_rounds.append({"mode": "gentle_z_first", "status": "locked", "z": stm.last_tlm.dac[2] if stm.last_tlm else 0})

        # Stage 2: Adaptive Coarse-to-Fine Auto-Approach
        if not locked:
            stm.log("=== STAGE 2: ADAPTIVE COARSE-TO-FINE AUTO-APPROACH ===")
        fine_mode = not args.adaptive
        quiet_rounds = 0
        # Adaptive schedule: (batch, round_steps)
        schedule = [(10, 40), (25, 100), (50, 200), (100, 400)]

        while not locked and steps_done < args.max_steps:
            if fine_mode:
                cur_batch = args.batch
                cur_chunk = min(args.round_steps, args.max_steps - steps_done)
                cur_sp = args.setpoint_na
            else:
                idx = min(len(schedule) - 1, quiet_rounds)
                cur_batch, want_chunk = schedule[idx]
                cur_chunk = min(want_chunk, args.max_steps - steps_done)
                # Use a low onset threshold (0.35 nA) during coarse stepping so we stop immediately on 0.x nA!
                cur_sp = min(args.setpoint_na, args.coarse_sp_na)

            stm.log(
                f"--- Approach round ({'FINE' if fine_mode else 'COARSE'}): "
                f"batch={cur_batch}, chunk={cur_chunk}, sp={cur_sp:.2f} nA, total_done={steps_done}/{args.max_steps} ---"
            )
            res = stm.run_approach_batch(
                setpoint_na=cur_sp,
                limit_pa=args.limit_pa,
                kp=kp, ki=ki, kd=kd,
                direction=args.direction,
                batch_steps=cur_batch,
                max_steps=cur_chunk,
                hold_ms=args.hold_ms,
                timeout_s=max(90.0, (cur_chunk / max(1, cur_batch)) * 2.8 + cur_chunk * 0.05 + 45.0),
            )
            approach_rounds.append({"fine_mode": fine_mode, "batch": cur_batch, "sp": cur_sp, **res})
            steps_done += res.get("done_steps", 0) if res["status"] != "idle" else cur_chunk

            if res["status"] == "locked":
                if cur_sp < args.setpoint_na - 0.05:
                    stm.log(f"Coarse lock at {cur_sp:.2f} nA -> transitioning PID setpoint to {args.setpoint_na:.2f} nA")
                    stm.set_pid(False)
                    stm.set_pid(True, kp, ki, kd, args.setpoint_na, args.limit_pa)
                    time.sleep(0.5)
                locked = True
                break

            if res["status"] == "idle":
                if (res.get("max_abs_i", 0.0) >= 0.35 or res.get("z_sweep_hits", 0) >= 3) and not fine_mode:
                    stm.log(f"Detected Z-sweep current hint (zmax|I|={res['max_abs_i']:.3f} nA, hits={res.get('z_sweep_hits', 0)}) -> switching to FINE Z-code mode (batch=1)!")
                    fine_mode = True
                elif not fine_mode:
                    quiet_rounds += 1
                stm.log(f"Round complete (no lock yet), total steps = {steps_done}/{args.max_steps}")
                continue

            # Handle current-onset or transient ADC aborts during approach:
            # 3=ADC无效(transient), 5=超过保护电流, 7=确认反号, 8=进给前电流偏高, 10=基线偏高, 12=回缩连续达标
            reason_id = res.get("reason_id", 0)
            if reason_id == 3:
                stm.log("Transient ADC invalid frame during approach -> running ADC self-test and retrying...")
                rep = stm.self_test_adc()
                if not rep.passed:
                    raise RuntimeError(f"ADC self-test failed: {rep}")
                stm.set_dac(DacChannel.Z, safe_z)
                time.sleep(0.2)
                continue
            elif reason_id in (5, 7, 8, 10, 12):
                stm.log(f"Current detected during approach (reason={reason_id}: {res.get('reason')})! "
                        f"Clearing fault, retracting Z -> {safe_z}...")
                rep = stm.self_test_adc()
                if not rep.passed:
                    raise RuntimeError(f"ADC self-test failed during recovery: {rep}")
                stm.set_dac(DacChannel.Z, safe_z)
                time.sleep(0.15)
                # Check if retracted current is elevated; if so, back off motor gently
                backoff_total = 0
                step_back = max(2, min(15, cur_batch // 2 if not fine_mode else 2))
                for _ in range(30):
                    st = stm.summarize_samples(stm.collect_telemetry(0.25))
                    stm.log(f"  [Backoff] Z={safe_z} mot={st['stepper_pos']} I_med={st['i_flt_med_na']:+.4f} nA raw_max={st['i_raw_max_na']:+.3f}")
                    if abs(st["i_flt_med_na"]) < 0.10 and max(abs(st["i_raw_max_na"]), abs(st["i_raw_min_na"])) < 0.45:
                        break
                    stm.motor_move_wait(-args.direction * step_back, delay_us=3000)
                    backoff_total += step_back
                    time.sleep(0.15)
                if backoff_total > 0 and not fine_mode:
                    extra = min(10, max(2, cur_batch // 4))
                    stm.motor_move_wait(-args.direction * extra, delay_us=3000)
                    backoff_total += extra
                    time.sleep(0.15)
                stm.log(f"Recovery complete (backoff=-{backoff_total} steps). Trying gentle Z-code lock first...")
                if stm.gentle_z_lock(args.setpoint_na, args.limit_pa, kp, ki, kd):
                    locked = True
                    break
                stm.log("Gentle Z lock did not find tunneling yet -> continuing in FINE Z-approach (batch=1)!")
                fine_mode = True
                continue
            else:
                raise RuntimeError(f"Approach stopped abnormally: {res}")

        summary["stages"]["approach"] = {"locked": locked, "total_steps": steps_done, "rounds": approach_rounds}
        if not locked:
            stm.log(f"Did not reach tunneling within {args.max_steps} motor steps. Stopping safely.")
            return

        # Stage 3: Piezo Creep Settle (resilient — re-locks cleanly if a transient occurs during initial settle)
        stm.log(f"=== STAGE 3: PIEZO CREEP SETTLE ({args.settle_s:.0f}s) & PID AUTO-TUNING ===")
        if args.settle_s > 0:
            t_settle_end = time.monotonic() + args.settle_s
            while time.monotonic() < t_settle_end:
                chunk_s = stm.collect_telemetry(min(2.0, max(0.2, t_settle_end - time.monotonic())))
                st = stm.summarize_samples(chunk_s)
                stm.log(f"  [Settle] state={st.get('state_name')} Z={st.get('z_mean',0):.0f}±{st.get('z_std',0):.1f} "
                        f"I_med={st.get('i_flt_med_na',0):+.4f} nA (std={st.get('i_flt_std_na',0):.4f})")
                if st.get("state") != 4:
                    stm.log("Transient during settle -> clearing fault & re-locking cleanly...")
                    if st.get("state") == 7:
                        stm.self_test_adc()
                    if not stm.gentle_z_lock(args.setpoint_na, args.limit_pa, kp, ki, kd):
                        raise RuntimeError(f"Lost PID lock during creep settle: state={st.get('state_name')}")
                    t_settle_end = time.monotonic() + min(2.0, args.settle_s)

        lock_samples = stm.collect_telemetry(2.0)
        lock_stats = stm.summarize_samples(lock_samples)
        stm.log(f"Post-settle lock (Kp={kp}, Ki={ki}): I_med={lock_stats['i_flt_med_na']:+.4f} nA "
                f"(std={lock_stats['i_flt_std_na']:.4f}), Z={lock_stats['z_mean']:.0f}±{lock_stats['z_std']:.1f} "
                f"[{lock_stats['z_min']}..{lock_stats['z_max']}]")

        # Try PID tuning candidates if requested
        best_pid = (kp, ki, kd)
        best_stats = lock_stats
        tune_log = [{"kp": kp, "ki": ki, "kd": kd, "stats": lock_stats}]

        if args.auto_tune and stm.last_tlm and stm.last_tlm.state == 4:
            # Evaluate score: prefer small tracking error and low current/Z noise
            def score(st: dict) -> float:
                err = abs(st["i_flt_med_na"] - args.setpoint_na)
                return err * 2.5 + st["i_flt_std_na"] * 1.8 + st["z_std"] / 2500.0

            candidates = [(0.008, 0.010, 0.0), (0.015, 0.020, 0.0), (0.030, 0.020, 0.001), (0.050, 0.020, 0.001)]
            best_sc = score(lock_stats)
            last_tried = (kp, ki, kd)
            for ckp, cki, ckd in candidates:
                if (ckp, cki, ckd) == (kp, ki, kd):
                    continue
                if stm.last_tlm is None or stm.last_tlm.state != 4:
                    break
                stm.set_pid(False)
                stm.set_pid(True, ckp, cki, ckd, args.setpoint_na, args.limit_pa)
                last_tried = (ckp, cki, ckd)
                st = stm.summarize_samples(stm.collect_telemetry(2.0))
                sc = score(st)
                tune_log.append({"kp": ckp, "ki": cki, "kd": ckd, "stats": st, "score": round(sc, 4)})
                stm.log(f"  PID trial ({ckp}, {cki}): I_med={st['i_flt_med_na']:+.4f} std={st['i_flt_std_na']:.4f} "
                        f"Z={st['z_mean']:.0f}±{st['z_std']:.1f} state={st['state_name']} score={sc:.4f}")
                if st["state"] == 4 and sc < best_sc:
                    best_sc = sc
                    best_pid = (ckp, cki, ckd)
                    best_stats = st
            if best_pid != last_tried and stm.last_tlm and stm.last_tlm.state == 4:
                stm.set_pid(False)
                stm.set_pid(True, *best_pid, args.setpoint_na, args.limit_pa)
                stm.collect_telemetry(0.5)
            stm.log(f"Selected PID: Kp={best_pid[0]}, Ki={best_pid[1]}, Kd={best_pid[2]}")

        summary["stages"]["pid_tune"] = {"selected": best_pid, "trials": tune_log}

        if stm.last_tlm is None or stm.last_tlm.state != 4:
            raise RuntimeError("Lost PID lock during tuning!")

        # Optional I-V verification (low bias range so current stays well below limit)
        if not args.skip_iv:
            stm.log("=== STAGE 3b: I-V JUNCTION CHECK ===")
            iv_res = stm.run_iv(20.0, min(140.0, args.bias_mv * 1.4), step_codes=32, samples=4)
            summary["stages"]["iv_check"] = {k: v for k, v in iv_res.items() if k in ("slope_na_per_mv", "r")}
            with (run_dir / "iv_check.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["bias_code", "adc_code", "bias_mv", "current_na"])
                for row in zip(iv_res["bias_codes"], iv_res["adc_codes"], iv_res["bias_mv"], iv_res["current_na"]):
                    w.writerow(row)
            time.sleep(0.5)

        if args.mode == "approach":
            return

        # Stage 4: 1D Forward & Reverse Line Verification (starts right at current x0, y0 -> zero jump!)
        if not args.skip_line:
            stm.log("=== STAGE 4: 1D TRACE / RETRACE VERIFICATION ===")
            line_fwd = stm.run_scan(x0, x0, 1, y0, y1, 64, args.samples)
            line_rev = stm.run_scan(x0, x0, 1, y1, y0, 64, args.samples)
            line_stats = save_line_plot(run_dir / "line_verify.png", line_fwd, line_rev)
            summary["stages"]["line_verify"] = line_stats
            stm.log(f"1D Trace/Retrace: {line_stats}")

        if args.mode == "line":
            return

        # Stage 5: 2D Constant-Current STM Imaging (Forward + Same-Dir Repeat + Optional Zoom/High-Res)
        stm.log("=== STAGE 5: 2D CONSTANT-CURRENT STM IMAGING ===")

        def ensure_locked(target_x: int, target_y: int) -> bool:
            # Refresh telemetry first so post-scan STATE_SCAN (5) updates to STATE_CC (4)!
            stm.collect_telemetry(0.15)
            if stm.last_tlm and stm.last_tlm.state == 4:
                return True
            for retry in range(2):
                stm.log(f"Re-locking PID before next scan (retry {retry+1}/2, cur state={stm.last_tlm.state_name if stm.last_tlm else 'none'})...")
                if stm.last_tlm and stm.last_tlm.state == 7:
                    stm.self_test_adc()
                elif stm.last_tlm and stm.last_tlm.state != 0:
                    stm.send_cmd(Cmd.STOP)
                    stm.collect_telemetry(0.1)
                stm.set_dac(DacChannel.Z, safe_z)
                time.sleep(0.05)
                stm.set_dac(DacChannel.X, target_x)
                stm.set_dac(DacChannel.Y, target_y)
                time.sleep(0.1)
                ok = stm.gentle_z_lock(args.setpoint_na, args.limit_pa, *best_pid)
                if ok:
                    stm.collect_telemetry(1.5)
                    if stm.last_tlm and stm.last_tlm.state == 4:
                        return True
                    stm.log(f"  Post-lock settle lost lock (state={stm.last_tlm.state_name if stm.last_tlm else 'none'}), retrying...")
            return False

        def safe_run_scan(tag: str, sx0: int, sx1: int, snx: int, sy0: int, sy1: int, sny: int, ssamp: int, title: str):
            for attempt in range(1, 3):
                if not ensure_locked(sx0, sy0):
                    stm.log(f"{tag}: failed to lock PID")
                    return None
                try:
                    sc = stm.run_scan(sx0, sx1, snx, sy0, sy1, sny, ssamp)
                    st = save_scan_artifacts(run_dir / tag, sc, title)
                    summary["stages"][tag] = st
                    return sc
                except Exception as e:
                    stm.log(f"{tag} attempt {attempt} interrupted: {e}")
                    partial = getattr(e, "partial_scan", None)
                    if partial is not None:
                        pst = save_scan_artifacts(run_dir / f"{tag}_partial_{attempt}", partial, f"{title} (partial)")
                        summary["stages"][f"{tag}_partial_{attempt}"] = pst
                        stm.log(f"  Saved partial scan ({partial['nx']}x{partial['ny']})!")
                    summary["stages"][f"{tag}_err_{attempt}"] = repr(e)
            return None

        scan1 = safe_run_scan("scan1_fwd", x0, x1, args.nx, y0, y1, args.ny, args.samples, f"Scan1 Fwd (span={args.span})")

        if not args.single_scan and scan1 is not None:
            scan2 = safe_run_scan("scan2_repeat", x1, x0, args.nx, y0, y1, args.ny, args.samples, f"Scan2 Down (span={args.span})")
            if scan2 is not None:
                rep_stats = save_repeat_comparison(run_dir / "repeatability.png", scan1, scan2, flip_x=True)
                summary["stages"]["repeatability"] = rep_stats
                stm.log(f"2D Repeatability (Up vs Down): {rep_stats}")

        if args.zoom_span > 0:
            zx0, zx1 = args.cx - args.zoom_span // 2, args.cx + args.zoom_span // 2
            if args.y_down:
                zy0, zy1 = args.cy + args.zoom_span // 2, args.cy - args.zoom_span // 2
            else:
                zy0, zy1 = args.cy - args.zoom_span // 2, args.cy + args.zoom_span // 2
            # If starting at different corner, cleanly retract & re-position to avoid high-speed SCAN_POSITION slew!
            stm.collect_telemetry(0.12)
            if stm.last_tlm and (abs(stm.last_tlm.dac[0] - zx0) > 256 or abs(stm.last_tlm.dac[1] - zy0) > 256):
                if stm.last_tlm.state == 4:
                    stm.set_pid(False)
                stm.set_dac(DacChannel.Z, safe_z)
                stm.collect_telemetry(0.1)
            scan3 = safe_run_scan("scan3_wide", zx0, zx1, args.zoom_n, zy0, zy1, args.zoom_n, args.samples, f"Scan3 Fwd (span={args.zoom_span})")
            if not args.single_scan and scan3 is not None:
                scan4 = safe_run_scan("scan4_wide_repeat", zx1, zx0, args.zoom_n, zy0, zy1, args.zoom_n, args.samples, f"Scan4 Down (span={args.zoom_span})")
                if scan4 is not None:
                    rep2 = save_repeat_comparison(run_dir / "repeatability_wide.png", scan3, scan4, flip_x=True)
                    summary["stages"]["repeatability_wide"] = rep2
                    stm.log(f"Wide 2D Repeatability (Up vs Down): {rep2}")

    except Exception as exc:
        stm.log(f"ERROR: {exc!r}")
        summary["error"] = repr(exc)
        raise
    finally:
        stm.close(retract=not args.no_retract)
        (run_dir / "log.txt").write_text("\n".join(stm.log_lines) + "\n", encoding="utf-8")
        (run_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nArtifacts saved to: {run_dir}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Automated STM debugging & 2D CC imaging script")
    ap.add_argument("--port", default="", help="Serial port (auto-detect STM32 CDC if empty)")
    ap.add_argument("--mode", choices=["status", "approach", "line", "full"], default="full")
    ap.add_argument("--bias-mv", type=float, default=100.0)
    ap.add_argument("--setpoint-na", type=float, default=0.8)
    ap.add_argument("--limit-pa", type=int, default=4000)
    ap.add_argument("--kp", type=float, default=0.003)
    ap.add_argument("--ki", type=float, default=0.003)
    ap.add_argument("--kd", type=float, default=0.0)
    ap.add_argument("--z-pol", type=int, choices=[-1, 1], default=1)
    ap.add_argument("--z-min", type=int, default=10000)
    ap.add_argument("--z-max", type=int, default=55000)
    ap.add_argument("--direction", type=int, choices=[-1, 1], default=1)
    ap.add_argument("--batch", type=int, default=1)
    ap.add_argument("--round-steps", type=int, default=20)
    ap.add_argument("--max-steps", type=int, default=4000)
    ap.add_argument("--adaptive", action="store_true", help="Adaptive coarse-to-fine batch 10->25->50->100 then fine batch=1 + Z")
    ap.add_argument("--try-z-first", action="store_true", help="Try gentle Z-code lock at current motor pos before stepping")
    ap.add_argument("--coarse-sp-na", type=float, default=0.35, help="Current threshold (nA) during coarse stepping to trigger fine Z handover")
    ap.add_argument("--hold-ms", type=int, default=15)
    ap.add_argument("--cx", type=int, default=32768)
    ap.add_argument("--cy", type=int, default=32768)
    ap.add_argument("--span", type=int, default=2048)
    ap.add_argument("--nx", type=int, default=64)
    ap.add_argument("--ny", type=int, default=64)
    ap.add_argument("--samples", type=int, default=4)
    ap.add_argument("--zoom-span", type=int, default=0)
    ap.add_argument("--zoom-n", type=int, default=64)
    ap.add_argument("--y-down", action="store_true", help="Scan Y from high to low (downhill along -Y) so pixel jumps move away from tilted surface")
    ap.add_argument("--settle-s", type=float, default=10.0, help="Seconds to wait after PID lock for piezo creep to settle")
    ap.add_argument("--auto-tune", action="store_true")
    ap.add_argument("--skip-iv", action="store_true")
    ap.add_argument("--skip-line", action="store_true")
    ap.add_argument("--single-scan", action="store_true")
    ap.add_argument("--no-retract", action="store_true")
    args = ap.parse_args()
    run_full_pipeline(args)


if __name__ == "__main__":
    main()
