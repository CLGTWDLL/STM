"""Full CCC / IEEE Experimental Campaign + Unlimited-Step New-Tip HOPG Imaging Suite.

Preserves all existing scripts (auto_stm.py, atomic_search.py, newtip_atomic.py)
and saves all new outputs into runs/ccc_YYYYMMDD_HHMMSS/.

Experiments executed in one continuous serial session (never dropping PID):
  1. Pre-flight + 5 s retracted baseline noise & PSD characterization
  2. Tip-safe unlimited-step adaptive coarse-to-fine approach (mid-air EMI immune)
  3. 15 s piezo creep pre-soak recording Z(t) and I(t)
  4. Unipolar (+15..+150 mV) + Bipolar (-120..+120 mV) Quantum Tunneling I-V
  5. 4-level Log-PID parameter comparison benchmark (slow / moderate / optimal / aggressive)
  6. Multi-step Setpoint Step-Response benchmark (0.5 -> 1.0 -> 0.5 -> 1.2 -> 0.7 nA)
  7. Zero-span temporal control (span = 0)
  8. Multi-scale Quasi-Constant-Height atomic sweep (span = 32, 64, 128, 256, 512, Fwd+Rev)
  9. Multi-scale Constant-Current HOPG step-terrace sweep (span = 1024, 2048, 4096, Fwd+Rev)
 10. Automatic 96x96 high-resolution confirmation + 2x scale check on the best feature
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

THIS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(THIS_DIR))
from auto_stm import (
    StmSession,
    DacChannel,
    Cmd,
    CtrlFlag,
    auto_detect_port,
)
from newtip_atomic import (
    fft2_power,
    save_newtip_pair,
)


def flush_state(run_dir: Path, stm: StmSession, summary: dict) -> None:
    try:
        (run_dir / "log.txt").write_text("\n".join(stm.log_lines) + "\n", encoding="utf-8")
        (run_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def record_timeseries(stm: StmSession, duration_s: float) -> list[dict]:
    samples = stm.collect_telemetry(duration_s)
    if not samples:
        return []
    t0_ms = samples[0].ms
    rows = []
    for s in samples:
        i_raw = stm.cv.adc_code_to_current_na(s.raw, s.range_idx)
        i_flt = stm.cv.adc_code_to_current_na(s.measured_code, s.range_idx)
        rows.append({
            "t_s": round((s.ms - t0_ms) / 1000.0, 5),
            "state": s.state,
            "x": s.dac[0],
            "y": s.dac[1],
            "z": s.dac[2],
            "bias_code": s.dac[3],
            "mot": s.stepper_pos,
            "i_raw_na": round(i_raw, 6),
            "i_flt_na": round(i_flt, 6),
            "valid": int(s.valid),
        })
    return rows


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def save_baseline_psd(run_dir: Path, rows: list[dict], base_summary: dict) -> dict:
    write_csv(run_dir / "baseline_psd.csv", rows)
    t = np.array([r["t_s"] for r in rows], dtype=np.float64)
    i_raw = np.array([r["i_raw_na"] for r in rows], dtype=np.float64)
    i_flt = np.array([r["i_flt_na"] for r in rows], dtype=np.float64)
    dt = float(np.median(np.diff(t))) if len(t) > 2 else 1.0 / 79.0
    fs = 1.0 / max(dt, 1e-4)
    y = i_raw - np.mean(i_raw)
    win = np.hanning(len(y))
    spec = np.fft.rfft(y * win)
    freqs = np.fft.rfftfreq(len(y), d=1.0 / fs)
    psd_pa_sqrthz = np.abs(spec) * 1000.0 / np.sqrt(fs * np.sum(win ** 2) / 2.0)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.0), dpi=160)
    ax1.plot(t, i_raw * 1000.0, lw=0.7, alpha=0.6, label=f"Raw (std={np.std(i_raw)*1000:.1f} pA)")
    ax1.plot(t, i_flt * 1000.0, lw=1.2, label=f"Filtered (std={np.std(i_flt)*1000:.1f} pA)")
    ax1.set_xlabel("Time (s)")
    ax1.set_ylabel("Current (pA)")
    ax1.set_title(f"Retracted Baseline @ Z=8000 (50Hz={base_summary['amp50_raw_na']*1000:.1f} pA)")
    ax1.grid(True, alpha=0.3)
    ax1.legend(fontsize=8)

    ax2.semilogy(freqs[1:], np.maximum(psd_pa_sqrthz[1:], 1e-3), lw=1.0)
    ax2.set_xlabel("Frequency (Hz)")
    ax2.set_ylabel("Noise ASD (pA / sqrt(Hz))")
    ax2.set_title(f"Current Noise Spectrum (fs={fs:.1f} Hz)")
    ax2.grid(True, which="both", alpha=0.3)

    fig.tight_layout()
    fig.savefig(run_dir / "baseline_psd.png", bbox_inches="tight")
    plt.close(fig)
    return {
        "fs_hz": round(fs, 2),
        "n_samples": len(rows),
        "raw_std_pa": round(float(np.std(i_raw) * 1000.0), 2),
        "flt_std_pa": round(float(np.std(i_flt) * 1000.0), 2),
        "amp50_pa": round(float(base_summary["amp50_raw_na"] * 1000.0), 2),
        "median_asd_pa_sqrthz": round(float(np.median(psd_pa_sqrthz[1:])), 2) if len(psd_pa_sqrthz) > 1 else 0.0,
    }


def save_creep_plot(run_dir: Path, rows: list[dict]) -> dict:
    write_csv(run_dir / "creep_settle.csv", rows)
    if len(rows) < 5:
        return {}
    t = np.array([r["t_s"] for r in rows], dtype=np.float64)
    z = np.array([r["z"] for r in rows], dtype=np.float64)
    i_flt = np.array([r["i_flt_na"] for r in rows], dtype=np.float64)
    z_slope = float(np.polyfit(t, z, 1)[0]) if t[-1] > t[0] else 0.0

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8.5, 5.2), dpi=160, sharex=True)
    ax1.plot(t, z, lw=1.1, color="#1f77b4")
    ax1.set_ylabel("Z DAC Code")
    ax1.set_title(f"Piezo Creep Pre-Soak (dZ/dt={z_slope:+.1f} codes/s, Z_range={z.max()-z.min():.0f})")
    ax1.grid(True, alpha=0.3)

    ax2.plot(t, i_flt, lw=1.0, color="#d62728")
    ax2.set_xlabel("Time (s)")
    ax2.set_ylabel("Filtered Current (nA)")
    ax2.set_title(f"Tunneling Current Hold (med={np.median(i_flt):+.3f} nA, std={np.std(i_flt):.3f} nA)")
    ax2.grid(True, alpha=0.3)

    fig.tight_layout()
    fig.savefig(run_dir / "creep_settle.png", bbox_inches="tight")
    plt.close(fig)
    return {
        "duration_s": round(float(t[-1] - t[0]), 2),
        "z_start": float(z[0]),
        "z_end": float(z[-1]),
        "z_drift_codes_per_s": round(z_slope, 2),
        "i_med_na": round(float(np.median(i_flt)), 4),
        "i_std_na": round(float(np.std(i_flt)), 4),
    }


def save_iv_plot(run_dir: Path, iv_uni: dict | None, iv_bi: dict | None) -> None:
    ncols = (1 if iv_uni else 0) + (1 if iv_bi else 0)
    if ncols == 0:
        return
    fig, axes = plt.subplots(1, ncols, figsize=(5.5 * ncols, 4.2), dpi=160)
    if ncols == 1:
        axes = [axes]
    idx = 0
    for name, iv in (("Unipolar I-V (+15..+150 mV)", iv_uni), ("Bipolar I-V (-120..+120 mV)", iv_bi)):
        if not iv:
            continue
        ax = axes[idx]
        idx += 1
        v = np.array(iv["bias_mv"], dtype=np.float64)
        cur = np.array(iv["current_na"], dtype=np.float64)
        slope = iv["slope_na_per_mv"]
        r = iv["r"]
        r_mohm = (1000.0 / abs(slope * 1000.0)) if abs(slope) > 1e-6 else float("inf")
        ax.plot(v, cur, "o-", ms=3.5, lw=1.2, label="Measured")
        p = np.polyfit(v, cur, 1)
        ax.plot(v, np.polyval(p, v), "--", lw=1.1, label=f"Fit: {slope*1000:.2f} pA/mV (R≈{r_mohm:.0f} MΩ, r={r:.4f})")
        ax.axhline(0, color="k", lw=0.6, alpha=0.4)
        ax.axvline(0, color="k", lw=0.6, alpha=0.4)
        ax.set_xlabel("Sample Bias (mV)")
        ax.set_ylabel("Tunneling Current (nA)")
        ax.set_title(name)
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(run_dir / "iv_spectroscopy.png", bbox_inches="tight")
    plt.close(fig)


def save_pid_comparison(run_dir: Path, pid_records: list[dict]) -> None:
    if not pid_records:
        return
    fig, axes = plt.subplots(2, 2, figsize=(11, 7.2), dpi=160)
    axes_flat = axes.ravel()
    for ax, rec in zip(axes_flat, pid_records):
        rows = rec["rows"]
        if not rows:
            ax.set_visible(False)
            continue
        t = np.array([r["t_s"] for r in rows], dtype=np.float64)
        i_flt = np.array([r["i_flt_na"] for r in rows], dtype=np.float64)
        z = np.array([r["z"] for r in rows], dtype=np.float64)
        ax2 = ax.twinx()
        l1 = ax.plot(t, i_flt, color="#d62728", lw=1.0, label="I_flt (nA)")
        ax.axhline(rec["setpoint_na"], color="#d62728", ls="--", lw=0.8, alpha=0.6)
        l2 = ax2.plot(t, z - np.mean(z), color="#1f77b4", lw=0.9, alpha=0.85, label="ΔZ (codes)")
        ax.set_xlabel("Time (s)")
        ax.set_ylabel("Current (nA)", color="#d62728")
        ax2.set_ylabel("ΔZ (codes)", color="#1f77b4")
        ax.set_title(
            f"{rec['label']} (Kp={rec['kp']}, Ki={rec['ki']})\n"
            f"I_err_rms={rec['i_err_rms_pa']:.1f} pA | Z_std={rec['z_std']:.1f} | locked={rec['locked_pct']:.0f}%"
        )
        ax.grid(True, alpha=0.3)
        lns = l1 + l2
        ax.legend(lns, [l.get_label() for l in lns], loc="upper right", fontsize=7)
    for k in range(len(pid_records), 4):
        axes_flat[k].set_visible(False)
    fig.tight_layout()
    fig.savefig(run_dir / "pid_comparison.png", bbox_inches="tight")
    plt.close(fig)


def save_step_response_plot(run_dir: Path, rows: list[dict], segments: list[dict]) -> None:
    if not rows:
        return
    write_csv(run_dir / "step_response.csv", rows)
    t = np.array([r["t_s"] for r in rows], dtype=np.float64)
    sp = np.array([r["sp_na"] for r in rows], dtype=np.float64)
    i_flt = np.array([r["i_flt_na"] for r in rows], dtype=np.float64)
    z = np.array([r["z"] for r in rows], dtype=np.float64)

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9.5, 5.6), dpi=160, sharex=True)
    ax1.plot(t, sp, "--", color="k", lw=1.2, label="Setpoint (nA)")
    ax1.plot(t, i_flt, color="#d62728", lw=1.0, label="Measured I_flt (nA)")
    ax1.set_ylabel("Tunneling Current (nA)")
    ax1.set_title("Closed-Loop Log-PID Setpoint Step Response")
    ax1.grid(True, alpha=0.3)
    ax1.legend(fontsize=8)

    ax2.plot(t, z, color="#1f77b4", lw=1.1, label="Z DAC Code")
    ax2.set_xlabel("Time (s)")
    ax2.set_ylabel("Z DAC Code")
    ax2.set_title("Piezo Z Trajectory During Current Steps")
    ax2.grid(True, alpha=0.3)
    ax2.legend(fontsize=8)

    fig.tight_layout()
    fig.savefig(run_dir / "step_response.png", bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description="Unlimited-step new-tip approach + CCC/IEEE control benchmarks + HOPG multi-scale imaging")
    ap.add_argument("--port", default="")
    ap.add_argument("--bias-mv", type=float, default=120.0)
    ap.add_argument("--setpoint-na", type=float, default=0.75)
    ap.add_argument("--limit-pa", type=int, default=4000)
    ap.add_argument("--coarse-sp-na", type=float, default=0.35)
    ap.add_argument("--lock-kp", type=float, default=0.0045)
    ap.add_argument("--lock-ki", type=float, default=0.0038)
    ap.add_argument("--slow-kp", type=float, default=0.0012)
    ap.add_argument("--slow-ki", type=float, default=0.0010)
    ap.add_argument("--settle-s", type=float, default=15.0)
    ap.add_argument("--z-min", type=int, default=8000)
    ap.add_argument("--z-max", type=int, default=60000)
    ap.add_argument("--cx", type=int, default=32768)
    ap.add_argument("--cy", type=int, default=32768)
    ap.add_argument("--hold-ms", type=int, default=6)
    ap.add_argument("--coarse-start-batch", type=int, default=10)
    ap.add_argument("--turbo-batch", type=int, default=0, help="Fast-safe turbo hop size (e.g. 150 steps @ 2ms/step + fast Z-stroke check; 0=disabled)")
    ap.add_argument("--max-steps", type=int, default=80000, help="High safety cap for unlimited approach")
    ap.add_argument("--qch-spans", default="16,32,64,128,256,512")
    ap.add_argument("--cc-spans", default="512,1024")
    ap.add_argument("--qch-samples", type=int, default=1)
    ap.add_argument("--cc-samples", type=int, default=2)
    ap.add_argument("--xy-range", type=int, default=10, choices=[10, 5, 3], help="AD5761R X/Y DAC bipolar range in V (10=±10V, 5=±5V 2x finer, 3=±3V 3.33x finer)")
    ap.add_argument("--skip-benchmarks", action="store_true")
    args = ap.parse_args()
    args.hold_ms = max(5, min(50, args.hold_ms))

    qch_spans = [int(s.strip()) for s in args.qch_spans.split(",") if s.strip() and s.strip().lower() != "none"]
    cc_spans = [int(s.strip()) for s in args.cc_spans.split(",") if s.strip() and s.strip().lower() != "none"]

    run_dir = THIS_DIR / "runs" / datetime.now().strftime("ccc_%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    port = args.port or auto_detect_port()
    stm = StmSession(port)
    summary: dict = {"run_dir": str(run_dir), "args": vars(args), "results": {}}

    try:
        pong = stm.open()
        summary["pong"] = dict(version=pong.version_text, uptime_ms=pong.uptime_ms)
        stm.set_stream(True, 79)

        # ── STAGE 1: PRE-FLIGHT, RANGE-3 & 5s BASELINE PSD ─────────────────────
        stm.log("=== STAGE 1: PRE-FLIGHT & 5s BASELINE PSD ===")
        tlm = stm.collect_telemetry(1.2)
        pre = stm.summarize_samples(tlm)
        summary["preflight"] = pre
        stm.log(
            f"Pre-flight: state={pre['state_name']} dac={pre['dac']} mot={pre['stepper_pos']} "
            f"range={pre['range_idx']} I_med={pre['i_flt_med_na']:+.4f} nA 50Hz={pre['amp50_raw_na']*1000:.1f} pA"
        )

        stm.set_ctrl_cfg(1, args.z_min, args.z_max, int(CtrlFlag.BASELINE_CHECK | CtrlFlag.POLARITY_CHECK))
        if args.xy_range != 10:
            ra_map = {10: 0, 5: 2, 3: 5}
            stm.send_cmd(Cmd.SET_XY_RANGE, bytes([ra_map[args.xy_range]]))
            stm.log(f"AD5761R X/Y DAC range switched to ±{args.xy_range} V ({args.xy_range*2e6/65536:.1f} µV/LSB, {10.0/args.xy_range:.2f}x finer X/Y!)")
        stm.set_bias_mv(args.bias_mv)
        stm.set_dac(DacChannel.Z, args.z_min)
        time.sleep(0.05)
        stm.set_dac(DacChannel.X, args.cx)
        stm.set_dac(DacChannel.Y, args.cy)
        time.sleep(0.50)  # allow capacitive transient from Z retract to settle

        # Safety backoff ONLY if current is actually elevated (clear latched state=7 first if |I| < 0.20 nA!)
        backed_total = 0
        for _ in range(60):
            base_chk = stm.summarize_samples(stm.collect_telemetry(0.30))
            if abs(base_chk["i_flt_med_na"]) < 0.15:
                if not base_chk["all_valid"] or base_chk["state"] == 7:
                    rep0 = stm.self_test_adc()
                    if rep0.passed:
                        break
                else:
                    break
            step_back = 25 if abs(base_chk["i_flt_med_na"]) > 10.0 else 5
            stm.log(f"Tip close/touching at Z={args.z_min} (I={base_chk['i_flt_med_na']:+.3f} nA) -> backoff -{step_back}")
            stm.motor_move_wait(-step_back, delay_us=2500)
            backed_total += step_back
            time.sleep(0.15)
        if backed_total > 0:
            stm.motor_move_wait(-15, delay_us=2500)
            backed_total += 15
            time.sleep(0.25)

        pre2 = stm.summarize_samples(stm.collect_telemetry(0.5))
        if pre2["state"] == 7 or not pre2["all_valid"]:
            rep = stm.self_test_adc()
            if not rep.passed:
                raise RuntimeError(f"ADC self-test failed: {rep}")
        if pre2["range_idx"] != 3:
            stm.send_cmd(Cmd.SET_ADC_RANGE, bytes([3]))
            stm.log("Switched ADC range to 3 (±5.12 V, 1.56 pA/LSB)")
            time.sleep(0.35)

        # Record 5 s baseline PSD
        tlm_5s = stm.collect_telemetry(5.0)
        base = stm.summarize_samples(tlm_5s)
        summary["baseline"] = base
        t0_ms = tlm_5s[0].ms if tlm_5s else 0
        base_rows = [
            {
                "t_s": round((s.ms - t0_ms) / 1000.0, 5),
                "i_raw_na": round(stm.cv.adc_code_to_current_na(s.raw, s.range_idx), 6),
                "i_flt_na": round(stm.cv.adc_code_to_current_na(s.measured_code, s.range_idx), 6),
            }
            for s in tlm_5s
        ]
        summary["baseline_psd"] = save_baseline_psd(run_dir, base_rows, base)
        stm.log(
            f"Clean 5s baseline @ Z={args.z_min}: I_med={base['i_flt_med_na']:+.4f} nA, "
            f"raw_std={base['i_raw_std_na']*1000:.1f} pA, flt_std={base['i_flt_std_na']*1000:.1f} pA, "
            f"50Hz={base['amp50_raw_na']*1000:.1f} pA"
        )
        if base["amp50_raw_na"] > 0.15:
            raise RuntimeError(f"50 Hz too high ({base['amp50_raw_na']*1000:.0f} pA) — unplug charger for clean experiments!")
        if abs(base["i_flt_med_na"]) > 0.25:
            raise RuntimeError(f"Baseline elevated ({base['i_flt_med_na']:+.3f} nA) — check tip/sample!")
        flush_state(run_dir, stm, summary)

        # Helper: razor-sharp tip 1-code (~0.46 Å) micro-Z lock with creep pre-soak
        z_lock_hint: list[int] = [42000]  # dynamically updated to exact tunneling onset
        last_pid_cfg: list[tuple[float, float, float, float] | None] = [None]

        def save_iz_curve(iz_pts: list[tuple[int, float, float]]) -> None:
            if len(iz_pts) < 8 or (run_dir / "iz_curve.png").exists():
                return
            with (run_dir / "iz_approach.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["z_code", "i_flt_na", "i_raw_max_na"])
                w.writerows(iz_pts)
            zs = np.array([p[0] for p in iz_pts], dtype=np.float64)
            is_ = np.array([p[1] for p in iz_pts], dtype=np.float64)
            fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.5, 4.0), dpi=160)
            ax1.plot(zs, is_, "o-", ms=2.5, lw=1.1)
            ax1.set_xlabel("Z DAC Code")
            ax1.set_ylabel("Tunneling Current I (nA)")
            ax1.set_title("Sharp-Tip I(Z) Tunneling Approach Curve")
            ax1.grid(True, alpha=0.3)
            pos = is_ > 0.05
            if np.sum(pos) >= 4:
                zp, ip = zs[pos], is_[pos]
                coef = np.polyfit(zp, np.log(ip), 1)
                ax2.semilogy(zp, ip, "o", ms=3.5, label="Measured")
                ax2.semilogy(zp, np.exp(np.polyval(coef, zp)), "--", lw=1.2,
                             label=f"Exp fit: 2κ={coef[0]:.5f} /code")
                summary["iz_curve"] = {
                    "n_pts": int(len(iz_pts)),
                    "z_onset": float(zp[0]),
                    "z_lock": float(zp[-1]),
                    "two_kappa_per_code": round(float(coef[0]), 6),
                    "est_angstrom_per_code_phi45": round(float(coef[0] / (2.0 * 1.09)), 5),
                }
                ax2.legend(fontsize=8)
            ax2.set_xlabel("Z DAC Code")
            ax2.set_ylabel("Current I (nA, log scale)")
            ax2.set_title("Log-Linear Tunneling Barrier Fit")
            ax2.grid(True, which="both", alpha=0.3)
            fig.tight_layout()
            fig.savefig(run_dir / "iz_curve.png", bbox_inches="tight")
            plt.close(fig)

        def firmware_lock(
            tx: int, ty: int, target_kp: float, target_ki: float,
            sp_na: float | None = None, bias_mv: float | None = None,
            allow_motor_steps: int = 10,
        ) -> bool:
            sp_use = args.setpoint_na if sp_na is None else sp_na
            bias_use = args.bias_mv if bias_mv is None else bias_mv
            stm.collect_telemetry(0.12)
            # If ALREADY locked and close to (tx, ty), stay continuously locked without retracting Z!
            if stm.last_tlm and stm.last_tlm.state == 4:
                cur_x, cur_y = stm.last_tlm.dac[0], stm.last_tlm.dac[1]
                cur_bias_mv = stm.cv.dac_code_to_sample_bias_mv(stm.last_tlm.dac[3])
                if max(abs(cur_x - tx), abs(cur_y - ty)) <= 650:
                    want_cfg = (round(target_kp, 6), round(target_ki, 6), round(sp_use, 4), round(bias_use, 1))
                    if abs(cur_bias_mv - bias_use) >= 2.0 or last_pid_cfg[0] != want_cfg:
                        stm.set_pid(False)
                        if abs(cur_bias_mv - bias_use) >= 2.0:
                            stm.set_bias_mv(bias_use)
                        stm.set_pid(True, target_kp, target_ki, 0.0, sp_use, args.limit_pa)
                        stm.collect_telemetry(0.45)
                    if stm.last_tlm and stm.last_tlm.state == 4:
                        last_pid_cfg[0] = want_cfg
                        z_lock_hint[0] = stm.last_tlm.dac[2]
                        return True

            for attempt in range(4):
                stm.collect_telemetry(0.10)
                if stm.last_tlm and (stm.last_tlm.state == 7 or not stm.last_tlm.valid):
                    stm.set_dac(DacChannel.Z, args.z_min)
                    time.sleep(0.12)
                    rep = stm.self_test_adc()
                    if not rep.passed:
                        stm.motor_move_wait(-10, delay_us=3000)
                        time.sleep(0.15)
                        rep = stm.self_test_adc()
                        if not rep.passed:
                            return False
                elif stm.last_tlm and stm.last_tlm.state != 0:
                    stm.send_cmd(Cmd.STOP)
                    stm.collect_telemetry(0.10)

                stm.set_dac(DacChannel.Z, args.z_min)
                time.sleep(0.08)
                stm.set_bias_mv(bias_use)
                stm.set_dac(DacChannel.X, tx)
                stm.set_dac(DacChannel.Y, ty)
                time.sleep(0.12)

                # 1 kHz Hardware Soft-Landing:
                # Plant gain for razor-sharp tip (2κ ≈ 0.157 /code): Gp = 50425 * 0.157 ≈ 7942 log-units/code.
                # Using soft_kp=4e-5 (Lp≈0.32), soft_ki=1e-5 (Li≈0.08) gives smooth ~1.9 codes/ms open-air glide
                # and 100% discrete-time stable 1 kHz automatic soft-landing with ZERO host latency!
                soft_kp = min(target_kp, 0.00008)
                soft_ki = min(target_ki, 0.000008) if attempt < 2 else min(target_ki, 0.0000025)
                z_start = max(args.z_min, min(z_lock_hint[0] - 12000, 28000))
                if z_start > args.z_min:
                    stm.set_dac(DacChannel.Z, z_start)
                    s_chk = stm.collect_telemetry(0.06)
                    i_chk = float(np.median([abs(stm.cv.adc_code_to_current_na(s.measured_code, s.range_idx)) for s in s_chk])) if s_chk else 9.9
                    if (not s_chk) or any(not s.valid for s in s_chk) or i_chk > 0.12:
                        stm.set_dac(DacChannel.Z, args.z_min)
                        time.sleep(0.10)
                        stm.self_test_adc()
                        z_start = args.z_min

                stm.log(
                    f"HW_SOFT_LOCK (try {attempt+1}/4) at ({tx}, {ty}) soft=({soft_kp:.6f},{soft_ki:.6f}) -> "
                    f"target=({target_kp:.6f},{target_ki:.6f}) sp={sp_use:.2f} nA from Z={z_start}..."
                )
                try:
                    stm.set_pid(True, soft_kp, soft_ki, 0.0, sp_use, args.limit_pa)
                except Exception as pe:
                    stm.log(f"  [SoftLock] set_pid failed ({pe}) -> retract & clear")
                    stm.set_dac(DacChannel.Z, args.z_min)
                    time.sleep(0.12)
                    stm.self_test_adc()
                    continue

                locked_ok = False
                reached_max = False
                hit_fault = False
                iz_pts: list[tuple[int, float, float]] = []
                z_base = z_start
                t_start = time.monotonic()
                while time.monotonic() - t_start < 55.0:
                    samps = stm.collect_telemetry(0.35)
                    if not samps:
                        continue
                    last = samps[-1]
                    z_vals = [s.dac[2] for s in samps]
                    i_vals = [stm.cv.adc_code_to_current_na(s.measured_code, s.range_idx) for s in samps]
                    i_raws = [abs(stm.cv.adc_code_to_current_na(s.raw, s.range_idx)) for s in samps]
                    for s, iv, ir in zip(samps, i_vals, i_raws):
                        if iv > 0.04:
                            iz_pts.append((s.dac[2], round(iv, 5), round(ir, 5)))
                    z_med = float(np.median(z_vals))
                    z_std = float(np.std(z_vals))
                    i_med = float(np.median(i_vals))
                    if last.state != 4:
                        stm.log(f"  [SoftLock] Dropped to {last.state_name} at Z≈{z_med:.0f} I={i_med:+.3f} nA")
                        hit_fault = True
                        break
                    # Check if locked smoothly in tunneling!
                    if i_med >= max(0.25, sp_use * 0.45) and i_med <= max(2.2, sp_use * 2.2) and z_std < 220.0:
                        hold = stm.collect_telemetry(0.8)
                        if hold and all(s.state == 4 for s in hold):
                            st_ok = stm.summarize_samples(hold)
                            if st_ok["i_flt_med_na"] >= max(0.25, sp_use * 0.45):
                                stm.log(
                                    f"  [SoftLock] LOCKED SOLID! Z={st_ok['z_mean']:.0f}±{st_ok['z_std']:.1f} "
                                    f"I={st_ok['i_flt_med_na']:+.3f}±{st_ok['i_flt_std_na']:.3f} nA"
                                )
                                z_lock_hint[0] = int(st_ok["z_mean"])
                                # Fast CSV only (<1ms) while locked; never block 430ms rendering PNG!
                                if len(iz_pts) >= 5 and not (run_dir / "iz_approach.csv").exists():
                                    with (run_dir / "iz_approach.csv").open("w", newline="", encoding="utf-8") as _f:
                                        _w = csv.writer(_f)
                                        _w.writerow(["z_code", "i_flt_na", "i_raw_max_na"])
                                        _w.writerows(iz_pts)
                                # Seamlessly switch to target gains if higher than soft gains
                                if abs(target_kp - soft_kp) > 1e-8 or abs(target_ki - soft_ki) > 1e-8:
                                    stm.set_pid(False)
                                    stm.set_pid(True, target_kp, target_ki, 0.0, sp_use, args.limit_pa)
                                    h2 = stm.collect_telemetry(0.5)
                                    if not (h2 and all(s.state == 4 for s in h2)):
                                        stm.log(f"  [SoftLock] Target gain ({target_kp},{target_ki}) dropped -> retry")
                                        hit_fault = True
                                        break
                                    st_ok = stm.summarize_samples(h2)
                                    stm.log(
                                        f"  [SoftLock] Target gains active: Z={st_ok['z_mean']:.0f}±{st_ok['z_std']:.1f} "
                                        f"I={st_ok['i_flt_med_na']:+.3f}±{st_ok['i_flt_std_na']:.3f} nA"
                                    )
                                    z_lock_hint[0] = int(st_ok["z_mean"])
                                last_pid_cfg[0] = (round(target_kp, 6), round(target_ki, 6), round(sp_use, 4), round(bias_use, 1))
                                locked_ok = True
                                break
                    # Re-base integral if pid.integral hits its +32768 firmware clamp while still in air
                    if z_med >= z_base + 31500 and z_med < args.z_max - 1000 and i_med < 0.15:
                        z_base = int(z_med)
                        stm.log(f"  [SoftLock] Re-basing integral at Z={z_base} (I={i_med:+.3f} nA)...")
                        stm.set_pid(False)
                        stm.set_pid(True, soft_kp, soft_ki, 0.0, sp_use, args.limit_pa)
                        continue
                    if z_med >= args.z_max - 300 and i_med < 0.15:
                        reached_max = True
                        stm.set_pid(False)
                        break
                    if int((time.monotonic() - t_start) * 10) % 20 < 4:
                        stm.log(f"  [SoftLock] Gliding Z={z_med:.0f} I={i_med:+.4f} nA (t={time.monotonic()-t_start:.1f}s)")

                if locked_ok:
                    return True
                try:
                    if stm.last_tlm and stm.last_tlm.state == 4:
                        stm.set_pid(False)
                except Exception:
                    pass
                if reached_max and allow_motor_steps > 0:
                    stm.log(f"  [SoftLock] Reached z_max={args.z_max} without tunneling -> nudging motor +15 steps")
                    stm.set_dac(DacChannel.Z, args.z_min)
                    time.sleep(0.1)
                    stm.motor_move_wait(15, delay_us=3000)
                    time.sleep(0.15)
                elif hit_fault:
                    stm.set_dac(DacChannel.Z, args.z_min)
                    time.sleep(0.15)
                    stm.self_test_adc()
                    if (z_lock_hint[0] < args.z_min + 12000 or z_med < args.z_min + 12000) and allow_motor_steps > 0:
                        stm.log("  [SoftLock] Too close to z_min (thermal drift) -> backing off motor -20 steps")
                        stm.motor_move_wait(-20, delay_us=3000)
                        z_lock_hint[0] = 35000
                        time.sleep(0.15)
            return False

        # ── STAGE 2: UNLIMITED ADAPTIVE COARSE-TO-FINE APPROACH ────────────────
        stm.log("=== STAGE 2: ADAPTIVE COARSE-TO-FINE APPROACH ===")
        kp, ki = args.lock_kp, args.lock_ki
        locked = firmware_lock(args.cx, args.cy, kp, ki, args.setpoint_na, args.bias_mv, allow_motor_steps=5) if args.turbo_batch == 0 else False
        steps_done = 0
        approach_rounds = []
        full_schedule = [(5, 20), (10, 40), (25, 100), (50, 200), (100, 500)]
        schedule = [item for item in full_schedule if item[0] >= args.coarse_start_batch] or [(100, 500)]
        fine_stage = 0  # 0=coarse, 1=medium-fine (batch=5), 2=ultra-fine (batch=1)
        quiet_rounds = 0
        raw_peak_base = max(abs(base["i_raw_max_na"]), abs(base["i_raw_min_na"]))
        hint_thresh = max(0.35, 2.8 * base["amp50_raw_na"], min(0.45, raw_peak_base + 0.15))

        # Optional Stage 2A: FAST-SAFE TURBO APPROACH (~15,000-18,000 steps/min, checks full Z-stroke every turbo_batch!)
        if args.turbo_batch > 0:
            from core.protocol import payload_motor_move
            tb = min(200, max(50, args.turbo_batch))
            stm.log(f"--- TURBO-SAFE APPROACH: hop=+{tb} steps (delay=2000us) + fast Z-check [8000..56000] ---")
            turbo_hops = 0
            while steps_done < args.max_steps:
                # 1) Fast Z-stroke probe before stepping!
                hit_sig = False
                hit_z = args.z_min
                for z_probe in (20000, 34000, 46000, 56000):
                    stm.set_dac(DacChannel.Z, z_probe)
                    time.sleep(0.020)
                    s_p = stm.collect_telemetry(0.025)
                    if not s_p:
                        continue
                    if any(not x.valid for x in s_p):
                        hit_sig, hit_z = True, z_probe
                        stm.log(f"  [TURBO] Contact/saturation at Z={z_probe} (mot={s_p[-1].stepper_pos}) -> EXITING TURBO!")
                        break
                    i_flt_p = float(np.median([stm.cv.adc_code_to_current_na(x.measured_code, x.range_idx) for x in s_p]))
                    i_max_p = float(max(stm.cv.adc_code_to_current_na(x.raw, x.range_idx) for x in s_p))
                    if i_flt_p > 0.18 or i_max_p > 0.85:
                        # 40ms re-confirm to reject one-shot capacitive/EMI spikes
                        s_c = stm.collect_telemetry(0.040)
                        i_flt_c = float(np.median([stm.cv.adc_code_to_current_na(x.measured_code, x.range_idx) for x in s_c])) if s_c else 0.0
                        if (s_c and any(not x.valid for x in s_c)) or i_flt_c > 0.15:
                            hit_sig, hit_z = True, z_probe
                            stm.log(f"  [TURBO] Confirmed tunneling I_flt={i_flt_c:+.3f} nA at Z={z_probe} (mot={s_p[-1].stepper_pos}) -> EXITING TURBO!")
                            break
                stm.set_dac(DacChannel.Z, args.z_min)
                if hit_sig:
                    time.sleep(0.15)
                    st_t = stm.summarize_samples(stm.collect_telemetry(0.25))
                    if st_t["state"] == 7 or not st_t["all_valid"]:
                        rep = stm.self_test_adc()
                        if not rep.passed:
                            for _ in range(30):
                                stm.send_cmd(Cmd.MOTOR_MOVE, payload_motor_move(-20, 2500))
                                time.sleep(0.15)
                                rep = stm.self_test_adc()
                                if rep.passed:
                                    break
                    # Ensure cleanly separated at Z=z_min, then try immediate 1-code MicroZ lock!
                    for _ in range(20):
                        st_c = stm.summarize_samples(stm.collect_telemetry(0.25))
                        if st_c["all_valid"] and abs(st_c["i_flt_med_na"]) < 0.12:
                            break
                        stm.send_cmd(Cmd.MOTOR_MOVE, payload_motor_move(-15, 2500))
                        time.sleep(0.15)
                    z_lock_hint[0] = max(args.z_min + 4000, min(52000, hit_z))
                    locked = firmware_lock(args.cx, args.cy, kp, ki, args.setpoint_na, args.bias_mv, allow_motor_steps=5)
                    fine_stage = 1
                    break

                # 2) Retracted fast motor hop +tb steps
                step_now = min(tb, args.max_steps - steps_done)
                mot_before = stm.last_tlm.stepper_pos if stm.last_tlm else 0
                stm.send_cmd(Cmd.MOTOR_MOVE, payload_motor_move(step_now, 2000))
                t_w = time.monotonic()
                while time.monotonic() - t_w < step_now * 0.002 + 1.0:
                    s_m = stm.collect_telemetry(0.08)
                    if s_m and s_m[-1].stepper_pos >= mot_before + step_now - 1:
                        break
                    if s_m and (any(not x.valid for x in s_m) or abs(stm.cv.adc_code_to_current_na(s_m[-1].measured_code, s_m[-1].range_idx)) > 0.40):
                        stm.send_cmd(Cmd.STOP)
                        stm.log(f"  [TURBO] Current during retracted hop at mot={s_m[-1].stepper_pos} -> STOP & EXIT TURBO!")
                        hit_sig = True
                        break
                steps_done += step_now
                turbo_hops += 1
                if hit_sig:
                    time.sleep(0.2)
                    for _ in range(30):
                        stm.send_cmd(Cmd.MOTOR_MOVE, payload_motor_move(-20, 2500))
                        time.sleep(0.15)
                        st_c = stm.summarize_samples(stm.collect_telemetry(0.20))
                        if st_c["all_valid"] and abs(st_c["i_flt_med_na"]) < 0.12:
                            break
                        if not st_c["all_valid"]:
                            stm.self_test_adc()
                    fine_stage = 1
                    break
                if turbo_hops % 10 == 0:
                    st_p = stm.summarize_samples(stm.collect_telemetry(0.05))
                    stm.log(f"  [TURBO] done={steps_done}/{args.max_steps} mot={st_p['stepper_pos']} I_med={st_p['i_flt_med_na']:+.4f} nA")
                    summary["approach"] = {"locked": locked, "steps_done": steps_done, "turbo_hops": turbo_hops}
                    flush_state(run_dir, stm, summary)

        round_idx = 0
        while not locked and steps_done < args.max_steps and round_idx < 10:
            round_idx += 1
            if fine_stage == 2:
                cur_batch, cur_chunk, cur_sp, cur_hold = 1, min(15, args.max_steps - steps_done), args.setpoint_na, 15
                mode_lbl = "ULTRA-FINE"
            elif fine_stage == 1:
                cur_batch, cur_chunk, cur_sp, cur_hold = 5, min(35, args.max_steps - steps_done), args.setpoint_na, 12
                mode_lbl = "MED-FINE"
            else:
                cur_batch, want = schedule[min(len(schedule) - 1, quiet_rounds)]
                cur_chunk = min(want, args.max_steps - steps_done)
                cur_sp = args.setpoint_na if args.coarse_sp_na >= args.setpoint_na else args.coarse_sp_na
                cur_hold = args.hold_ms
                mode_lbl = "COARSE"

            st_chk = stm.summarize_samples(stm.collect_telemetry(0.12))
            if st_chk["state"] == 7 or not st_chk["all_valid"]:
                rep = stm.self_test_adc()
                if not rep.passed:
                    raise RuntimeError(f"ADC self-test failed before approach: {rep}")

            stm.log(
                f"--- Approach ({mode_lbl}): batch={cur_batch}, chunk={cur_chunk}, hold={cur_hold}ms, "
                f"sp={cur_sp:.2f} nA, done={steps_done}/{args.max_steps} (mot={st_chk['stepper_pos']}) ---"
            )
            res = stm.run_approach_batch(
                setpoint_na=cur_sp, limit_pa=args.limit_pa, kp=kp, ki=ki, kd=0.0,
                direction=1, batch_steps=cur_batch, max_steps=cur_chunk, hold_ms=cur_hold,
                timeout_s=max(120.0, (cur_chunk / max(1, cur_batch)) * 22.0 + cur_chunk * (cur_hold + 25) / 1000.0 + 45.0),
            )
            approach_rounds.append({"mode": mode_lbl, "batch": cur_batch, "sp": cur_sp, "t_s": round(time.monotonic(), 2), **res})
            steps_done += res.get("done_steps", 0) if res["status"] != "idle" else cur_chunk
            summary["approach"] = {"locked": locked, "steps_done": steps_done, "rounds_count": len(approach_rounds)}
            flush_state(run_dir, stm, summary)

            if res["status"] == "locked":
                # Keep firmware PID locked continuously during initial creep! Only update setpoint after 3s settle.
                stm.collect_telemetry(3.0)
                if stm.last_tlm and stm.last_tlm.state == 4:
                    if cur_sp < args.setpoint_na - 0.05:
                        stm.set_pid(False)
                        stm.set_pid(True, kp, ki, 0.0, args.setpoint_na, args.limit_pa)
                        stm.collect_telemetry(0.6)
                    if stm.last_tlm and stm.last_tlm.state == 4:
                        locked = True
                        break
                locked = firmware_lock(args.cx, args.cy, kp, ki, args.setpoint_na, args.bias_mv, allow_motor_steps=5)
                if locked:
                    break
            elif res["status"] == "idle":
                if res.get("max_abs_i", 0.0) >= hint_thresh or (hint_thresh <= 0.36 and res.get("z_sweep_hits", 0) >= 2):
                    stm.log(f"Tunneling hint in Z-sweep (zmax={res['max_abs_i']:.3f} nA) -> ULTRA-FINE (batch=1)!")
                    fine_stage = 2
                elif fine_stage == 0:
                    quiet_rounds += 1
                continue
            elif res.get("reason_id") in (3, 5, 7, 8, 10, 12):
                stm.log(f"Approach event (reason={res.get('reason_id')}: {res.get('reason')}) -> clearing fault & checking...")
                rep = stm.self_test_adc()
                if not rep.passed:
                    stm.set_dac(DacChannel.Z, args.z_min)
                    time.sleep(0.15)
                    backed = 0
                    for _ in range(40):
                        stm.motor_move_wait(-15, delay_us=3000)
                        backed += 15
                        time.sleep(0.15)
                        rep = stm.self_test_adc()
                        if rep.passed:
                            break
                    if not rep.passed:
                        raise RuntimeError(f"ADC self-test failed after -{backed} backoff: {rep}")
                else:
                    backed = 0

                stm.set_dac(DacChannel.Z, args.z_min)
                time.sleep(0.15)
                if res.get("reason_id") != 3:
                    step_back = max(2, min(15, cur_batch // 2 if fine_stage == 0 else 2))
                    raw_clean = max(0.40, raw_peak_base + 0.25)
                    for _ in range(30):
                        st = stm.summarize_samples(stm.collect_telemetry(0.25))
                        if st["all_valid"] and abs(st["i_flt_med_na"]) < 0.12 and max(abs(st["i_raw_max_na"]), abs(st["i_raw_min_na"])) < raw_clean:
                            break
                        stm.motor_move_wait(-step_back, delay_us=3000)
                        backed += step_back
                        time.sleep(0.15)
                    if backed > 0 and fine_stage == 0:
                        extra = min(12, max(4, cur_batch // 6))
                        stm.motor_move_wait(-extra, delay_us=3000)
                        backed += extra
                        time.sleep(0.15)
                    locked = firmware_lock(args.cx, args.cy, kp, ki, args.setpoint_na, args.bias_mv, allow_motor_steps=2 if backed > 0 else 0)
                    if backed > 0 and not locked:
                        stm.log(f"Real contact detected (backed -{backed} steps) -> switching to MED-FINE (batch=5)!")
                        fine_stage = 1
                    elif backed == 0 and not locked:
                        stm.log("Mid-air motor EMI spike (backed=0 & Z sweep clean) -> staying in current mode.")
            else:
                raise RuntimeError(f"Approach stopped abnormally: {res}")

        summary["approach"] = {"locked": locked, "steps_done": steps_done, "rounds": approach_rounds}
        flush_state(run_dir, stm, summary)
        if not locked:
            raise RuntimeError(f"Did not reach tunneling within {args.max_steps} steps.")

        # Helper to safely ensure lock with chosen PID & bias using 1kHz firmware lock
        def ensure_lock(tx: int, ty: int, target_kp: float, target_ki: float, sp_na: float | None = None, bias_mv: float | None = None) -> bool:
            return firmware_lock(tx, ty, target_kp, target_ki, sp_na, bias_mv, allow_motor_steps=5)

        # ── STAGE 3: 15s PIEZO CREEP PRE-SOAK RECORDING ────────────────────────
        stm.log(f"=== STAGE 3: PIEZO CREEP PRE-SOAK ({args.settle_s:.0f}s) ===")
        creep_rows = []
        t_start_creep = time.monotonic()
        creep_ms0 = None
        while time.monotonic() - t_start_creep < args.settle_s:
            chunk_t = min(3.0, max(0.3, args.settle_s - (time.monotonic() - t_start_creep)))
            sub_tlm = stm.collect_telemetry(chunk_t)
            st = stm.summarize_samples(sub_tlm)
            stm.log(f"  [Creep] state={st['state_name']} Z={st['z_mean']:.0f}±{st['z_std']:.1f} I={st['i_flt_med_na']:+.3f}±{st['i_flt_std_na']:.3f} nA")
            for s in sub_tlm:
                if creep_ms0 is None:
                    creep_ms0 = s.ms
                creep_rows.append({
                    "t_s": round((s.ms - creep_ms0) / 1000.0, 5),
                    "state": s.state,
                    "z": s.dac[2],
                    "i_raw_na": round(stm.cv.adc_code_to_current_na(s.raw, s.range_idx), 6),
                    "i_flt_na": round(stm.cv.adc_code_to_current_na(s.measured_code, s.range_idx), 6),
                })
            if st["state"] != 4:
                if not ensure_lock(args.cx, args.cy, kp, ki):
                    raise RuntimeError("Lost lock during creep settle")
        summary["creep_settle"] = save_creep_plot(run_dir, creep_rows)
        flush_state(run_dir, stm, summary)

        # ── STAGE 4: SAFE UNIPOLAR QUANTUM TUNNELING I-V ───────────────────────
        stm.log("=== STAGE 4: UNIPOLAR QUANTUM TUNNELING I-V ===")
        iv_uni, iv_bi = None, None
        if ensure_lock(args.cx, args.cy, kp, ki):
            try:
                iv_uni = stm.run_iv(20.0, 160.0, step_codes=24, samples=4)
                summary["iv_unipolar"] = {k: v for k, v in iv_uni.items() if k in ("slope_na_per_mv", "r")}
                with (run_dir / "iv_unipolar.csv").open("w", newline="", encoding="utf-8") as f:
                    w = csv.writer(f)
                    w.writerow(["bias_code", "adc_code", "bias_mv", "current_na"])
                    for row in zip(iv_uni["bias_codes"], iv_uni["adc_codes"], iv_uni["bias_mv"], iv_uni["current_na"]):
                        w.writerow(row)
                stm.collect_telemetry(0.8)
            except Exception as e:
                stm.log(f"Unipolar I-V failed: {e}")
        save_iv_plot(run_dir, iv_uni, None)
        flush_state(run_dir, stm, summary)

        # ── STAGE 5 (PRIORITY!): ZERO-SPAN CONTROL + QUASI-CH ATOMIC SWEEP ─────
        scan_kp, scan_ki = args.slow_kp, args.slow_ki
        ctrl_fft = None
        if qch_spans:
            stm.log("=== STAGE 5: ZERO-SPAN CONTROL & QUASI-CH ATOMIC SWEEP (IMAGING FIRST!) ===")
            if ensure_lock(args.cx, args.cy, scan_kp, scan_ki, args.setpoint_na, args.bias_mv):
                try:
                    sc0 = stm.run_scan(args.cx, args.cx, 32, args.cy, args.cy, 32, 1)
                    ctrl_fft = fft2_power(sc0["i_mat"])
                    st0 = save_newtip_pair(run_dir / "qch_span_0000_control", "CCC Control (span=0)", 0, sc0, None, None)
                    summary["results"]["qch_span_0000_control"] = st0
                    stm.log(f"Control (span=0): I={st0['i_med_na']:.3f}±{st0['i_flat_std_na']:.3f} nA, Z_std={st0['z_flat_std']}")
                    flush_state(run_dir, stm, summary)
                except Exception as e:
                    stm.log(f"Control scan interrupted: {e}")
                    part0 = getattr(e, "partial_scan", None)
                    if part0 is not None and part0["ny"] >= 16:
                        save_newtip_pair(run_dir / "qch_span_0000_control_partial", "CCC Control partial", 0, part0, None, None)

        candidates = []
        for sp in qch_spans:
            n_qch = 32 if sp <= 16 else 64
            q_samp = args.qch_samples
            tag = f"qch_span_{sp:04d}"
            stm.log(f"--- Quasi-CH {tag}: {n_qch}x{n_qch} samples={q_samp} (Fwd + Rev) ---")
            half = sp // 2
            x0, x1 = args.cx - half, args.cx + half
            y0, y1 = args.cy - half, args.cy + half
            sc_fwd, sc_rev = None, None
            for attempt in range(2):
                if not ensure_lock(x0, y0, scan_kp, scan_ki, args.setpoint_na, args.bias_mv):
                    break
                try:
                    sc_fwd = stm.run_scan(x0, x1, n_qch, y0, y1, n_qch, q_samp)
                    break
                except Exception as e:
                    stm.log(f"{tag} Fwd attempt {attempt+1} failed: {e}")
                    part = getattr(e, "partial_scan", None)
                    if part is not None and part["ny"] >= 16:
                        save_newtip_pair(run_dir / f"{tag}_partial_{attempt+1}", f"Quasi-CH {tag} partial", sp, part, None, None)
                    stm.collect_telemetry(0.15)
            if sc_fwd is None:
                summary["results"][tag] = {"error": "fwd failed"}
                flush_state(run_dir, stm, summary)
                continue
            stm.collect_telemetry(0.12)
            if stm.last_tlm and stm.last_tlm.state == 4:
                try:
                    sc_rev = stm.run_scan(x1, x0, n_qch, y0, y1, n_qch, q_samp)
                except Exception as e:
                    stm.log(f"{tag} Rev interrupted (Fwd preserved): {e}")
            st = save_newtip_pair(run_dir / tag, f"Quasi-CH {tag}", sp, sc_fwd, sc_rev, ctrl_fft)
            summary["results"][tag] = st
            score = (
                max(0.0, st["fwd_rev_xcorr_i"] or 0.0) * 1.5
                + max(0.0, st["fwd_rev_xcorr_z"] or 0.0) * 1.5
                + max(0.0, st["adj_row_r_i"]) * 0.5
                + (0.8 if st["hex_i"]["hex_candidate"] else 0.0)
            )
            candidates.append((score, "qch", sp, st))
            stm.log(
                f"  [{tag}] I={st['i_med_na']:.3f}±{st['i_flat_std_na']:.3f} nA | Z_std={st['z_flat_std']} | "
                f"adj_r(I)={st['adj_row_r_i']:+.3f} | xcorr(I)={st['fwd_rev_xcorr_i']} shift={st['xcorr_shift_i']} | "
                f"xcorr(Z)={st['fwd_rev_xcorr_z']} | hex(I)={st['hex_i']['hex_candidate']} | score={score:.3f}"
            )
            flush_state(run_dir, stm, summary)

        # ── STAGE 6: CONSTANT-CURRENT HOPG STEP-TERRACE SWEEP ──────────────────
        stm.log("=== STAGE 6: CONSTANT-CURRENT HOPG STEP SWEEP ===")
        cc_bias = 150.0
        cc_sp = 0.85
        for sp in cc_spans:
            n_px = 64 if sp <= 1024 else 80
            c_samp = args.cc_samples
            tag = f"cc_span_{sp:04d}"
            stm.log(f"--- Constant-Current {tag}: {n_px}x{n_px} samples={c_samp} (Fwd + Rev, +{cc_bias:.0f}mV, {cc_sp:.2f}nA) ---")
            half = sp // 2
            x0, x1 = args.cx - half, args.cx + half
            y0, y1 = args.cy - half, args.cy + half
            sc_fwd, sc_rev = None, None
            for attempt in range(2):
                if not ensure_lock(x0, y0, kp, ki, cc_sp, cc_bias):
                    break
                try:
                    sc_fwd = stm.run_scan(x0, x1, n_px, y0, y1, n_px, c_samp)
                    break
                except Exception as e:
                    stm.log(f"{tag} Fwd attempt {attempt+1} failed: {e}")
                    part = getattr(e, "partial_scan", None)
                    if part is not None and part["nx"] >= 16:
                        save_newtip_pair(run_dir / f"{tag}_partial_{attempt+1}", f"CC {tag} partial", sp, part, None, None)
                    stm.collect_telemetry(0.15)
            if sc_fwd is None:
                summary["results"][tag] = {"error": "fwd failed"}
                flush_state(run_dir, stm, summary)
                continue
            stm.collect_telemetry(0.12)
            if stm.last_tlm and stm.last_tlm.state == 4:
                try:
                    sc_rev = stm.run_scan(x1, x0, n_px, y0, y1, n_px, c_samp)
                except Exception as e:
                    stm.log(f"{tag} Rev interrupted (Fwd preserved): {e}")
            st = save_newtip_pair(run_dir / tag, f"CC {tag}", sp, sc_fwd, sc_rev, None)
            summary["results"][tag] = st
            score = (
                max(0.0, st["fwd_rev_xcorr_z"] or 0.0) * 2.0
                + max(0.0, st["fwd_rev_xcorr_i"] or 0.0) * 1.0
                + max(0.0, st["adj_row_r_z"]) * 0.5
            )
            candidates.append((score, "cc", sp, st))
            stm.log(
                f"  [{tag}] Z_std={st['z_flat_std']} | I={st['i_med_na']:.3f}±{st['i_flat_std_na']:.3f} nA | "
                f"adj_r(Z)={st['adj_row_r_z']:+.3f} | xcorr(Z)={st['fwd_rev_xcorr_z']} shift={st['xcorr_shift_z']} | "
                f"xcorr(I)={st['fwd_rev_xcorr_i']} | score={score:.3f}"
            )
            flush_state(run_dir, stm, summary)

        # ── STAGE 7: AUTOMATIC 96x96 HIGH-RES CONFIRMATION ON BEST SCALE ───────
        candidates.sort(key=lambda item: item[0], reverse=True)
        if candidates:
            best_score, best_mode, best_sp, _ = candidates[0]
            stm.log(f"=== STAGE 7: HIGH-RES 96x96 CONFIRMATION (best={best_mode} span={best_sp}, score={best_score:.3f}) ===")
            use_kp, use_ki = (scan_kp, scan_ki) if best_mode == "qch" else (kp, ki)
            use_sp = args.setpoint_na if best_mode == "qch" else cc_sp
            use_bias = args.bias_mv if best_mode == "qch" else cc_bias
            use_samp = 1 if best_mode == "qch" else 2
            half = best_sp // 2
            x0, x1 = args.cx - half, args.cx + half
            y0, y1 = args.cy - half, args.cy + half
            if ensure_lock(x0, y0, use_kp, use_ki, use_sp, use_bias):
                sc_fwd, sc_rev = None, None
                try:
                    sc_fwd = stm.run_scan(x0, x1, 96, y0, y1, 96, use_samp)
                    stm.collect_telemetry(0.12)
                    if stm.last_tlm and stm.last_tlm.state == 4:
                        try:
                            sc_rev = stm.run_scan(x1, x0, 96, y0, y1, 96, use_samp)
                        except Exception as e:
                            stm.log(f"High-res Rev interrupted (Fwd preserved): {e}")
                    st_hr = save_newtip_pair(run_dir / f"highres_{best_mode}_span_{best_sp:04d}", f"HighRes 96x96 {best_mode} span={best_sp}", best_sp, sc_fwd, sc_rev, None)
                    summary["results"]["highres_confirm"] = st_hr
                    stm.log(
                        f"  [HighRes] Z_std={st_hr['z_flat_std']} | I={st_hr['i_med_na']:.3f}±{st_hr['i_flat_std_na']:.3f} nA | "
                        f"xcorr(I)={st_hr['fwd_rev_xcorr_i']} | xcorr(Z)={st_hr['fwd_rev_xcorr_z']} | hex(I)={st_hr['hex_i']['hex_candidate']}"
                    )
                except Exception as e:
                    stm.log(f"High-res confirmation interrupted: {e}")
            flush_state(run_dir, stm, summary)

        # ── STAGE 8: CCC/IEEE CLOSED-LOOP CONTROL BENCHMARKS (POST-IMAGING) ────
        if not args.skip_benchmarks:
            stm.log("=== STAGE 8A: LOG-PID PARAMETER COMPARISON BENCHMARK ===")
            pid_configs = [
                ("Ultra-Slow", round(kp * 0.35, 6), round(ki * 0.25, 6)),
                ("Quasi-CH", round(args.slow_kp, 6), round(args.slow_ki, 6)),
                ("Optimal CC", round(kp, 6), round(ki, 6)),
                ("Aggressive", round(kp * 2.0, 6), round(ki * 2.2, 6)),
            ]
            pid_records = []
            pid_summary_list = []
            all_pid_rows = []
            for label, p_kp, p_ki in pid_configs:
                if not ensure_lock(args.cx, args.cy, p_kp, p_ki, args.setpoint_na, args.bias_mv):
                    stm.log(f"PID test '{label}' failed to lock, skipping.")
                    continue
                time.sleep(0.3)
                rows = record_timeseries(stm, 5.0)
                if not rows:
                    continue
                i_flt = np.array([r["i_flt_na"] for r in rows], dtype=np.float64)
                z_arr = np.array([r["z"] for r in rows], dtype=np.float64)
                states = np.array([r["state"] for r in rows], dtype=np.int32)
                locked_mask = states == 4
                locked_pct = float(np.mean(locked_mask) * 100.0)
                use_i = i_flt[locked_mask] if np.any(locked_mask) else i_flt
                use_z = z_arr[locked_mask] if np.any(locked_mask) else z_arr
                err_pa = (use_i - args.setpoint_na) * 1000.0
                rec_stats = {
                    "label": label,
                    "kp": p_kp,
                    "ki": p_ki,
                    "setpoint_na": args.setpoint_na,
                    "locked_pct": round(locked_pct, 1),
                    "i_mean_na": round(float(np.mean(use_i)), 4),
                    "i_std_pa": round(float(np.std(use_i) * 1000.0), 2),
                    "i_err_rms_pa": round(float(np.sqrt(np.mean(err_pa ** 2))), 2),
                    "i_err_p95_pa": round(float(np.percentile(np.abs(err_pa), 95)), 2),
                    "z_mean": round(float(np.mean(use_z)), 1),
                    "z_std": round(float(np.std(use_z)), 2),
                }
                stm.log(
                    f"  [PID {label}] Kp={p_kp} Ki={p_ki} | locked={locked_pct:.0f}% | "
                    f"I={rec_stats['i_mean_na']:+.3f} nA (err_rms={rec_stats['i_err_rms_pa']:.1f} pA, p95={rec_stats['i_err_p95_pa']:.1f} pA) | "
                    f"Z={rec_stats['z_mean']:.0f}±{rec_stats['z_std']:.1f}"
                )
                pid_summary_list.append(rec_stats)
                pid_records.append({**rec_stats, "rows": rows})
                for r in rows:
                    all_pid_rows.append({"config": label, "kp": p_kp, "ki": p_ki, **r})
            write_csv(run_dir / "pid_sweep.csv", all_pid_rows)
            save_pid_comparison(run_dir, pid_records)
            summary["pid_benchmark"] = pid_summary_list
            flush_state(run_dir, stm, summary)

            stm.log("=== STAGE 8B: SETPOINT STEP-RESPONSE BENCHMARK ===")
            step_seq = [0.50, 1.00, 0.50, 1.20, 0.75]
            step_rows = []
            step_segs = []
            step_ms0 = None
            if ensure_lock(args.cx, args.cy, kp, ki, step_seq[0], args.bias_mv):
                for sp_val in step_seq:
                    stm.collect_telemetry(0.08)
                    if stm.last_tlm is None or stm.last_tlm.state != 4:
                        if not ensure_lock(args.cx, args.cy, kp, ki, sp_val, args.bias_mv):
                            break
                    else:
                        stm.set_pid(False)
                        stm.set_pid(True, kp, ki, 0.0, sp_val, args.limit_pa)
                    seg_tlm = stm.collect_telemetry(3.0)
                    if not seg_tlm:
                        continue
                    i_arr = np.array([stm.cv.adc_code_to_current_na(s.measured_code, s.range_idx) for s in seg_tlm])
                    z_arr = np.array([s.dac[2] for s in seg_tlm], dtype=np.float64)
                    half_idx = len(i_arr) // 2
                    seg_stat = {
                        "sp_na": sp_val,
                        "i_steady_mean_na": round(float(np.mean(i_arr[half_idx:])), 4),
                        "i_steady_std_pa": round(float(np.std(i_arr[half_idx:]) * 1000.0), 2),
                        "z_steady_mean": round(float(np.mean(z_arr[half_idx:])), 1),
                        "z_steady_std": round(float(np.std(z_arr[half_idx:])), 2),
                        "locked_pct": round(float(np.mean([s.state == 4 for s in seg_tlm]) * 100.0), 1),
                    }
                    step_segs.append(seg_stat)
                    stm.log(
                        f"  [Step sp={sp_val:.2f} nA] I_steady={seg_stat['i_steady_mean_na']:+.3f} nA "
                        f"(std={seg_stat['i_steady_std_pa']:.1f} pA) | Z={seg_stat['z_steady_mean']:.0f}±{seg_stat['z_steady_std']:.1f}"
                    )
                    for s in seg_tlm:
                        if step_ms0 is None:
                            step_ms0 = s.ms
                        step_rows.append({
                            "t_s": round((s.ms - step_ms0) / 1000.0, 5),
                            "sp_na": sp_val,
                            "state": s.state,
                            "z": s.dac[2],
                            "i_raw_na": round(stm.cv.adc_code_to_current_na(s.raw, s.range_idx), 6),
                            "i_flt_na": round(stm.cv.adc_code_to_current_na(s.measured_code, s.range_idx), 6),
                        })
                save_step_response_plot(run_dir, step_rows, step_segs)
                summary["step_response"] = step_segs
                flush_state(run_dir, stm, summary)

            stm.log("=== STAGE 8C: BIAS-STEP DISTURBANCE REJECTION BENCHMARK ===")
            bias_seq = [150.0, 220.0, 150.0, 100.0, 150.0]
            dist_rows = []
            dist_segs = []
            dist_ms0 = None
            if ensure_lock(args.cx, args.cy, kp, ki, args.setpoint_na, bias_seq[0]):
                for b_mv in bias_seq:
                    stm.collect_telemetry(0.08)
                    if stm.last_tlm is None or stm.last_tlm.state != 4:
                        if not ensure_lock(args.cx, args.cy, kp, ki, args.setpoint_na, b_mv):
                            break
                    else:
                        stm.set_pid(False)
                        stm.set_bias_mv(b_mv)
                        stm.set_pid(True, kp, ki, 0.0, args.setpoint_na, args.limit_pa)
                    seg_tlm = stm.collect_telemetry(3.0)
                    if not seg_tlm:
                        continue
                    i_arr = np.array([stm.cv.adc_code_to_current_na(s.measured_code, s.range_idx) for s in seg_tlm])
                    z_arr = np.array([s.dac[2] for s in seg_tlm], dtype=np.float64)
                    half_idx = len(i_arr) // 2
                    seg_stat = {
                        "bias_mv": b_mv,
                        "i_steady_mean_na": round(float(np.mean(i_arr[half_idx:])), 4),
                        "i_peak_dev_na": round(float(np.max(np.abs(i_arr - args.setpoint_na))), 4),
                        "z_steady_mean": round(float(np.mean(z_arr[half_idx:])), 1),
                        "z_steady_std": round(float(np.std(z_arr[half_idx:])), 2),
                        "locked_pct": round(float(np.mean([s.state == 4 for s in seg_tlm]) * 100.0), 1),
                    }
                    dist_segs.append(seg_stat)
                    stm.log(
                        f"  [Disturb V={b_mv:+.0f}mV] I_steady={seg_stat['i_steady_mean_na']:+.3f} nA "
                        f"(peak_dev={seg_stat['i_peak_dev_na']:.3f} nA) | Z={seg_stat['z_steady_mean']:.0f}±{seg_stat['z_steady_std']:.1f}"
                    )
                    for s in seg_tlm:
                        if dist_ms0 is None:
                            dist_ms0 = s.ms
                        dist_rows.append({
                            "t_s": round((s.ms - dist_ms0) / 1000.0, 5),
                            "bias_mv": b_mv,
                            "state": s.state,
                            "z": s.dac[2],
                            "i_flt_na": round(stm.cv.adc_code_to_current_na(s.measured_code, s.range_idx), 6),
                        })
                if dist_rows:
                    write_csv(run_dir / "disturbance_rejection.csv", dist_rows)
                    td = np.array([r["t_s"] for r in dist_rows])
                    bd = np.array([r["bias_mv"] for r in dist_rows])
                    id_ = np.array([r["i_flt_na"] for r in dist_rows])
                    zd = np.array([r["z"] for r in dist_rows])
                    fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(9.5, 6.8), dpi=160, sharex=True)
                    ax1.plot(td, bd, "k-", lw=1.3)
                    ax1.set_ylabel("Bias (mV)")
                    ax1.set_title(f"Closed-Loop Bias-Step Disturbance Rejection (Constant Setpoint I={args.setpoint_na:.2f} nA)")
                    ax1.grid(True, alpha=0.3)
                    ax2.plot(td, id_, color="#d62728", lw=1.0)
                    ax2.axhline(args.setpoint_na, color="k", ls="--", lw=0.8)
                    ax2.set_ylabel("Current I (nA)")
                    ax2.grid(True, alpha=0.3)
                    ax3.plot(td, zd, color="#1f77b4", lw=1.1)
                    ax3.set_xlabel("Time (s)")
                    ax3.set_ylabel("Z DAC Code")
                    ax3.grid(True, alpha=0.3)
                    fig.tight_layout()
                    fig.savefig(run_dir / "disturbance_rejection.png", bbox_inches="tight")
                    plt.close(fig)
                summary["disturbance_rejection"] = dist_segs
                flush_state(run_dir, stm, summary)

            stm.log("=== STAGE 8D: BIPOLAR QUANTUM TUNNELING I-V (-120..+120 mV) ===")
            if ensure_lock(args.cx, args.cy, kp, ki):
                try:
                    iv_bi = stm.run_iv(-120.0, 120.0, step_codes=32, samples=4)
                    summary["iv_bipolar"] = {k: v for k, v in iv_bi.items() if k in ("slope_na_per_mv", "r")}
                    with (run_dir / "iv_bipolar.csv").open("w", newline="", encoding="utf-8") as f:
                        w = csv.writer(f)
                        w.writerow(["bias_code", "adc_code", "bias_mv", "current_na"])
                        for row in zip(iv_bi["bias_codes"], iv_bi["adc_codes"], iv_bi["bias_mv"], iv_bi["current_na"]):
                            w.writerow(row)
                    save_iv_plot(run_dir, iv_uni, iv_bi)
                except Exception as e:
                    stm.log(f"Bipolar I-V interrupted: {e}")
                flush_state(run_dir, stm, summary)

    except Exception as exc:
        stm.log(f"ERROR: {exc!r}")
        summary["error"] = repr(exc)
        raise
    finally:
        stm.close(retract=True)
        flush_state(run_dir, stm, summary)
        print(f"\nCCC/IEEE campaign saved to: {run_dir}", flush=True)


if __name__ == "__main__":
    main()
