"""New-tip full automated STM commissioning, tip-safe approach, I-V check, and quasi-CH atomic/nanoscale imaging.

Leaves auto_stm.py and all previous runs completely untouched.
Saves all outputs under runs/newtip_YYYYMMDD_HHMMSS/.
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

from auto_stm import StmSession, auto_detect_port, row_linear_flatten, row_median_flatten
from atomic_search import check_hex_candidate, fft2_power, find_top_fft_peaks
from core.protocol import Cmd, CtrlFlag, DacChannel


def max_shifted_xcorr(a: np.ndarray, b: np.ndarray, max_shift: int = 10) -> tuple[float, int, int]:
    """Compute max normalized 2D cross-correlation within [-max_shift, +max_shift] pixel shifts."""
    h, w = a.shape
    a0 = a - np.mean(a)
    b0 = b - np.mean(b)
    best_r = -2.0
    best_dy, best_dx = 0, 0
    for dy in range(-max_shift, max_shift + 1):
        for dx in range(-max_shift, max_shift + 1):
            ay0, ay1 = max(0, dy), min(h, h + dy)
            by0, by1 = max(0, -dy), min(h, h - dy)
            ax0, ax1 = max(0, dx), min(w, w + dx)
            bx0, bx1 = max(0, -dx), min(w, w - dx)
            sub_a = a0[ay0:ay1, ax0:ax1]
            sub_b = b0[by0:by1, bx0:bx1]
            denom = float(np.linalg.norm(sub_a) * np.linalg.norm(sub_b))
            if denom < 1e-12:
                continue
            r = float(np.sum(sub_a * sub_b) / denom)
            if r > best_r:
                best_r = r
                best_dy, best_dx = dy, dx
    return (round(best_r, 4) if best_r > -1.5 else 0.0), best_dy, best_dx


def save_newtip_pair(out_dir: Path, tag: str, span: int, sc_fwd: dict, sc_rev: dict | None, ctrl_fft: np.ndarray | None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    i_fwd = sc_fwd["i_mat"]
    z_fwd = sc_fwd["z_mat"]
    np.savetxt(out_dir / "fwd_I_nA.csv", i_fwd, delimiter=",", fmt="%.6f")
    np.savetxt(out_dir / "fwd_Z.csv", z_fwd, delimiter=",", fmt="%.0f")

    if_flat = row_linear_flatten(i_fwd)
    zf_flat = row_linear_flatten(z_fwd)
    fft_i = fft2_power(i_fwd)
    fft_z = fft2_power(z_fwd)
    peaks_i = find_top_fft_peaks(fft_i)
    peaks_z = find_top_fft_peaks(fft_z)
    hex_i = check_hex_candidate(peaks_i)
    hex_z = check_hex_candidate(peaks_z)

    def adj_r(mat):
        rs = []
        for r in range(mat.shape[0] - 1):
            a, b = mat[r], mat[r + 1]
            if np.std(a) > 1e-9 and np.std(b) > 1e-9:
                rs.append(float(np.corrcoef(a, b)[0, 1]))
        return round(float(np.median(rs)), 4) if rs else 0.0

    r_i, r_z = None, None
    xc_i, xcdy_i, xcdx_i = None, 0, 0
    xc_z, xcdy_z, xcdx_z = None, 0, 0
    ir_flat = None
    if sc_rev is not None:
        i_rev = sc_rev["i_mat"]
        z_rev = sc_rev["z_mat"]
        np.savetxt(out_dir / "rev_I_nA.csv", i_rev, delimiter=",", fmt="%.6f")
        np.savetxt(out_dir / "rev_Z.csv", z_rev, delimiter=",", fmt="%.0f")
        ir_flat = row_linear_flatten(i_rev[::-1, :])
        zr_flat = row_linear_flatten(z_rev[::-1, :])
        if np.std(if_flat) > 1e-9 and np.std(ir_flat) > 1e-9:
            r_i = round(float(np.corrcoef(if_flat.ravel(), ir_flat.ravel())[0, 1]), 4)
            xc_i, xcdy_i, xcdx_i = max_shifted_xcorr(if_flat, ir_flat, max_shift=10)
        if np.std(zf_flat) > 1e-9 and np.std(zr_flat) > 1e-9:
            r_z = round(float(np.corrcoef(zf_flat.ravel(), zr_flat.ravel())[0, 1]), 4)
            xc_z, xcdy_z, xcdx_z = max_shifted_xcorr(zf_flat, zr_flat, max_shift=10)

    fig, axes = plt.subplots(2, 3, figsize=(14, 8.6), dpi=135)
    xc_txt = f"xcorr={xc_i:+.3f}({xcdx_i:+d},{xcdy_i:+d})" if xc_i is not None else "N/A"
    fig.suptitle(
        f"{tag} | span={span} ({i_fwd.shape[0]}x{i_fwd.shape[1]}, {sc_fwd['elapsed_s']:.1f}s) | "
        f"I={np.median(i_fwd):.3f}±{np.std(i_fwd):.3f} nA | adj_r(I)={adj_r(if_flat):+.3f} | "
        f"Fwd/Rev {xc_txt} | hex(I)={hex_i['hex_candidate']}",
        fontsize=10,
    )

    def show_img(ax, arr, cmap, title, clip=True):
        if clip:
            lo, hi = np.percentile(arr, [2, 98])
            if hi <= lo:
                lo, hi = float(arr.min()), float(arr.max()) + 1e-6
            im = ax.imshow(arr, cmap=cmap, vmin=lo, vmax=hi, origin="upper")
        else:
            im = ax.imshow(arr, cmap=cmap, origin="upper")
        ax.set_title(title, fontsize=9)
        plt.colorbar(im, ax=ax, fraction=0.046, pad=0.04)

    show_img(axes[0, 0], if_flat, "afmhot", "Fwd Current I (Flattened, nA)")
    if ir_flat is not None:
        show_img(axes[0, 1], ir_flat, "afmhot", f"Rev Current I (r={r_i:+.3f}, xcorr={xc_i:+.3f})")
    else:
        show_img(axes[0, 1], i_fwd, "viridis", "Fwd Raw Current I (nA)")
    show_img(axes[0, 2], np.log1p(fft_i), "magma", f"2D FFT Current (top SNR={peaks_i[0]['snr'] if peaks_i else 0:.1f})", clip=False)

    show_img(axes[1, 0], row_median_flatten(z_fwd), "inferno", f"Fwd Z Topography (adj_r={adj_r(zf_flat):+.3f}, xcZ={xc_z if xc_z is not None else 'N/A'})")
    show_img(axes[1, 1], np.log1p(fft_z), "magma", f"2D FFT Z (top SNR={peaks_z[0]['snr'] if peaks_z else 0:.1f})", clip=False)

    ax_p = axes[1, 2]
    h, w = fft_i.shape
    cy, cx = h // 2, w // 2
    yy, xx = np.mgrid[0:h, 0:w]
    rad = np.hypot(xx - cx, yy - cy).astype(int)
    r_bins = np.arange(1, min(cx, cy))
    ax_p.plot(r_bins, [float(np.mean(fft_i[rad == r])) for r in r_bins], "C0-", lw=1.6, label=f"span={span} FFT(I)")
    if ctrl_fft is not None and ctrl_fft.shape == fft_i.shape:
        ax_p.plot(r_bins, [float(np.mean(ctrl_fft[rad == r])) for r in r_bins], "C3--", lw=1.3, alpha=0.8, label="span=0 control FFT(I)")
    ax_p.set_yscale("log")
    ax_p.set_xlabel("Spatial frequency k (cycles / frame)")
    ax_p.set_ylabel("Mean FFT magnitude")
    ax_p.set_title("Radial FFT vs Zero-Span Control", fontsize=9)
    ax_p.legend(fontsize=8)
    ax_p.grid(True, alpha=0.3)

    plt.tight_layout()
    fig.savefig(out_dir / "report.png")
    plt.close(fig)

    stats = {
        "tag": tag, "span": span, "shape": list(i_fwd.shape), "elapsed_s": sc_fwd["elapsed_s"],
        "i_med_na": round(float(np.median(i_fwd)), 4), "i_std_na": round(float(np.std(i_fwd)), 4),
        "i_flat_std_na": round(float(np.std(if_flat)), 4),
        "z_mean": round(float(np.mean(z_fwd)), 1), "z_flat_std": round(float(np.std(zf_flat)), 2),
        "adj_row_r_i": adj_r(if_flat), "adj_row_r_z": adj_r(zf_flat),
        "fwd_rev_r_i": r_i, "fwd_rev_xcorr_i": xc_i, "xcorr_shift_i": [xcdx_i, xcdy_i],
        "fwd_rev_r_z": r_z, "fwd_rev_xcorr_z": xc_z, "xcorr_shift_z": [xcdx_z, xcdy_z],
        "top_peaks_i": peaks_i[:4], "hex_i": hex_i, "hex_z": hex_z,
    }
    (out_dir / "meta.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description="New-tip adaptive approach + I-V + quasi-CH multi-scale atomic search")
    ap.add_argument("--port", default="")
    ap.add_argument("--bias-mv", type=float, default=120.0)
    ap.add_argument("--setpoint-na", type=float, default=0.70)
    ap.add_argument("--limit-pa", type=int, default=4000)
    ap.add_argument("--coarse-sp-na", type=float, default=0.30)
    ap.add_argument("--lock-kp", type=float, default=0.004)
    ap.add_argument("--lock-ki", type=float, default=0.0035)
    ap.add_argument("--slow-kp", type=float, default=0.0012)
    ap.add_argument("--slow-ki", type=float, default=0.0010)
    ap.add_argument("--settle-s", type=float, default=10.0)
    ap.add_argument("--z-min", type=int, default=8000)
    ap.add_argument("--z-max", type=int, default=60000)
    ap.add_argument("--cx", type=int, default=32768)
    ap.add_argument("--cy", type=int, default=32768)
    ap.add_argument("--n", type=int, default=64)
    ap.add_argument("--samples", type=int, default=1)
    ap.add_argument("--max-steps", type=int, default=4000)
    ap.add_argument("--hold-ms", type=int, default=15)
    ap.add_argument("--coarse-start-batch", type=int, default=5)
    ap.add_argument("--approach-only", action="store_true", help="Stop and retract Z safely as soon as tunneling is detected (safe while laptop charges)")
    ap.add_argument("--spans", default="64,128,256,512,1024")
    args = ap.parse_args()
    args.hold_ms = max(5, min(50, args.hold_ms))

    spans = [int(s.strip()) for s in args.spans.split(",") if s.strip()]
    run_dir = THIS_DIR / "runs" / datetime.now().strftime("newtip_%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    port = args.port or auto_detect_port()
    stm = StmSession(port)
    summary: dict = {"run_dir": str(run_dir), "args": vars(args), "results": {}}

    try:
        pong = stm.open()
        summary["pong"] = dict(version=pong.version_text, uptime_ms=pong.uptime_ms)
        stm.set_stream(True, 79)

        # 1. Pre-flight check
        tlm = stm.collect_telemetry(1.5)
        pre = stm.summarize_samples(tlm)
        summary["preflight"] = pre
        stm.log(f"Pre-flight: state={pre['state_name']} dac={pre['dac']} mot={pre['stepper_pos']} "
                f"I_med={pre['i_flt_med_na']:+.4f} nA 50Hz={pre['amp50_raw_na']*1000:.1f} pA")

        # Set safe Z range & ensure Z is fully retracted first before any motor backoff
        stm.set_ctrl_cfg(1, args.z_min, args.z_max, int(CtrlFlag.BASELINE_CHECK | CtrlFlag.POLARITY_CHECK))
        stm.set_bias_mv(args.bias_mv)
        stm.set_dac(DacChannel.Z, args.z_min)
        time.sleep(0.05)
        stm.set_dac(DacChannel.X, args.cx)
        stm.set_dac(DacChannel.Y, args.cy)
        time.sleep(0.15)

        # Safety: if new tip is already touching/saturated at Z=z_min, gently back off motor FIRST
        # (must happen BEFORE ADC self-test because raw=0/65535 saturation fails adc_ok!)
        backed_total = 0
        for step_i in range(60):
            base = stm.summarize_samples(stm.collect_telemetry(0.30))
            if base["all_valid"] and abs(base["i_flt_med_na"]) < 0.12:
                break
            step_back = 25 if abs(base["i_flt_med_na"]) > 10.0 else 5
            stm.log(f"Tip in contact/close at Z={args.z_min} (I={base['i_flt_med_na']:+.3f} nA, valid={base['all_valid']}) -> backing off motor -{step_back} steps (total -{backed_total})...")
            stm.motor_move_wait(-step_back, delay_us=2500)
            backed_total += step_back
            time.sleep(0.15)
        if backed_total > 0:
            # Back off a small extra margin (-15 steps) so tunneling lands comfortably mid-Z-stroke
            stm.motor_move_wait(-15, delay_us=2500)
            backed_total += 15
            time.sleep(0.20)
            stm.log(f"Motor backoff finished (-{backed_total} steps total).")

        tlm_post = stm.collect_telemetry(0.5)
        pre2 = stm.summarize_samples(tlm_post)
        if pre2["state"] == 7 or not pre2["all_valid"]:
            rep = stm.self_test_adc()
            if not rep.passed:
                raise RuntimeError(f"ADC self-test failed even after -{backed_total} backoff: {rep}")
        # Switch ADC to highest-resolution range 3 (±5.12 V, 1.56 pA/LSB) if needed
        if pre2["range_idx"] != 3:
            stm.send_cmd(Cmd.SET_ADC_RANGE, bytes([3]))
            stm.log("Switched ADC range to 3 (±5.12 V, highest resolution)")
            stm.collect_telemetry(0.3)

        base = stm.summarize_samples(stm.collect_telemetry(1.2))
        summary["baseline"] = base
        stm.log(f"Clean retracted baseline @ Z={args.z_min}: I_med={base['i_flt_med_na']:+.4f} nA, 50Hz={base['amp50_raw_na']*1000:.1f} pA")
        max_50hz = 0.85 if args.approach_only else 0.15
        if base["amp50_raw_na"] > max_50hz:
            raise RuntimeError(f"50 Hz too high ({base['amp50_raw_na']*1000:.0f} pA > {max_50hz*1000:.0f} pA) — unplug charger first!")
        if abs(base["i_flt_med_na"]) > 0.25:
            raise RuntimeError(f"Baseline still elevated ({base['i_flt_med_na']:+.3f} nA) after -{backed_total} backoff — check tip/sample physically!")

        # 2. Try gentle Z-lock at 0 motor steps first (skip in --approach-only where batch 0 already does Z sweep)
        kp, ki = args.lock_kp, args.lock_ki
        locked = False if args.approach_only else stm.gentle_z_lock(args.setpoint_na, args.limit_pa, kp, ki, 0.0, retries=2)
        steps_done = 0
        approach_rounds = []
        full_schedule = [(5, 20), (10, 40), (25, 100), (50, 200), (100, 500)]
        schedule = [item for item in full_schedule if item[0] >= args.coarse_start_batch] or [(100, 500)]
        fine_mode = False
        quiet_rounds = 0
        raw_peak_base = max(abs(base["i_raw_max_na"]), abs(base["i_raw_min_na"]))
        hint_thresh = max(0.30, 2.8 * base["amp50_raw_na"], raw_peak_base + 0.20)
        auto_coarse_sp = min(2.20, max(args.coarse_sp_na, 3.0 * base["amp50_raw_na"] + 0.50, raw_peak_base + 0.60)) if args.approach_only else args.coarse_sp_na

        while not locked and steps_done < args.max_steps:
            if fine_mode:
                cur_batch, cur_chunk, cur_sp = 1, min(15, args.max_steps - steps_done), args.setpoint_na
            else:
                cur_batch, want = schedule[min(len(schedule) - 1, quiet_rounds)]
                cur_chunk = min(want, args.max_steps - steps_done)
                cur_sp = auto_coarse_sp

            cur_hold = 15 if fine_mode else args.hold_ms
            st_chk = stm.summarize_samples(stm.collect_telemetry(0.15))
            if st_chk["state"] == 7 or not st_chk["all_valid"]:
                rep = stm.self_test_adc()
                if not rep.passed:
                    raise RuntimeError(f"ADC self-test failed before approach: {rep}")
            stm.log(f"--- New-tip Approach ({'FINE' if fine_mode else 'COARSE'}): batch={cur_batch}, chunk={cur_chunk}, hold={cur_hold}ms, sp={cur_sp:.2f} nA, hint={hint_thresh:.2f} nA, done={steps_done}/{args.max_steps} ---")
            res = stm.run_approach_batch(
                setpoint_na=cur_sp, limit_pa=args.limit_pa, kp=kp, ki=ki, kd=0.0,
                direction=1, batch_steps=cur_batch, max_steps=cur_chunk, hold_ms=cur_hold,
                timeout_s=max(120.0, (cur_chunk / max(1, cur_batch)) * 22.0 + cur_chunk * (cur_hold + 25) / 1000.0 + 45.0),
            )
            approach_rounds.append({"fine": fine_mode, "batch": cur_batch, "sp": cur_sp, **res})
            steps_done += res.get("done_steps", 0) if res["status"] != "idle" else cur_chunk

            if res["status"] == "locked":
                if not args.approach_only and cur_sp < args.setpoint_na - 0.05:
                    stm.set_pid(False)
                    stm.set_pid(True, kp, ki, 0.0, args.setpoint_na, args.limit_pa)
                    stm.collect_telemetry(0.5)
                locked = True
                break
            elif res["status"] == "idle":
                if (res.get("max_abs_i", 0.0) >= hint_thresh or (hint_thresh <= 0.35 and res.get("z_sweep_hits", 0) >= 2)) and not fine_mode:
                    stm.log(f"Current hint in Z-sweep (zmax={res['max_abs_i']:.3f} nA >= {hint_thresh:.2f} nA) -> switching to FINE!")
                    fine_mode = True
                elif not fine_mode:
                    quiet_rounds += 1
                continue
            elif res.get("reason_id") in (3, 5, 7, 8, 10, 12):
                stm.log(f"Approach event (reason={res.get('reason_id')}: {res.get('reason')}) -> clearing fault & gentle recovery...")
                rep = stm.self_test_adc()
                if not rep.passed:
                    raise RuntimeError(f"ADC self-test failed: {rep}")
                stm.set_dac(DacChannel.Z, args.z_min)
                time.sleep(0.15)
                if res.get("reason_id") != 3:
                    step_back = max(2, min(15, cur_batch // 2 if not fine_mode else 2))
                    raw_clean = max(0.40, raw_peak_base + 0.25)
                    backed = 0
                    for _ in range(30):
                        st = stm.summarize_samples(stm.collect_telemetry(0.25))
                        if st["all_valid"] and abs(st["i_flt_med_na"]) < 0.12 and max(abs(st["i_raw_max_na"]), abs(st["i_raw_min_na"])) < raw_clean:
                            break
                        stm.motor_move_wait(-step_back, delay_us=3000)
                        backed += step_back
                        time.sleep(0.15)
                    if backed > 0 and not fine_mode:
                        extra = min(15, max(5, cur_batch // 5))
                        stm.motor_move_wait(-extra, delay_us=3000)
                        backed += extra
                        time.sleep(0.15)
                    if args.approach_only:
                        st_park = stm.summarize_samples(stm.collect_telemetry(0.5))
                        stm.log(f"APPROACH-ONLY CONTACT DETECTED & SAFELY PARKED! Backed -{backed} steps -> mot={st_park['stepper_pos']}, Z={st_park['z_mean']:.0f}, I_med={st_park['i_flt_med_na']:+.4f} nA, valid={st_park['all_valid']}")
                        summary["approach_only_park"] = {"backed": backed, **st_park}
                        locked = True
                        break
                    locked = stm.gentle_z_lock(args.setpoint_na, args.limit_pa, kp, ki, 0.0, retries=2 if backed > 0 else 1)
                    if backed > 0:
                        fine_mode = True
                    elif not locked:
                        stm.log("Mid-air motor EMI spike (backed=0 & Z sweep clean) -> staying in COARSE mode.")
            else:
                raise RuntimeError(f"Approach stopped abnormally: {res}")

        summary["approach"] = {"locked": locked, "steps_done": steps_done, "rounds": approach_rounds}
        if not locked:
            raise RuntimeError(f"New tip did not reach tunneling within {args.max_steps} steps.")

        if args.approach_only:
            st_lock = stm.summarize_samples(stm.collect_telemetry(1.0))
            summary["approach_only_lock"] = st_lock
            stm.log(f"APPROACH-ONLY SUCCESS! Locked at mot={st_lock['stepper_pos']}, Z={st_lock['z_mean']:.0f}, I={st_lock['i_flt_med_na']:+.3f} nA. Parking Z safely at {args.z_min} for clean battery scan.")
            return

        # 3. Creep settle + I-V verification of the brand new tip!
        stm.log(f"=== STAGE 3: NEW-TIP CREEP SETTLE ({args.settle_s:.0f}s) & I-V CHECK ===")
        t_end = time.monotonic() + args.settle_s
        while time.monotonic() < t_end:
            st = stm.summarize_samples(stm.collect_telemetry(min(2.5, max(0.3, t_end - time.monotonic()))))
            stm.log(f"  [Settle] state={st['state_name']} Z={st['z_mean']:.0f}±{st['z_std']:.1f} I={st['i_flt_med_na']:+.3f}±{st['i_flt_std_na']:.3f} nA")
            if st["state"] != 4:
                if st["state"] == 7:
                    stm.self_test_adc()
                if not stm.gentle_z_lock(args.setpoint_na, args.limit_pa, kp, ki, 0.0, retries=3):
                    raise RuntimeError("Lost lock during new-tip settle")
                t_end = time.monotonic() + 4.0

        # Gentle I-V verification (+15 to +140 mV)
        try:
            iv_res = stm.run_iv(15.0, min(140.0, args.bias_mv * 1.25), step_codes=32, samples=4)
            summary["iv_check"] = {k: v for k, v in iv_res.items() if k in ("slope_na_per_mv", "r")}
            with (run_dir / "iv_check.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["bias_code", "adc_code", "bias_mv", "current_na"])
                for row in zip(iv_res["bias_codes"], iv_res["adc_codes"], iv_res["bias_mv"], iv_res["current_na"]):
                    w.writerow(row)
            stm.collect_telemetry(0.8)
        except Exception as e:
            stm.log(f"IV check skipped/interrupted: {e}")

        # 4. Transition to Quasi-Constant-Height slow-PID for atomic/nanoscale imaging
        scan_kp, scan_ki = args.slow_kp, args.slow_ki
        def ensure_scan_lock(tx: int, ty: int, use_slow: bool = True) -> bool:
            stm.collect_telemetry(0.15)
            if stm.last_tlm and stm.last_tlm.state == 4:
                return True
            stm.log(f"Re-locking gently at ({tx}, {ty})...")
            if stm.last_tlm and stm.last_tlm.state == 7:
                stm.self_test_adc()
            elif stm.last_tlm and stm.last_tlm.state != 0:
                stm.send_cmd(Cmd.STOP)
                stm.collect_telemetry(0.1)
            stm.set_dac(DacChannel.Z, args.z_min)
            time.sleep(0.05)
            stm.set_dac(DacChannel.X, tx)
            stm.set_dac(DacChannel.Y, ty)
            time.sleep(0.1)
            if not stm.gentle_z_lock(args.setpoint_na, args.limit_pa, kp, ki, 0.0, retries=3):
                return False
            stm.collect_telemetry(3.0)
            if stm.last_tlm is None or stm.last_tlm.state != 4:
                return False
            if use_slow:
                stm.set_pid(False)
                stm.set_pid(True, scan_kp, scan_ki, 0.0, args.setpoint_na, args.limit_pa)
                stm.collect_telemetry(0.8)
            return bool(stm.last_tlm and stm.last_tlm.state == 4)

        if stm.last_tlm and stm.last_tlm.state == 4:
            stm.log(f"Switching to Quasi-CH slow-PID (Kp={scan_kp}, Ki={scan_ki})...")
            stm.set_pid(False)
            stm.set_pid(True, scan_kp, scan_ki, 0.0, args.setpoint_na, args.limit_pa)
            qst = stm.summarize_samples(stm.collect_telemetry(1.5))
            stm.log(f"  [Slow-PID] state={qst['state_name']} Z={qst['z_mean']:.0f}±{qst['z_std']:.1f} I={qst['i_flt_med_na']:+.3f}±{qst['i_flt_std_na']:.3f} nA")
            if qst["state"] != 4:
                scan_kp, scan_ki = 0.0025, 0.0020
                stm.log(f"Falling back to Kp={scan_kp}, Ki={scan_ki}")

        # 5. Zero-span control
        stm.log("=== STAGE 4: ZERO-SPAN CONTROL ===")
        ctrl_fft = None
        if ensure_scan_lock(args.cx, args.cy):
            try:
                sc0 = stm.run_scan(args.cx, args.cx, args.n, args.cy, args.cy, args.n, args.samples)
                ctrl_fft = fft2_power(sc0["i_mat"])
                st0 = save_newtip_pair(run_dir / "span_000_control", "NewTip Control", 0, sc0, None, None)
                summary["results"]["span_000_control"] = st0
                stm.log(f"Control: I={st0['i_med_na']:.3f}±{st0['i_flat_std_na']:.3f} nA, Z_std={st0['z_flat_std']}")
            except Exception as e:
                stm.log(f"Control interrupted: {e}")

        # 6. Multi-scale Fwd + Rev sweep
        for sp in spans:
            tag = f"span_{sp:04d}"
            stm.log(f"=== STAGE 5 ({tag}): {args.n}x{args.n} samples={args.samples} (Fwd + Rev) ===")
            half = sp // 2
            x0, x1 = args.cx - half, args.cx + half
            y0, y1 = args.cy - half, args.cy + half
            sc_fwd, sc_rev = None, None
            for attempt in range(2):
                if not ensure_scan_lock(x0, y0):
                    break
                try:
                    sc_fwd = stm.run_scan(x0, x1, args.n, y0, y1, args.n, args.samples)
                    break
                except Exception as e:
                    stm.log(f"{tag} Fwd attempt {attempt+1} failed: {e}")
                    stm.collect_telemetry(0.15)
            if sc_fwd is None:
                summary["results"][tag] = {"error": "fwd failed"}
                continue

            stm.collect_telemetry(0.12)
            if stm.last_tlm and stm.last_tlm.state == 4:
                try:
                    sc_rev = stm.run_scan(x1, x0, args.n, y0, y1, args.n, args.samples)
                except Exception as e:
                    stm.log(f"{tag} Rev interrupted (Fwd saved!): {e}")

            st = save_newtip_pair(run_dir / tag, f"NewTip {tag}", sp, sc_fwd, sc_rev, ctrl_fft)
            summary["results"][tag] = st
            stm.log(
                f"  [{tag}] I={st['i_med_na']:.3f}±{st['i_flat_std_na']:.3f} nA | Z_std={st['z_flat_std']} | "
                f"adj_r(I)={st['adj_row_r_i']:+.3f} | xcorr(I)={st['fwd_rev_xcorr_i']} shift={st['xcorr_shift_i']} | "
                f"xcorr(Z)={st['fwd_rev_xcorr_z']} | hex(I)={st['hex_i']['hex_candidate']}"
            )

    except Exception as exc:
        stm.log(f"ERROR: {exc!r}")
        summary["error"] = repr(exc)
        raise
    finally:
        stm.close(retract=True)
        (run_dir / "log.txt").write_text("\n".join(stm.log_lines) + "\n", encoding="utf-8")
        (run_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nNew-tip results saved to: {run_dir}", flush=True)


if __name__ == "__main__":
    main()
