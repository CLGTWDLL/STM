"""Independent real-model PreAmp sawtooth experiment (no Phase 1--3 writes).

Run with /home/lhh/miniconda3/envs/stm_sim/bin/python -B src/study_sawtooth_15pf.py
Transient/AC vectors, decks, logs and QA are retained under new study names.
Only the explicitly named study outputs are replaced when this script is rerun.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import warnings

sys.dont_write_bytecode = True

import numpy as np
from scipy.optimize import brentq, minimize_scalar

from config import DATA, MODELS, NGSPICE_BIN, PROJECT, VALIDATION
from phase2_common import complex_data, crossings, logat, out, run
from phase2_tia import Case, IN, MODEL, RF, RISO, circuit
from phase3_fonts import register

PERIOD = 0.2
FALL = 100e-6
RISE = PERIOD - FALL
VIN_MAX = 3.3
RIN = 200e6
K = RF / RIN
FULL_SCALE = K * VIN_MAX
SLOPE = VIN_MAX / RISE
STOP = 3 * PERIOD
EDGE_END = 2 * PERIOD
EDGE_START = EDGE_END - FALL
MAX_STEP = 2e-6
ERROR_BAND = 0.01 * FULL_SCALE
QA = VALIDATION / "sawtooth_15pf"
METRICS_PATH = DATA / "sawtooth_15pf_metrics.json"
FIGURE_PATH = PROJECT / "figures/fig09_sawtooth_5Hz_15pF_vs_5pF.png"
CASES = (("c15_rin_c0", 15.0, 0.0), ("c5_rin_c0", 5.0, 0.0),
         ("c15_rin_c0p5", 15.0, 0.5))
FREQUENCIES = (5.0, 50.0, 100.0)


def stimulus_points():
    return [(0.0, 0.0), *[(t, v) for cycle in range(3)
            for t, v in ((cycle * PERIOD + RISE, VIN_MAX),
                         ((cycle + 1) * PERIOD, 0.0))]]


def vin_at(time):
    points = np.array(stimulus_points())
    return np.interp(time, points[:, 0], points[:, 1])


def exact_first_order(time, cf_pF, cp_pF):
    """Exact continuous solution on every PWL segment, starting at DC 0.

    H(s) = -K (1+s*Rin*Cp)/(1+s*Rf*Cf), ideal op amp, unloaded output.
    The finite 100 us reset is included; no step or instantaneous-reset shortcut.
    """
    time = np.asarray(time, dtype=float)
    flat = time.ravel()
    result = np.full_like(flat, np.nan)
    tau, zero = RF * cf_pF * 1e-12, RIN * cp_pF * 1e-12
    state = 0.0
    points = stimulus_points()
    for (left, v0), (right, v1) in zip(points[:-1], points[1:]):
        slope = (v1 - v0) / (right - left)
        a, b = -K * (v0 + zero * slope), -K * slope

        def segment(u):
            return a + b * (u - tau) + (state - a + b * tau) * np.exp(-u / tau)

        take = (flat >= left - 1e-14) & (flat <= right + 1e-14)
        result[take] = segment(flat[take] - left)
        state = float(segment(right - left))
    if not np.isfinite(result).all():
        raise ValueError("First-order evaluation outside the simulated interval")
    return result.reshape(time.shape)


def simulate(name, cf_pF, cp_pF):
    lines = [line for line in circuit(Case(rf_ohm=100e6, cf_pF=cf_pF, cin_pF=10))
             if not line.startswith("IT ")]
    pwl = " ".join(f"{t:.12g} {v:.12g}" for t, v in stimulus_points())
    lines += [f"Vin vin 0 DC 0 AC 1 PWL({pwl})", f"Rin vin {IN} {RIN:.12g}",
              "Rprobe pa_link 0 1meg", "Cprobe pa_link 0 20p"]
    if cp_pF:
        lines.append(f"Crin vin {IN} {cp_pF * 1e-12:.12g}")
    result = run("sawtooth_15pf", name, lines, [
        "op", out("op", ("v(pa_link)", f"v({IN})")),
        "ac dec 400 0.01 100k", out("ac", ("v(pa_link)",)),
        f"tran {MAX_STEP:.12g} {STOP:.12g} 0 {MAX_STEP:.12g}",
        out("tran", ("v(vin)", "v(pa_link)", f"v({IN})")),
    ], {"op": (3, 1), "ac": (3, 2800), "tran": (4, 299000)},
        model=MODEL,
        options=("method=gear maxord=2 reltol=1e-5 abstol=1e-16 vntol=1e-9 itl4=250",),
        timeout=180)
    t = result["tran"][:, 0]
    if not np.isclose(t[-1], STOP, atol=1e-12, rtol=0):
        raise ValueError(f"Incomplete transient for {name}")
    if np.max(np.diff(t)) > MAX_STEP * 1.00001:
        raise ValueError(f"Maximum transient timestep exceeded for {name}")
    if np.max(abs(result["tran"][:, 1] - vin_at(t))) > 1e-8:
        raise ValueError(f"Unexpected sawtooth stimulus for {name}")
    f, h = complex_data(result["ac"])
    return {"name": name, "cf_pF": cf_pF, "cp_pF": cp_pF, "raw": result,
            "t": t, "vin": result["tran"][:, 1], "v": result["tran"][:, 2],
            "f": f, "h": h[:, 0], "offset": float(result["op"][0, 1])}


def interpolate_root(t, residual):
    """Last crossing into the full-scale 1% error band, after reset end."""
    bad = np.flatnonzero(residual > 0)
    if not len(bad):
        return float(t[0])
    i = bad[-1]
    if i + 1 >= len(t):
        raise ValueError("Waveform did not settle into the 1% band before next reset")
    return float(t[i] - residual[i] * (t[i + 1] - t[i]) /
                 (residual[i + 1] - residual[i]))


def transient_metrics(t, wave, offset=0.0, gain=K):
    # Both complete steady-state ramp intervals are included in the lag estimate.
    dynamic_lags, raw_lags, slopes = [], [], []
    for start in (PERIOD, 2 * PERIOD):
        ts = np.linspace(start + 0.05, start + 0.15, 2001)
        vs = np.interp(ts, t, wave)
        vi = vin_at(ts)
        slopes.append(float(np.polyfit(ts - start, vs, 1)[0]))
        dynamic_lags.append(float(np.mean(vs - (offset - gain * vi)) / (gain * SLOPE)))
        raw_lags.append(float(np.mean(vs + K * vi) / (K * SLOPE)))

    # Refine a sampled extremum with a local quadratic. Adaptive SPICE output
    # resolves the very brief negative peak just after the beginning of reset.
    def extremum(left, right, maximum):
        indexes = np.flatnonzero((t >= left) & (t <= right))
        local = np.argmax(wave[indexes]) if maximum else np.argmin(wave[indexes])
        i = indexes[local]
        if 0 < i < len(t) - 1:
            x = t[i - 1:i + 2] - t[i]
            p = np.polyfit(x, wave[i - 1:i + 2], 2)
            delta = -p[1] / (2 * p[0])
            if x[0] <= delta <= x[-1] and left <= t[i] + delta <= right:
                return float(t[i] + delta), float(np.polyval(p, delta))
        return float(t[i]), float(wave[i])

    minimum_t, minimum_v = extremum(EDGE_START, EDGE_END + 1e-3, False)
    turn_t, turn_v = extremum(EDGE_END, EDGE_END + 0.020, True)
    ts = np.linspace(EDGE_END, EDGE_END + RISE - 1e-9, 100001)
    residual = np.abs(np.interp(ts, t, wave) + K * vin_at(ts)) - ERROR_BAND
    settle_t = interpolate_root(ts, residual)
    a = np.linspace(PERIOD + 0.02, 2 * PERIOD - 1e-6, 2000)
    steady_difference = np.interp(a + PERIOD, t, wave) - np.interp(a, t, wave)
    return {
        "ramp_dynamic_lag_ms": float(1000 * np.mean(dynamic_lags)),
        "ramp_dynamic_lag_each_cycle_ms": [1000 * v for v in dynamic_lags],
        "ramp_raw_horizontal_shift_vs_ideal_ms": float(1000 * np.mean(raw_lags)),
        "ramp_fitted_output_slope_V_per_s": float(np.mean(slopes)),
        "pre_reset_output_V": float(np.interp(EDGE_START, t, wave)),
        "negative_peak_delay_from_reset_start_ms": 1000 * (minimum_t - EDGE_START),
        "negative_peak_output_V": minimum_v,
        "post_reset_valley_abs_output_time_ms": 1000 * (turn_t - EDGE_END),
        "post_reset_valley_residual_output_mV": 1000 * turn_v,
        "post_reset_valley_abs_output_mV": 1000 * abs(turn_v),
        "return_to_1pct_full_scale_error_band_ms": 1000 * (settle_t - EDGE_END),
        "return_to_1pct_from_reset_start_ms": 1000 * (settle_t - EDGE_START),
        "steady_cycle_2_vs_3_max_difference_uV": float(1e6 * np.max(abs(steady_difference))),
    }


def theory_metrics(cf_pF, cp_pF):
    tau, zero = RF * cf_pF * 1e-12, RIN * cp_pF * 1e-12
    # Dense sampling here evaluates an analytic expression, not a substitute
    # for the independently generated ngspice waveforms used in all plots.
    ts = np.unique(np.r_[np.linspace(PERIOD, STOP, 160001),
                         np.linspace(EDGE_START, EDGE_END + 1e-5, 2001)])
    v = exact_first_order(ts, cf_pF, cp_pF)
    values = transient_metrics(ts, v)
    fn = lambda t: float(exact_first_order(t, cf_pF, cp_pF))
    top = minimize_scalar(lambda t: -fn(EDGE_END + t), bounds=(0, .02),
                          method="bounded", options={"xatol": 1e-13})
    root = brentq(lambda t: abs(fn(EDGE_END + t) + K * vin_at(EDGE_END + t)) - ERROR_BAND,
                  0, float(top.x), xtol=1e-14)
    values.update({
        "tau_ms": 1000 * tau,
        "input_resistor_zero_time_constant_ms": 1000 * zero,
        "ramp_dynamic_lag_ms": 1000 * (tau - zero),
        "ramp_raw_horizontal_shift_vs_ideal_ms": 1000 * (tau - zero),
        "bandwidth_3dB_Hz": float(1 / (2 * np.pi * np.sqrt(tau**2 - 2 * zero**2))),
        "phase_45deg_frequency_Hz": float(2 / (2 * np.pi *
            ((tau - zero) + np.sqrt((tau - zero)**2 - 4 * tau * zero)))) if zero else
            float(1 / (2 * np.pi * tau)),
        "post_reset_valley_abs_output_time_ms": float(top.x * 1000),
        "post_reset_valley_residual_output_mV": fn(EDGE_END + top.x) * 1000,
        "post_reset_valley_abs_output_mV": abs(fn(EDGE_END + top.x)) * 1000,
        "return_to_1pct_full_scale_error_band_ms": root * 1000,
        "ideal_step_1pct_settling_ms": float(1000 * tau * np.log(100)),
    })
    return values


def analyze(case):
    f, h = case["f"], case["h"]
    dc_gain = float(abs(h[0]))
    normalized_db = 20 * np.log10(abs(h) / dc_gain)
    phase = np.rad2deg(np.unwrap(np.angle(-h)))
    bw = crossings(f, normalized_db, -10 * np.log10(2), descending=True)[0]
    f45 = crossings(f, phase, -45, descending=True)[0]
    cf, cp = case["cf_pF"], case["cp_pF"]
    tau, zero = RF * cf * 1e-12, RIN * cp * 1e-12
    theory = theory_metrics(cf, cp)
    measured = transient_metrics(case["t"], case["v"], case["offset"], dc_gain)
    ac_points = []
    for target in FREQUENCIES:
        amplitude = float(logat(f, abs(h) / dc_gain, target))
        angle = float(logat(f, phase, target))
        exact = (1 + 2j * np.pi * target * zero) / (1 + 2j * np.pi * target * tau)
        theory_amp, theory_phase = float(abs(exact)), float(np.angle(exact, deg=True))
        ac_points.append({
            "frequency_Hz": target,
            "phase_excluding_inversion_deg": angle, "phase_lag_deg": -angle,
            "amplitude_ratio_to_measured_low_frequency_gain": amplitude,
            "amplitude_attenuation_dB": float(-20 * np.log10(amplitude)),
            "amplitude_loss_percent": 100 * (1 - amplitude),
            "gain_magnitude_V_per_V": amplitude * dc_gain,
            "amplitude_ratio_to_ideal_0p5": amplitude * dc_gain / K,
            "first_order_phase_excluding_inversion_deg": theory_phase,
            "first_order_amplitude_ratio": theory_amp,
            "phase_error_deg": angle - theory_phase,
            "amplitude_ratio_relative_error_percent": 100 * (amplitude / theory_amp - 1),
        })
    corrections = (case["v"] - case["offset"]) * K / dc_gain
    take = case["t"] >= PERIOD
    reference = exact_first_order(case["t"][take], cf, cp)
    errors = {key: {"simulation_minus_first_order": float(measured[key] - theory[key]),
                    "relative_error_percent": float(100 * (measured[key] / theory[key] - 1))}
              for key in ("ramp_dynamic_lag_ms", "pre_reset_output_V",
                          "post_reset_valley_abs_output_time_ms",
                          "post_reset_valley_residual_output_mV",
                          "return_to_1pct_full_scale_error_band_ms")}
    errors["bandwidth_3dB_Hz"] = {
        "simulation_minus_first_order": float(bw - theory["bandwidth_3dB_Hz"]),
        "relative_error_percent": float(100 * (bw / theory["bandwidth_3dB_Hz"] - 1))}
    errors["steady_transient_raw_vs_first_order_RMS_mV"] = float(
        1000 * np.sqrt(np.mean((case["v"][take] - reference)**2)))
    errors["steady_transient_static_calibrated_vs_first_order_RMS_mV"] = float(
        1000 * np.sqrt(np.mean((corrections[take] - reference)**2)))
    case.update({"dc_gain": dc_gain, "phase": phase, "corrected": corrections})
    return {
        "C8_pF": cf, "Rin_parallel_parasitic_pF": cp,
        "operating_point_output_offset_mV": 1000 * case["offset"],
        "low_frequency_gain_magnitude_V_per_V": dc_gain,
        "bandwidth_3dB_Hz": float(bw), "phase_45deg_frequency_Hz": float(f45),
        "ac": ac_points, "transient": measured, "first_order_analytic": theory,
        "simulation_vs_first_order_errors": errors,
    }


def plot_figure(cases, metrics):
    os.environ.setdefault("MPLCONFIGDIR", str(QA / "matplotlib_cache"))
    import matplotlib as mpl
    mpl.use("Agg")
    from matplotlib import pyplot as plt
    font = register()
    mpl.rcParams.update({"font.size": 10.5, "axes.unicode_minus": True,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "axes.grid": True, "grid.alpha": .17, "axes.axisbelow": True,
                         "savefig.dpi": 300, "lines.linewidth": 1.8})
    # Treat missing CJK glyphs as a hard error rather than hiding warnings.
    with warnings.catch_warnings(record=True) as caught:
        warnings.filterwarnings("error", message=r"Glyph .* missing from font")
        fig, axes = plt.subplots(2, 2, figsize=(16, 11.4))
        fig.subplots_adjust(left=.075, right=.93, bottom=.145, top=.875,
                            wspace=.26, hspace=.38)
        fig.suptitle("PreAmp 实板对照｜5 Hz 锯齿波 · 100 MΩ 反馈 · OPA627AU", fontsize=19,
                     fontweight="bold", y=.969)
        fig.text(.5, .931, "真实 ngspice 宏模型｜输入 0–3.3 V 经 200 MΩ｜100 μs 回扫｜分析第 2–3 周期",
                 ha="center", fontsize=11.5, color="#4b5563")
        blue, red, green, orange, gray = "#1565c0", "#c43e38", "#14815c", "#ce8600", "#525866"
        c15, c5, cp = cases
        m15, m5, mp = (metrics[c["name"]] for c in cases)

        def wave(ax, c, x, label, color, style="-", corrected=False):
            y = np.interp(x, c["t"], c["corrected"] if corrected else c["v"])
            return ax.plot((x - PERIOD) * 1000, y, style, color=color, label=label)[0]

        # (a) Full-scale overview, terminal output on left and generator on right.
        ax = axes[0, 0]
        ts = np.linspace(PERIOD, STOP, 30001)
        h15 = wave(ax, c15, ts, "Vout · 15 pF", blue)
        h5 = wave(ax, c5, ts, "Vout · 5 pF", red, "--")
        ideal, = ax.plot((ts - PERIOD) * 1000, -K * vin_at(ts), ":", color=gray,
                         label="理想 −0.5 × Vin", lw=1.5)
        ax.axhline(-FULL_SCALE, color=gray, lw=.9, alpha=.55)
        ax.text(385, -1.78, "满幅 −1.65 V", color=gray, fontsize=10, ha="right")
        ax.set(xlim=(0, 400), ylim=(-1.88, .4), xlabel="相对时间 t (ms)", ylabel="输出电压 Vout (V)",
               title="(a) 示波器全景：两个稳态周期")
        twin = ax.twinx()
        hi, = twin.plot((ts - PERIOD) * 1000, vin_at(ts), color=orange, alpha=.80,
                        label="输入 Vin", lw=1.35)
        twin.set(ylim=(-.12, 5.05), ylabel="输入电压 Vin (V)", yticks=[0, 1.1, 2.2, 3.3])
        twin.spines["right"].set_visible(True)
        twin.tick_params(axis="y", colors=orange)
        twin.yaxis.label.set_color(orange)
        twin.grid(False)
        ax.legend(handles=[hi, h15, h5, ideal], loc="lower left", bbox_to_anchor=(.0, .045),
                  ncol=2, fontsize=9, framealpha=.95)
        ax.text(.46, .81, "Vin 上升 → Vout 下降（反相）", transform=ax.transAxes,
                fontsize=10, bbox={"facecolor": "white", "alpha": .9, "edgecolor": "none"})

        # (b) Calibrate only static DC offset and load attenuation to expose tau.
        ax = axes[0, 1]
        ts = np.linspace(PERIOD + .095, PERIOD + .110, 6001)
        wave(ax, c15, ts, "15 pF（静态校正）", blue, corrected=True)
        wave(ax, c5, ts, "5 pF（静态校正）", red, "--", corrected=True)
        ax.plot((ts - PERIOD) * 1000, -K * vin_at(ts), ":", color=gray, label="理想 −0.5 × Vin")
        for c, m, location, color in ((c15, m15, 100.0, blue), (c5, m5, 105.5, red)):
            delay = m["transient"]["ramp_dynamic_lag_ms"]
            y = -K * SLOPE * location / 1000
            ax.annotate("", xy=(location + delay, y), xytext=(location, y),
                        arrowprops={"arrowstyle": "<->", "color": color, "lw": 1.7,
                                    "shrinkA": 0, "shrinkB": 0})
            ax.plot([location, location + delay], [y, y], "|", color=color, ms=10)
            ax.text(location + delay / 2, y + .012,
                    f'{c["cf_pF"]:g} pF：≈ {delay:.2f} ms', ha="center", color=color,
                    fontsize=10.5, fontweight="bold")
        ax.set(xlim=(95, 110), ylim=(-.915, -.758), xlabel="相对时间 t (ms)",
               ylabel="校正后的输出电压 (V)", title="(b) 斜坡中段：水平双向箭头显示动态滞后")
        ax.legend(loc="upper right", fontsize=9)
        ax.text(.02, .03, "本面板扣除 DC 零点与静态负载增益误差", transform=ax.transAxes,
                fontsize=9, color=gray)

        # (c) The magnitude valley is a signed-voltage maximum for inverted Vout.
        ax = axes[1, 0]
        ts = np.linspace(EDGE_END - .002, EDGE_END + .020, 18001)
        for c, color, style, label in ((c15, blue, "-", "15 pF"), (c5, red, "--", "5 pF"),
                                      (cp, green, "-.", "15 pF + Rin 并联 0.5 pF")):
            ax.plot((ts - EDGE_END) * 1000, np.interp(ts, c["t"], c["v"]), style,
                    color=color, label=label)
        ax.plot((ts - EDGE_END) * 1000, -K * vin_at(ts), ":", color=gray, label="理想 −0.5 × Vin")
        ax.axvspan(-FALL * 1000, 0, color=orange, alpha=.20)
        tx = m15["transient"]
        turn, residual = tx["post_reset_valley_abs_output_time_ms"], tx["post_reset_valley_residual_output_mV"]
        ax.plot(turn, residual / 1000, "o", color=blue, ms=5)
        ax.annotate(f"15 pF：|Vout| 圆角谷底\n{turn:.2f} ms，Vout = {residual:.1f} mV",
                    xy=(turn, residual / 1000), xytext=(6.5, -.64), fontsize=9.7, color=blue,
                    arrowprops={"arrowstyle": "->", "color": blue},
                    bbox={"facecolor": "white", "edgecolor": "none", "alpha": .88})
        settle = tx["return_to_1pct_full_scale_error_band_ms"]
        ax.annotate("", xy=(turn, -.91), xytext=(0, -.91),
                    arrowprops={"arrowstyle": "<->", "color": blue, "lw": 1.2})
        ax.text(turn / 2, -.87, f"恢复拐点约 {turn:.1f} ms", ha="center", color=blue, fontsize=9.5)
        ax.text(.98, .09, f"15 pF 进入 ±16.5 mV 误差带：{settle:.2f} ms\n"
                f"理想阶跃 1% 时间：{m15['first_order_analytic']['ideal_step_1pct_settling_ms']:.2f} ms",
                transform=ax.transAxes, ha="right", va="bottom", fontsize=9.3, color=gray)
        feed = metrics[cp["name"]]["parasitic_feedthrough_comparison"]
        ax.annotate(f"100 μs 回扫期间电容直通\n相对无寄生约 +{feed['extra_output_at_reset_end_mV']:.0f} mV",
                    xy=(.03, np.interp(EDGE_END, cp["t"], cp["v"])), xytext=(4.0, -1.43),
                    color=green, fontsize=9.3, arrowprops={"arrowstyle": "->", "color": green})
        ax.set(xlim=(-2, 20), ylim=(-1.83, .10), xlabel="相对回扫结束的时间 (ms)",
               ylabel="输出电压 Vout (V)", title="(c) 100 μs 回扫与恢复：原始端口电压")
        ax.legend(loc="lower right", bbox_to_anchor=(1, .33), fontsize=8.8, ncol=2)

        # (d) Remove inversion by plotting arg(-Vout/Vin), not raw arg(H).
        ax = axes[1, 1]
        for c, m, color, style in ((c15, m15, blue, "-"), (c5, m5, red, "--")):
            take = (c["f"] >= 1) & (c["f"] <= 1000)
            ax.semilogx(c["f"][take], c["phase"][take], style, color=color,
                        label=f"{c['cf_pF']:g} pF")
            fc = m["bandwidth_3dB_Hz"]
            ph = float(logat(c["f"], c["phase"], fc))
            ax.plot(fc, ph, "o", color=color, ms=5)
            ax.vlines(fc, -90, ph, color=color, lw=.9, alpha=.5, ls=":")
            ax.annotate(f"{fc:.2f} Hz\n−3 dB ≈ −45°", xy=(fc, ph),
                        xytext=(fc * (.58 if c is c15 else 1.48), -65 if c is c15 else -33),
                        ha="center", fontsize=9.4, color=color,
                        arrowprops={"arrowstyle": "->", "color": color})
            for hz, dy in ((5, -18 if c is c15 else 10), (50, -14 if c is c15 else 6)):
                ph = float(logat(c["f"], c["phase"], hz))
                ax.plot(hz, ph, "o", color=color, ms=4)
                ax.annotate(f"{hz:g} Hz：{ph:.2f}°", (hz, ph), xytext=(8, dy),
                            textcoords="offset points", fontsize=8.9, color=color)
        ax.axhline(-45, color=gray, lw=.9, ls=":", alpha=.65)
        ax.set(xlim=(1, 1000), ylim=(-92, 10), yticks=[0, -15, -30, -45, -60, -75, -90],
               xlabel="频率 f (Hz，对数坐标)", ylabel="剔除 180° 反相后的相位 (°)",
               title="(d) AC 相频：15 pF 与原 BOM 5 pF")
        ax.legend(loc="lower left", fontsize=9)
        fig.text(.075, .092, "电路：±15 V，C1–C6 去耦；R3 = 100 MΩ，R2 = 220 Ω，Cpar = 10 pF；"
                 "输出负载 = 1 MΩ ∥ 20 pF（示波器 10× 探头）。", fontsize=10, color="#374151")
        fig.text(.075, .067, "误差带以理想瞬时输出 −0.5 Vin 为中心，宽度为满幅 1%（±16.5 mV）；"
                 "回扫时间以 100 μs 下降沿结束为零点。", fontsize=10, color="#374151")
        fig.text(.075, .042, "反相输出的 |Vout| 谷底对应负电压曲线的局部最高点；"
                 "(a)(c) 为原始波形，(b) 仅作静态校正以显示 RC 动态滞后。", fontsize=10, color="#374151")
        fig.savefig(FIGURE_PATH, dpi=300, facecolor="white")
        plt.close(fig)
        warning_text = [str(w.message) for w in caught]
    return {"font_source": font, "warnings": warning_text, "missing_glyph_warnings": 0}


def main():
    QA.mkdir(parents=True, exist_ok=True)
    FIGURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    print(f"ngspice: {NGSPICE_BIN}", flush=True)
    cases, metrics = [], {}
    for name, cf, cp in CASES:
        print(f"Running {name}: C8={cf:g} pF, Rin parallel Cp={cp:g} pF ...", flush=True)
        case = simulate(name, cf, cp)
        result = analyze(case)
        cases.append(case)
        metrics[name] = result
        np.savez_compressed(QA / f"{name}_vectors.npz", **case["raw"])
        print(f"  BW={result['bandwidth_3dB_Hz']:.4f} Hz; "
              f"dynamic lag={result['transient']['ramp_dynamic_lag_ms']:.5f} ms", flush=True)

    base, parasitic = cases[0], cases[2]
    grid = np.unique(np.r_[np.linspace(EDGE_START, EDGE_END + .005, 10001), EDGE_END])
    delta = np.interp(grid, parasitic["t"], parasitic["v"]) - np.interp(grid, base["t"], base["v"])
    metrics[parasitic["name"]]["parasitic_feedthrough_comparison"] = {
        "reference_case": base["name"],
        "extra_output_at_reset_end_mV": float(1000 * (np.interp(EDGE_END, parasitic["t"], parasitic["v"]) -
                                                       np.interp(EDGE_END, base["t"], base["v"]))),
        "peak_positive_difference_in_reset_plus_5ms_mV": float(1000 * np.max(delta)),
        "instantaneous_reset_capacitive_divider_estimate_mV": VIN_MAX * .5 / 15 * 1000,
    }
    plot_qa = plot_figure(cases, metrics)
    from PIL import Image
    with Image.open(FIGURE_PATH) as png:
        png.verify()
    with Image.open(FIGURE_PATH) as png:
        size, dpi = list(png.size), list(png.info["dpi"])
    if min(size) < 3000 or not np.allclose(dpi, 300, atol=.02):
        raise ValueError(f"Unexpected figure size or DPI: {size}, {dpi}")
    for result in metrics.values():
        if result["transient"]["steady_cycle_2_vs_3_max_difference_uV"] > 5:
            raise ValueError("Cycles 2--3 did not agree within 5 uV")
    payload = {
        "method": "real ngspice transient and AC using existing PreAmp and TI OPA627 macro-model",
        "python_executable": sys.executable, "ngspice_executable": str(NGSPICE_BIN),
        "model_path": str(MODELS / "ngspice" / MODEL),
        "model_sha256": hashlib.sha256((MODELS / "ngspice" / MODEL).read_bytes()).hexdigest(),
        "topology": {"opamp": "U2 OPA627AU (OPA627.LIB macro-model)", "supply_V": [15, -15],
                     "decoupling": "C1-C6 from phase2_tia.circuit / circuit_truth.json",
                     "R3_ohm": RF, "R2_ohm": RISO, "Cpar_pF": 10,
                     "probe_load": {"R_ohm": 1e6, "C_pF": 20, "description": "10x oscilloscope probe"},
                     "Rin_ohm": RIN, "output_node": "pa_link, after R2",
                     "feedback_node": "n_output, before R2"},
        "stimulus": {"frequency_Hz": 5, "period_ms": 200, "rise_ms": 199.9,
                     "reset_fall_us": 100, "voltage_range_V": [0, 3.3],
                     "resistive_input_current_range_nA": [0, 16.5],
                     "ideal_output_expression": "-0.5 * Vin", "ideal_output_full_scale_V": -FULL_SCALE},
        "analysis": {"transient_simulation_ms": [0, 600], "steady_analysis_ms": [200, 600],
                     "maximum_timestep_us": MAX_STEP * 1e6, "ac_sweep_Hz": [.01, 1e5],
                     "ac_points_per_decade": 400, "ramp_fit_local_ms_each_cycle": [50, 150],
                     "plotted_ramp_window_ms": [95, 110], "reset_end_absolute_ms": 400,
                     "phase_convention": "arg(-Vout/Vin); negative values mean lag; phase_lag_deg is positive",
                     "AC_attenuation_reference": "measured low-frequency gain at 0.01 Hz; ideal-0.5 ratio also saved",
                     "bandwidth_reference": "measured 0.01 Hz gain minus 10*log10(2) dB",
                     "ramp_dynamic_lag_definition": "mean[Vout - (DC_offset - measured_DC_gain*Vin)]/(measured_DC_gain*dVin/dt)",
                     "valley_definition": "local minimum of |Vout| after reset, i.e. local maximum of the signed negative output; negative edge peak saved separately",
                     "settling_definition": "last entry into |Vout - (-0.5*Vin)| <= 16.5 mV after reset end; remains inside until 1 ns before the next reset starts",
                     "error_band_mV": ERROR_BAND * 1000,
                     "first_order_transfer": "-0.5*(1+s*Rin*Cp)/(1+s*Rf*C8)",
                     "first_order_assumptions": "ideal opamp, no probe attenuation, exact finite-slope PWL forcing; no fitted time constants",
                     "raw_vector_location": str(QA),
                     "decks": str(PROJECT / "netlists/sawtooth_15pf"),
                     "ngspice_logs": str(VALIDATION / "phase2/sawtooth_15pf")},
        "cases": metrics,
        "validation": {**plot_qa, "PNG_pixels": size, "PNG_dpi": dpi,
                       "all_simulation_vectors_finite": True, "all_transients_reach_600ms": True,
                       "cycles_2_and_3_agree_within_uV": 5},
        "figure": str(FIGURE_PATH),
    }
    METRICS_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    json.loads(METRICS_PATH.read_text())
    (QA / "plot_validation.json").write_text(json.dumps(payload["validation"], indent=2, ensure_ascii=False) + "\n")
    print(f"JSON: {METRICS_PATH}\nPNG:  {FIGURE_PATH}\nPNG: {size}, {dpi} dpi; font warnings: {plot_qa['warnings']}", flush=True)


if __name__ == "__main__":
    main()
