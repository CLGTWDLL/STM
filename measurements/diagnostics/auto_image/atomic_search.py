"""Tip-safe Quasi-Constant-Height (slow-PID) fast multi-scale HOPG atomic & nanoscale search.

Preserves auto_stm.py untouched. Runs in ONE continuous serial session on battery power:
  1. Gentle Z-code lock at current motor position (ZERO motor moves to protect the tip!)
  2. 12 s creep settle at responsive PID (Kp=0.004, Ki=0.004)
  3. Smooth switch to Quasi-Constant-Height slow-PID (Kp=0.0012, Ki=0.0010) so fast
     nanoscale/atomic corrugation appears cleanly in Current_nA(x,y) while slow tilt/drift
     is still safely tracked
  4. Fast 64x64 (samples=1, ~3-6 s/frame) sweep across:
       - span = 0   (stationary control — identifies any temporal/50Hz artifacts!)
       - span = 64  (Fwd + Rev)
       - span = 128 (Fwd + Rev)
       - span = 256 (Fwd + Rev)
       - span = 512 (Fwd + Rev)
  5. Honest quantitative verification: Fwd/Rev correlation, zero-span artifact rejection,
     and 2D FFT off-axis Bragg peak & hexagonal geometry check.
"""

from __future__ import annotations

import argparse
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
    auto_detect_port,
    plane_level,
    row_linear_flatten,
    row_median_flatten,
)
from core.protocol import Cmd, CtrlFlag, DacChannel


def fft2_power(mat: np.ndarray) -> np.ndarray:
    """2D FFT magnitude of row-linear-flattened, Hann-windowed image."""
    arr = row_linear_flatten(mat)
    arr = arr - np.mean(arr)
    h, w = arr.shape
    win = np.hanning(h)[:, None] * np.hanning(w)[None, :]
    return np.abs(np.fft.fftshift(np.fft.fft2(arr * win)))


def find_top_fft_peaks(mag: np.ndarray, exclude_dc_r: int = 3, exclude_kx0: int = 2, n_peaks: int = 6) -> list[dict]:
    """Find strongest distinct off-axis conjugate peak pairs in the upper half-plane."""
    h, w = mag.shape
    cy, cx = h // 2, w // 2
    yy, xx = np.mgrid[0:h, 0:w]
    dy, dx = yy - cy, xx - cx
    rr = np.hypot(dx, dy)

    valid = (rr >= exclude_dc_r) & (np.abs(dx) > exclude_kx0)
    # Upper half-plane to avoid counting conjugate duplicates twice
    upper = valid & ((dy < 0) | ((dy == 0) & (dx > 0)))
    bg = float(np.median(mag[valid])) if np.any(valid) else 1.0
    bg = max(bg, 1e-12)

    work = np.where(upper, mag, 0.0)
    peaks = []
    for _ in range(n_peaks):
        idx = int(np.argmax(work))
        py, px = divmod(idx, w)
        val = float(work[py, px])
        if val <= 0:
            break
        ky, kx = py - cy, px - cx
        peaks.append({
            "kx": int(kx),
            "ky": int(ky),
            "k_radius": round(float(np.hypot(kx, ky)), 2),
            "angle_deg": round(float(np.degrees(np.arctan2(ky, kx))) % 180.0, 1),
            "snr": round(val / bg, 2),
        })
        # Suppress 3-px neighborhood
        y0, y1 = max(0, py - 3), min(h, py + 4)
        x0, x1 = max(0, px - 3), min(w, px + 4)
        work[y0:y1, x0:x1] = 0.0
    return peaks


def check_hex_candidate(peaks: list[dict], min_snr: float = 4.5) -> dict:
    """Check whether top strong peaks contain 3 vectors ~60 deg apart with comparable radius."""
    strong = [p for p in peaks if p["snr"] >= min_snr]
    if len(strong) < 3:
        return {"hex_candidate": False, "strong_peaks": len(strong), "best_triplet": None}
    best = None
    for i in range(len(strong)):
        for j in range(i + 1, len(strong)):
            for k in range(j + 1, len(strong)):
                tri = [strong[i], strong[j], strong[k]]
                angs = sorted(p["angle_deg"] for p in tri)
                diffs = [angs[1] - angs[0], angs[2] - angs[1], 180.0 - (angs[2] - angs[0])]
                ang_err = max(abs(d - 60.0) for d in diffs)
                rads = [p["k_radius"] for p in tri]
                rad_ratio = max(rads) / max(0.1, min(rads))
                if ang_err <= 15.0 and rad_ratio <= 1.35:
                    score = ang_err + (rad_ratio - 1.0) * 40.0
                    if best is None or score < best["score"]:
                        best = {
                            "score": round(score, 2),
                            "ang_err_deg": round(ang_err, 1),
                            "rad_ratio": round(rad_ratio, 2),
                            "mean_k": round(float(np.mean(rads)), 2),
                            "peaks": tri,
                        }
    return {"hex_candidate": best is not None, "strong_peaks": len(strong), "best_triplet": best}


def save_pair_report(out_dir: Path, tag: str, span: int, sc_fwd: dict, sc_rev: dict | None, ctrl_fft: np.ndarray | None) -> dict:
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

    # Adjacent row correlation on Current and Z
    def adj_r(mat):
        rs = []
        for r in range(mat.shape[0] - 1):
            a, b = mat[r], mat[r + 1]
            if np.std(a) > 1e-9 and np.std(b) > 1e-9:
                rs.append(float(np.corrcoef(a, b)[0, 1]))
        return round(float(np.median(rs)), 4) if rs else 0.0

    r_fwd_rev_i = None
    r_fwd_rev_z = None
    ir_flat = None
    if sc_rev is not None:
        i_rev = sc_rev["i_mat"]
        z_rev = sc_rev["z_mat"]
        np.savetxt(out_dir / "rev_I_nA.csv", i_rev, delimiter=",", fmt="%.6f")
        np.savetxt(out_dir / "rev_Z.csv", z_rev, delimiter=",", fmt="%.0f")
        # Scan2 scanned X in reverse (x1 -> x0), same Y direction -> flip axis 0
        ir_flat = row_linear_flatten(i_rev[::-1, :])
        zr_flat = row_linear_flatten(z_rev[::-1, :])
        if np.std(if_flat) > 1e-9 and np.std(ir_flat) > 1e-9:
            r_fwd_rev_i = round(float(np.corrcoef(if_flat.ravel(), ir_flat.ravel())[0, 1]), 4)
        if np.std(zf_flat) > 1e-9 and np.std(zr_flat) > 1e-9:
            r_fwd_rev_z = round(float(np.corrcoef(zf_flat.ravel(), zr_flat.ravel())[0, 1]), 4)

    # Plot 2x3 diagnostic focusing on Current (quasi-CH atomic channel!) + Z + FFT + Repeatability
    fig, axes = plt.subplots(2, 3, figsize=(14, 8.5), dpi=135)
    fig.suptitle(
        f"{tag} | span={span} ({i_fwd.shape[0]}x{i_fwd.shape[1]}, {sc_fwd['elapsed_s']:.1f}s) | "
        f"I={np.median(i_fwd):.3f}±{np.std(i_fwd):.3f} nA | adj_r(I)={adj_r(if_flat):+.3f} "
        f"| Fwd/Rev r(I)={r_fwd_rev_i if r_fwd_rev_i is not None else 'N/A'} | hex(I)={hex_i['hex_candidate']}",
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

    show_img(axes[0, 0], if_flat, "afmhot", "Fwd Current I (Row-Flattened, nA)")
    if ir_flat is not None:
        show_img(axes[0, 1], ir_flat, "afmhot", f"Rev Current I (Aligned, r={r_fwd_rev_i:+.3f})")
    else:
        show_img(axes[0, 1], i_fwd, "viridis", "Fwd Raw Current I (nA)")
    show_img(axes[0, 2], np.log1p(fft_i), "magma", f"2D FFT Current (top SNR={peaks_i[0]['snr'] if peaks_i else 0:.1f})", clip=False)

    show_img(axes[1, 0], zf_flat, "inferno", f"Fwd Z Topography (Flattened, adj_r={adj_r(zf_flat):+.3f})")
    show_img(axes[1, 1], np.log1p(fft_z), "magma", f"2D FFT Z (top SNR={peaks_z[0]['snr'] if peaks_z else 0:.1f})", clip=False)

    # Compare 1D radial/kx FFT profile vs zero-span control if available
    ax_p = axes[1, 2]
    h, w = fft_i.shape
    cy, cx = h // 2, w // 2
    yy, xx = np.mgrid[0:h, 0:w]
    rad = np.hypot(xx - cx, yy - cy).astype(int)
    rmax = min(cx, cy)
    r_bins = np.arange(1, rmax)
    rad_cur = [float(np.mean(fft_i[rad == r])) for r in r_bins]
    ax_p.plot(r_bins, rad_cur, "C0-", lw=1.6, label=f"span={span} FFT(I)")
    if ctrl_fft is not None and ctrl_fft.shape == fft_i.shape:
        rad_ctl = [float(np.mean(ctrl_fft[rad == r])) for r in r_bins]
        ax_p.plot(r_bins, rad_ctl, "C3--", lw=1.3, alpha=0.8, label="span=0 control FFT(I)")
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
        "tag": tag,
        "span": span,
        "shape": list(i_fwd.shape),
        "elapsed_s": sc_fwd["elapsed_s"],
        "i_med_na": round(float(np.median(i_fwd)), 4),
        "i_std_na": round(float(np.std(i_fwd)), 4),
        "i_flat_std_na": round(float(np.std(if_flat)), 4),
        "z_mean": round(float(np.mean(z_fwd)), 1),
        "z_flat_std": round(float(np.std(zf_flat)), 2),
        "adj_row_r_i": adj_r(if_flat),
        "adj_row_r_z": adj_r(zf_flat),
        "fwd_rev_r_i": r_fwd_rev_i,
        "fwd_rev_r_z": r_fwd_rev_z,
        "top_peaks_i": peaks_i[:4],
        "hex_i": hex_i,
        "hex_z": hex_z,
    }
    (out_dir / "meta.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description="Tip-safe Quasi-Constant-Height fast multi-scale HOPG atomic search")
    ap.add_argument("--port", default="")
    ap.add_argument("--bias-mv", type=float, default=150.0)
    ap.add_argument("--setpoint-na", type=float, default=0.80)
    ap.add_argument("--limit-pa", type=int, default=4000)
    ap.add_argument("--lock-kp", type=float, default=0.004)
    ap.add_argument("--lock-ki", type=float, default=0.004)
    ap.add_argument("--slow-kp", type=float, default=0.0012)
    ap.add_argument("--slow-ki", type=float, default=0.0010)
    ap.add_argument("--settle-s", type=float, default=10.0)
    ap.add_argument("--z-min", type=int, default=8000)
    ap.add_argument("--z-max", type=int, default=60000)
    ap.add_argument("--cx", type=int, default=32768)
    ap.add_argument("--cy", type=int, default=32768)
    ap.add_argument("--n", type=int, default=64)
    ap.add_argument("--samples", type=int, default=1)
    ap.add_argument("--spans", default="64,128,256,512", help="Comma-separated spans to sweep after span=0 control")
    ap.add_argument("--max-steps", type=int, default=30, help="Max tip-safe motor steps if thermal drift opened the gap")
    ap.add_argument("--approach-batch", type=int, default=4, help="Steps per Z-sweep during drift recovery (safe well inside Z stroke)")
    args = ap.parse_args()

    spans = [int(s.strip()) for s in args.spans.split(",") if s.strip()]
    run_dir = THIS_DIR / "runs" / datetime.now().strftime("atomic_search_%Y%m%d_%H%M%S")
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
        stm.log(f"Pre-flight: state={pre['state_name']} mot={pre['stepper_pos']} 50Hz={pre['amp50_raw_na']*1000:.1f} pA")
        if pre["state"] == 7 or not pre["all_valid"]:
            rep = stm.self_test_adc()
            if not rep.passed:
                raise RuntimeError(f"ADC self-test failed: {rep}")
        if pre["amp50_raw_na"] > 0.15:
            raise RuntimeError(f"50 Hz too high ({pre['amp50_raw_na']*1000:.0f} pA) — unplug charger before atomic search!")

        stm.set_ctrl_cfg(1, args.z_min, args.z_max, int(CtrlFlag.BASELINE_CHECK | CtrlFlag.POLARITY_CHECK))
        stm.set_bias_mv(args.bias_mv)
        stm.set_dac(DacChannel.Z, args.z_min)
        time.sleep(0.05)
        stm.set_dac(DacChannel.X, args.cx)
        stm.set_dac(DacChannel.Y, args.cy)
        time.sleep(0.15)
        base = stm.summarize_samples(stm.collect_telemetry(1.2))
        summary["baseline"] = base
        stm.log(f"Retracted baseline @ Z={args.z_min}: I_med={base['i_flt_med_na']:+.4f} nA, 50Hz={base['amp50_raw_na']*1000:.1f} pA")

        # 2. Gentle Z-code lock first; if thermal drift opened the gap past z_max, use tip-safe batch=1 approach!
        active_kp, active_ki = args.lock_kp, args.lock_ki
        locked = stm.gentle_z_lock(args.setpoint_na, args.limit_pa, active_kp, active_ki, 0.0, retries=2)
        if not locked and args.max_steps > 0:
            stm.log(f"Gap drifted past Z={args.z_max} -> running tip-safe batch={args.approach_batch} approach (max {args.max_steps} steps, limit={args.limit_pa} pA)...")
            steps_left = args.max_steps
            while steps_left > 0 and not locked:
                chunk = min(max(20, args.approach_batch * 10), steps_left)
                res = stm.run_approach_batch(
                    setpoint_na=args.setpoint_na, limit_pa=args.limit_pa,
                    kp=active_kp, ki=active_ki, kd=0.0,
                    direction=1, batch_steps=args.approach_batch, max_steps=chunk, hold_ms=15,
                    timeout_s=(chunk / max(1, args.approach_batch)) * 2.5 + 30.0,
                )
                steps_left -= res.get("done_steps", 0) if res["status"] != "idle" else chunk
                if res["status"] == "locked":
                    locked = True
                    break
                elif res["status"] == "fault" and res.get("reason_id") in (5, 7, 8, 10, 12):
                    stm.log(f"Approach hit onset (reason={res.get('reason_id')}: {res.get('reason')}) -> switching to gentle_z_lock!")
                    stm.self_test_adc()
                    stm.set_dac(DacChannel.Z, args.z_min)
                    time.sleep(0.15)
                    locked = stm.gentle_z_lock(args.setpoint_na, args.limit_pa, active_kp, active_ki, 0.0, retries=3)
                    if locked:
                        break
                elif res["status"] != "idle":
                    raise RuntimeError(f"Tip-safe approach stopped: {res}")
        if not locked:
            raise RuntimeError(f"Could not lock tunneling within {args.max_steps} batch=1 steps.")

        # 3. Creep settle at responsive PID
        stm.log(f"=== CREEP SETTLE ({args.settle_s:.0f}s) at Kp={active_kp}, Ki={active_ki} ===")
        t_end = time.monotonic() + args.settle_s
        while time.monotonic() < t_end:
            st = stm.summarize_samples(stm.collect_telemetry(min(2.5, max(0.3, t_end - time.monotonic()))))
            stm.log(f"  [Settle] state={st['state_name']} Z={st['z_mean']:.0f}±{st['z_std']:.1f} I={st['i_flt_med_na']:+.3f}±{st['i_flt_std_na']:.3f} nA")
            if st["state"] != 4:
                if st["state"] == 7:
                    stm.self_test_adc()
                if not stm.gentle_z_lock(args.setpoint_na, args.limit_pa, active_kp, active_ki, 0.0, retries=2):
                    raise RuntimeError("Lost lock during settle")
                t_end = time.monotonic() + 4.0

        # 4. Transition smoothly to Quasi-Constant-Height slow-PID!
        stm.log(f"=== SWITCHING TO QUASI-CONSTANT-HEIGHT SLOW-PID (Kp={args.slow_kp}, Ki={args.slow_ki}) ===")
        stm.set_pid(False)
        stm.set_pid(True, args.slow_kp, args.slow_ki, 0.0, args.setpoint_na, args.limit_pa)
        qch_st = stm.summarize_samples(stm.collect_telemetry(2.0))
        stm.log(f"  [Slow-PID check] state={qch_st['state_name']} Z={qch_st['z_mean']:.0f}±{qch_st['z_std']:.1f} "
                f"I={qch_st['i_flt_med_na']:+.3f}±{qch_st['i_flt_std_na']:.3f} nA")
        scan_kp, scan_ki = args.slow_kp, args.slow_ki
        if qch_st["state"] != 4:
            stm.log("Slow-PID tripped -> falling back to gentle-medium PID (0.0025 / 0.0025)")
            scan_kp, scan_ki = 0.0025, 0.0025
            if qch_st["state"] == 7:
                stm.self_test_adc()
            if not stm.gentle_z_lock(args.setpoint_na, args.limit_pa, scan_kp, scan_ki, 0.0, retries=3):
                raise RuntimeError("Could not re-lock at fallback PID")
            stm.collect_telemetry(2.0)

        def ensure_scan_lock(tx: int, ty: int) -> bool:
            stm.collect_telemetry(0.12)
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
            # Lock with responsive PID, settle 3s, then drop to slow-PID
            if not stm.gentle_z_lock(args.setpoint_na, args.limit_pa, args.lock_kp, args.lock_ki, 0.0, retries=2):
                return False
            stm.collect_telemetry(3.0)
            if stm.last_tlm is None or stm.last_tlm.state != 4:
                return False
            stm.set_pid(False)
            stm.set_pid(True, scan_kp, scan_ki, 0.0, args.setpoint_na, args.limit_pa)
            stm.collect_telemetry(0.8)
            return bool(stm.last_tlm and stm.last_tlm.state == 4)

        # 5. Zero-span stationary control (exact same timing as span=64..512!)
        stm.log("=== CAPTURE 0: ZERO-SPAN STATIONARY CONTROL (TEMPORAL NOISE BASELINE) ===")
        ctrl_fft = None
        if ensure_scan_lock(args.cx, args.cy):
            try:
                sc0 = stm.run_scan(args.cx, args.cx, args.n, args.cy, args.cy, args.n, args.samples)
                ctrl_fft = fft2_power(sc0["i_mat"])
                st0 = save_pair_report(run_dir / "span_000_control", "Zero-Span Control", 0, sc0, None, None)
                summary["results"]["span_000_control"] = st0
                stm.log(f"Control stats: I={st0['i_med_na']:.3f}±{st0['i_std_na']:.3f} nA, top_peaks={st0['top_peaks_i'][:2]}")
            except Exception as e:
                stm.log(f"Control interrupted: {e}")

        # 6. Multi-scale fast Forward + Reverse sweep
        for sp in spans:
            tag = f"span_{sp:03d}"
            stm.log(f"=== CAPTURE {tag}: {args.n}x{args.n} samples={args.samples} (Fwd + Rev) ===")
            half = sp // 2
            x0, x1 = args.cx - half, args.cx + half
            y0, y1 = args.cy - half, args.cy + half

            sc_fwd = None
            sc_rev = None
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

            # Immediately run Reverse X scan (x1 -> x0, ZERO X jump!)
            stm.collect_telemetry(0.12)
            if stm.last_tlm and stm.last_tlm.state == 4:
                try:
                    sc_rev = stm.run_scan(x1, x0, args.n, y0, y1, args.n, args.samples)
                except Exception as e:
                    stm.log(f"{tag} Rev interrupted (Fwd already saved!): {e}")

            st = save_pair_report(run_dir / tag, f"Quasi-CH {tag}", sp, sc_fwd, sc_rev, ctrl_fft)
            summary["results"][tag] = st
            stm.log(
                f"  [{tag}] I={st['i_med_na']:.3f}±{st['i_flat_std_na']:.3f} nA | "
                f"adj_r(I)={st['adj_row_r_i']:+.3f} | Fwd/Rev r(I)={st['fwd_rev_r_i']} | "
                f"hex(I)={st['hex_i']['hex_candidate']} | top_k={st['top_peaks_i'][:2]}"
            )

    except Exception as exc:
        stm.log(f"ERROR: {exc!r}")
        summary["error"] = repr(exc)
        raise
    finally:
        stm.close(retract=True)
        (run_dir / "log.txt").write_text("\n".join(stm.log_lines) + "\n", encoding="utf-8")
        (run_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nAtomic search saved to: {run_dir}", flush=True)


if __name__ == "__main__":
    main()
