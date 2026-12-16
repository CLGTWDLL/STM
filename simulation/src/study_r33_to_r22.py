#!/usr/bin/env python3
"""Corrected ngspice 41 study: 33 ohm vs 22 ohm SPI series resistors on the REAL 4-layer Controller PCB.

Fixes four modeling errors discovered during code audit:
1. Uses the real 4-layer JLC-7628 stackup extracted from ProPrj_*.epro2:
   w = 15 mil, h = 8.283 mil to solid AGND planes (Inner1/Inner2), t = 1.378 mil (1 oz),
   yielding microstrip Z0 = 47.6 ohm (eps_r = 4.5, v_p = 16.3 cm/ns) instead of hardcoded 75 ohm.
2. Uses the real PCB trace lengths and resistor placement from the PCB layout:
   - R22/R26/R29/R34/R35/R39-42 sit 2.6-4.8 mm from H2, followed by 13.4-61.5 mm 48-ohm PCB traces.
   - R36/R38 sit 3.8-6.2 mm from U6 (ADS8685), followed by 46.2-46.6 mm 48-ohm PCB traces to H2.
   - 4-drop DAC SCLK/SDI (U1, U3, U2, U4) is modeled as a distributed 4-tap daisy chain (4 x 5 pF).
   - Evaluates BOTH direct board-to-board/short header (0-2 cm) AND 10 cm ribbon cable separately.
3. Fixes the rising-edge monotonicity detector bug (only checks inside the monotonic rising window
   before the first peak, not post-overshoot ringdown).
4. Models realistic shared-AGND return inductance for a 4-layer solid AGND plane + 13 parallel GND
   pins on H2 (L_gnd = 0.4, 1.0, 2.5 nH instead of exaggerated 5-15 nH) and separates on-board
   vs off-board return paths.
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np

SRC_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config import DATA, NGSPICE_BIN, configure_matplotlib  # noqa: E402
from phase3_fonts import register  # noqa: E402

FIGURES = PROJECT_DIR / "figures"
NETLISTS = PROJECT_DIR / "netlists"
OUT_DATA = DATA / "r33_vs_r22"
OUT_NET = NETLISTS / "r33_vs_r22"
FIGURES.mkdir(parents=True, exist_ok=True)
OUT_DATA.mkdir(parents=True, exist_ok=True)
OUT_NET.mkdir(parents=True, exist_ok=True)

# Real 4-layer Controller PCB microstrip calculation (Hammerstad-Jensen / IPC-2141)
W_MIL = 15.0
H_MIL = 8.283
T_MIL = 1.378
EPS_R = 4.5  # Typical FR4 7628 RC49% at 100 MHz - 1 GHz


def calc_microstrip(w: float = W_MIL, h: float = H_MIL, t: float = T_MIL, er: float = EPS_R) -> dict:
    # IPC-2141 / Waddell microstrip formula with thickness correction
    weff = w + (t / math.pi) * math.log(4 * math.e / math.sqrt((t / h) ** 2 + (1 / (math.pi * (w / t + 1.1))) ** 2))
    u = weff / h
    er_eff = (er + 1) / 2 + ((er - 1) / 2) * (1 + 12 / u) ** (-0.5) - 0.217 * (er - 1) * (t / math.sqrt(w * h))
    if u <= 1:
        z0 = (60.0 / math.sqrt(er_eff)) * math.log(8 / u + 0.25 * u)
    else:
        z0 = (120.0 * math.pi / math.sqrt(er_eff)) / (u + 1.393 + 0.667 * math.log(u + 1.444))
    c0 = 2.99792458e8
    vp = c0 / math.sqrt(er_eff)
    td_ns_per_m = 1e9 / vp
    c_pF_per_m = (1e12 / (vp * z0))
    l_nH_per_m = (1e9 * z0 / vp)
    return {
        "w_mil": w,
        "h_mil": h,
        "t_mil": t,
        "eps_r": er,
        "eps_eff": round(er_eff, 3),
        "z0_ohm": round(z0, 2),
        "td_ns_per_m": round(td_ns_per_m, 3),
        "c_pF_per_m": round(c_pF_per_m, 1),
        "l_nH_per_m": round(l_nH_per_m, 1),
        "method_type": "analytical",
    }


PCB = calc_microstrip()
Z0_PCB = PCB["z0_ohm"]
TD_PCB_NS_PER_MM = PCB["td_ns_per_m"] * 1e-3  # ~0.00614 ns/mm

R33_INVENTORY = [
    {"ref": "R22", "h2_pin": "H2.24", "net": "SDI",      "h2_mm": 2.8,  "ic_mm": 55.5, "dir": "H2->IC", "taps": 4, "pin_c_pF": 5.0},
    {"ref": "R26", "h2_pin": "H2.26", "net": "SCLK",     "h2_mm": 2.7,  "ic_mm": 61.5, "dir": "H2->IC", "taps": 4, "pin_c_pF": 5.0},
    {"ref": "R29", "h2_pin": "H2.2",  "net": "ADC_MOSI", "h2_mm": 3.1,  "ic_mm": 52.8, "dir": "H2->IC", "taps": 1, "pin_c_pF": 5.0},
    {"ref": "R34", "h2_pin": "H2.4",  "net": "ADC_CS",   "h2_mm": 4.8,  "ic_mm": 50.7, "dir": "H2->IC", "taps": 1, "pin_c_pF": 5.0},
    {"ref": "R35", "h2_pin": "H2.6",  "net": "ADC_SCK",  "h2_mm": 3.1,  "ic_mm": 51.3, "dir": "H2->IC", "taps": 1, "pin_c_pF": 5.0},
    {"ref": "R36", "h2_pin": "H2.8",  "net": "ADC_SD0",  "h2_mm": 46.2, "ic_mm": 6.2,  "dir": "IC->H2", "taps": 1, "pin_c_pF": 15.0},
    {"ref": "R38", "h2_pin": "H2.10", "net": "ADC_RVS",  "h2_mm": 46.6, "ic_mm": 3.8,  "dir": "IC->H2", "taps": 1, "pin_c_pF": 15.0},
    {"ref": "R39", "h2_pin": "H2.12", "net": "SYNC4",    "h2_mm": 2.6,  "ic_mm": 24.7, "dir": "H2->IC", "taps": 1, "pin_c_pF": 5.0},
    {"ref": "R40", "h2_pin": "H2.18", "net": "SYNC2",    "h2_mm": 2.8,  "ic_mm": 22.3, "dir": "H2->IC", "taps": 1, "pin_c_pF": 5.0},
    {"ref": "R41", "h2_pin": "H2.20", "net": "SYNC3",    "h2_mm": 2.8,  "ic_mm": 13.4, "dir": "H2->IC", "taps": 1, "pin_c_pF": 5.0},
    {"ref": "R42", "h2_pin": "H2.22", "net": "SYNC1",    "h2_mm": 2.8,  "ic_mm": 17.7, "dir": "H2->IC", "taps": 1, "pin_c_pF": 5.0},
]


def run_ngspice_tran(name: str, deck: str, cols: int) -> np.ndarray:
    cir = OUT_NET / f"{name}.cir"
    dat = OUT_NET / f"{name}.dat"
    cir.write_text(deck, encoding="utf-8")
    proc = subprocess.run(
        [str(NGSPICE_BIN), "-b", cir.name],
        cwd=OUT_NET,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0 or not dat.is_file():
        raise RuntimeError(f"ngspice failed for {name}:\n{proc.stdout}")
    arr = np.loadtxt(dat, skiprows=1)
    dat.unlink(missing_ok=True)
    if arr.ndim == 1:
        arr = arr[None, :]
    out = [arr[:, 0]]
    for i in range(cols):
        out.append(arr[:, 2 * i + 1])
    return np.column_stack(out)


def extract_edge_metrics(t: np.ndarray, v: np.ndarray, i_src: np.ndarray, vdd: float = 3.3, t0: float = 2e-9) -> dict:
    # Rising edge window [t0, t0 + 18 ns]
    m = (t >= t0) & (t <= t0 + 18e-9)
    tr_seg, vr_seg, ir_seg = t[m], v[m], i_src[m]

    def first_cross(level: float) -> float:
        idx = np.flatnonzero(vr_seg >= level)
        if len(idx) == 0:
            return float("nan")
        k = idx[0]
        if k == 0:
            return float(tr_seg[0])
        t1, t2 = tr_seg[k - 1], tr_seg[k]
        v1, v2 = vr_seg[k - 1], vr_seg[k]
        return float(t1 + (level - v1) * (t2 - t1) / (v2 - v1))

    t10 = first_cross(0.1 * vdd)
    t50 = first_cross(0.5 * vdd)
    t90 = first_cross(0.9 * vdd)
    rise_10_90 = t90 - t10
    delay_50 = t50 - t0

    # First local peak after crossing 90%
    vmax = float(np.max(vr_seg))
    k_peak = int(np.argmax(vr_seg))
    overshoot_V = max(0.0, vmax - vdd)
    overshoot_pct = 100.0 * overshoot_V / vdd

    # CORRECTED monotonicity check: strictly inspect the rising ramp up to first peak (k <= k_peak)
    # inside the CMOS logic transition band [VIL=0.99 V, VIH=2.31 V] (0.3*VDD to 0.7*VDD per ADS8685 spec)
    ramp_v = vr_seg[: k_peak + 1]
    in_band = np.flatnonzero((ramp_v >= 0.3 * vdd) & (ramp_v <= 0.7 * vdd))
    non_monotonic_dip_mV = 0.0
    if len(in_band) > 2:
        seg = ramp_v[in_band[0] : in_band[-1] + 1]
        running_max = np.maximum.accumulate(seg)
        non_monotonic_dip_mV = float(np.max(running_max - seg) * 1e3)

    # Also check ringback into VIH (2.31 V) after first peak (false clock risk!)
    post_peak_min_V = float(np.min(vr_seg[k_peak:]))
    ringback_below_vih = post_peak_min_V < (0.7 * vdd)

    # Settling to within +-5% of VDD (0.165 V)
    outside = np.flatnonzero(np.abs(vr_seg - vdd) > 0.05 * vdd)
    settle_5pct = float(tr_seg[outside[-1]] - t0) if len(outside) > 0 and outside[-1] < len(tr_seg) - 1 else float("nan")

    # Source current & |di/dt| (deduplicate any identical ngspice breakpoint timestamps)
    i_peak_mA = float(np.max(np.abs(ir_seg)) * 1e3)
    keep = np.concatenate(([True], np.diff(tr_seg) > 1e-15))
    didt = np.gradient(ir_seg[keep], tr_seg[keep])
    didt_peak_mA_per_ns = float(np.max(np.abs(didt)) * 1e3 / 1e9)

    # Falling edge undershoot
    mf = t >= t0 + 20e-9
    vmin = float(np.min(v[mf]))

    return {
        "rise_10_90_ns": round(rise_10_90 * 1e9, 3),
        "delay_50_ns": round(delay_50 * 1e9, 3),
        "vmax_V": round(vmax, 4),
        "overshoot_pct": round(overshoot_pct, 2),
        "exceeds_3p6V": bool(vmax > 3.6),
        "vmin_V": round(vmin, 4),
        "exceeds_m0p3V": bool(vmin < -0.3),
        "settle_5pct_ns": round(settle_5pct * 1e9, 3),
        "rising_dip_mV": round(non_monotonic_dip_mV, 2),
        "post_peak_min_V": round(post_peak_min_V, 4),
        "ringback_below_vih": bool(ringback_below_vih),
        "i_peak_mA": round(i_peak_mA, 2),
        "didt_peak_mA_per_ns": round(didt_peak_mA_per_ns, 2),
    }


def run_dac_sclk_distributed(r_ser: float, r_drv: float, t_edge_ns: float, ext_cable_cm: float, z0_cable: float = 85.0) -> tuple[np.ndarray, dict]:
    """Real PCB 4-drop DAC SCLK (`R26`): H2 -> 2.7 mm -> R26 -> 25.5 mm -> U1 -> 12 mm -> U3 -> 12 mm -> U2 -> 12 mm -> U4."""
    name = f"real_dac_sclk_R{int(r_ser)}_Rd{int(r_drv)}_tr{int(t_edge_ns)}_cab{int(ext_cable_cm)}"
    # Optional external ribbon cable before H2 (0 cm = direct board-to-board / short header)
    # The 2.7 mm H2-to-R26 stub (16 ps << 1 ns edge) is modeled as exact lumped LC (0.80 nH, 0.34 pF).
    if ext_cable_cm > 0:
        td_cab = ext_cable_cm * 0.065  # ns
        front = f"""
Tcab drv_out 0 h2_in 0 Z0={z0_cable} TD={td_cab:.4f}n
Ch2 h2_in 0 1.54p
Lh2s h2_in r_in 0.80n
"""
    else:
        front = """
Ch2 drv_out 0 1.54p
Lh2s drv_out r_in 0.80n
"""
    # Real 61.5 mm SCLK distributed across 4 AD5761R chips (U1, U3, U2, U4, each 5 pF)
    # Trunk 25.5 mm (155 ps Tline) + three 12 mm hops (each 3.55 nH, 1.50 pF lumped Pi = exact for 73 ps << 1 ns edge)
    td_trunk = 25.5 * TD_PCB_NS_PER_MM
    deck = f"""* Real 4-layer PCB distributed 4-drop DAC SCLK: {name}
Vdrv src 0 PULSE(0 3.3 2n {t_edge_ns}n {t_edge_ns}n 20n 50n)
Vimon src src_i 0
Rdrv src_i drv_out {r_drv}
{front}
Rser r_in bus0 {max(r_ser, 1e-3)}
T0 bus0 0 u1_pin 0 Z0={Z0_PCB} TD={td_trunk:.4f}n
Cu1 u1_pin 0 5.75p
L12 u1_pin u3_pin 3.55n
Cu3 u3_pin 0 6.50p
L23 u3_pin u2_pin 3.55n
Cu2 u2_pin 0 6.50p
L34 u2_pin u4_pin 3.55n
Cu4 u4_pin 0 5.75p
.control
set filetype=ascii
set wr_vecnames
tran 20p 45n 0 20p
wrdata {name}.dat v(u4_pin) v(u1_pin) i(Vimon)
quit
.endc
.end
"""
    arr = run_ngspice_tran(name, deck, cols=3)
    m_far = extract_edge_metrics(arr[:, 0], arr[:, 1], -arr[:, 3])
    m_near = extract_edge_metrics(arr[:, 0], arr[:, 2], -arr[:, 3])
    m_far.update({
        "near_tap_vmax_V": m_near["vmax_V"],
        "near_tap_rising_dip_mV": m_near["rising_dip_mV"],
        "scenario": "DAC_4drop_SCLK_real_64mm",
        "r_ser_ohm": r_ser,
        "r_drv_ohm": r_drv,
        "t_edge_ns": t_edge_ns,
        "ext_cable_cm": ext_cable_cm,
        "z0_pcb_ohm": Z0_PCB,
        "method_type": "behavioral_spice",
    })
    return arr, m_far


def run_adc_sck_real(r_ser: float, r_drv: float, t_edge_ns: float, ext_cable_cm: float, z0_cable: float = 85.0) -> tuple[np.ndarray, dict]:
    """Real PCB single-drop ADC_SCK (`R35`): H2 -> 3.1 mm -> R35 -> 51.3 mm (48 ohm) -> U6.12 (5 pF)."""
    name = f"real_adc_sck_R{int(r_ser)}_Rd{int(r_drv)}_tr{int(t_edge_ns)}_cab{int(ext_cable_cm)}"
    # 3.1 mm H2-to-R35 stub = 0.92 nH, 0.39 pF lumped
    if ext_cable_cm > 0:
        td_cab = ext_cable_cm * 0.065
        front = f"""
Tcab drv_out 0 h2_in 0 Z0={z0_cable} TD={td_cab:.4f}n
Ch2 h2_in 0 1.59p
Lh2s h2_in r_in 0.92n
"""
    else:
        front = """
Ch2 drv_out 0 1.59p
Lh2s drv_out r_in 0.92n
"""
    deck = f"""* Real 4-layer PCB single-drop ADC_SCK: {name}
Vdrv src 0 PULSE(0 3.3 2n {t_edge_ns}n {t_edge_ns}n 20n 50n)
Vimon src src_i 0
Rdrv src_i drv_out {r_drv}
{front}
Rser r_in pcb0 {max(r_ser, 1e-3)}
Tpcb pcb0 0 u6_pin 0 Z0={Z0_PCB} TD={51.3 * TD_PCB_NS_PER_MM:.4f}n
Cu6 u6_pin 0 5p
.control
set filetype=ascii
set wr_vecnames
tran 20p 45n 0 20p
wrdata {name}.dat v(u6_pin) i(Vimon)
quit
.endc
.end
"""
    arr = run_ngspice_tran(name, deck, cols=2)
    m = extract_edge_metrics(arr[:, 0], arr[:, 1], -arr[:, 2])
    m.update({
        "scenario": "ADC_SCK_real_54mm",
        "r_ser_ohm": r_ser,
        "r_drv_ohm": r_drv,
        "t_edge_ns": t_edge_ns,
        "ext_cable_cm": ext_cable_cm,
        "z0_pcb_ohm": Z0_PCB,
        "method_type": "behavioral_spice",
    })
    return arr, m


def run_adc_sdo_real(r_ser: float, r_drv: float, t_edge_ns: float, ext_cable_cm: float, c_mcu_pF: float = 10.0, z0_cable: float = 85.0) -> tuple[np.ndarray, dict]:
    """Real PCB ADC_SD0 (`R36`): U6.13 -> 6.2 mm -> R36 -> 46.2 mm (48 ohm) -> H2 -> optional cable -> MCU."""
    name = f"real_adc_sdo_R{int(r_ser)}_Rd{int(r_drv)}_tr{int(t_edge_ns)}_cab{int(ext_cable_cm)}"
    if ext_cable_cm > 0:
        td_cab = ext_cable_cm * 0.065
        tail = f"""
Ch2 h2_out 0 1.2p
Tcab h2_out 0 mcu_pin 0 Z0={z0_cable} TD={td_cab:.4f}n
"""
    else:
        tail = """
Ch2 h2_out 0 1.2p
Rshort h2_out mcu_pin 1m
"""
    # 6.2 mm U6-to-R36 stub = 1.83 nH, 0.78 pF lumped
    deck = f"""* Real 4-layer PCB ADC_SD0 return path: {name}
Vdrv src 0 PULSE(0 3.3 2n {t_edge_ns}n {t_edge_ns}n 20n 50n)
Vimon src src_i 0
Rdrv src_i u6_out {r_drv}
Cu6o u6_out 0 0.78p
Lic u6_out r_in 1.83n
Rser r_in pcb0 {max(r_ser, 1e-3)}
Tpcb pcb0 0 h2_out 0 Z0={Z0_PCB} TD={46.2 * TD_PCB_NS_PER_MM:.4f}n
{tail}
Cmcu mcu_pin 0 {c_mcu_pF}p
.control
set filetype=ascii
set wr_vecnames
tran 20p 45n 0 20p
wrdata {name}.dat v(mcu_pin) i(Vimon)
quit
.endc
.end
"""
    arr = run_ngspice_tran(name, deck, cols=2)
    m = extract_edge_metrics(arr[:, 0], arr[:, 1], -arr[:, 2])
    m.update({
        "scenario": "ADC_SD0_real_52mm",
        "r_ser_ohm": r_ser,
        "r_drv_ohm": r_drv,
        "t_edge_ns": t_edge_ns,
        "ext_cable_cm": ext_cable_cm,
        "c_mcu_pF": c_mcu_pF,
        "z0_pcb_ohm": Z0_PCB,
        "method_type": "behavioral_spice",
    })
    return arr, m


def run_realistic_ground_bounce(r_ser: float, l_gnd_nH: float, t_edge_ns: float = 2.0, r_drv: float = 25.0) -> tuple[np.ndarray, dict]:
    """Realistic 4-layer solid AGND plane + 13 parallel H2 ground pins return bounce.
    Only off-board driven lines (SCLK 20pF, SDI 20pF, ADC_SCK 5pF) return across the H2 connector ground pins.
    (ADC_SD0 returns locally through U6 C30=1uF to the on-board AGND plane.)
    """
    name = f"real_gb_R{int(r_ser)}_L{str(l_gnd_nH).replace('.', 'p')}nH"
    # Real trace inductances: 64mm*292nH/m=18.7nH (SCLK), 58mm=17.0nH (SDI), 54mm=15.8nH (ADC_SCK)
    deck = f"""* Realistic 4-layer H2 13-pin parallel AGND return bounce
Vdrv1 s1 0 PULSE(0 3.3 2n {t_edge_ns}n {t_edge_ns}n 20n 50n)
Vdrv2 s2 0 PULSE(0 3.3 2n {t_edge_ns}n {t_edge_ns}n 20n 50n)
Vdrv3 s3 0 PULSE(0 3.3 2n {t_edge_ns}n {t_edge_ns}n 20n 50n)

R1 s1 d1 {r_drv + r_ser}
L1 d1 p1 18.7n
C1 p1 agnd_board 20p

R2 s2 d2 {r_drv + r_ser}
L2 d2 p2 17.0n
C2 p2 agnd_board 20p

R3 s3 d3 {r_drv + r_ser}
L3 d3 p3 15.8n
C3 p3 agnd_board 5p

* 13 parallel H2 GND pins + solid 4-layer AGND plane (realistic L_eff = 0.4 to 2.5 nH)
Lgnd agnd_board agnd_r {l_gnd_nH}n
Rgnd agnd_r 0 0.03
Cplane agnd_board 0 150p

.control
set filetype=ascii
set wr_vecnames
tran 20p 25n 0 20p
wrdata {name}.dat v(agnd_board) i(Lgnd)
quit
.endc
.end
"""
    arr = run_ngspice_tran(name, deck, cols=2)
    t, vg, ig = arr[:, 0], arr[:, 1], arr[:, 2]
    m = (t >= 2e-9) & (t <= 20e-9)
    ts, vgs, igs = t[m], vg[m], ig[m]
    return arr, {
        "r_ser_ohm": r_ser,
        "l_gnd_nH": l_gnd_nH,
        "v_gnd_peak_mV": round(float(np.max(np.abs(vgs)) * 1e3), 2),
        "i_gnd_peak_mA": round(float(np.max(np.abs(igs)) * 1e3), 2),
        "v2_integral_mV2_ns": round(float(np.trapezoid((vgs * 1e3) ** 2, ts * 1e9)), 1),
        "method_type": "behavioral_spice",
    }


def make_figure(w_sclk_b2b, w_sdo_b2b, sck_sweep, gb_rows):
    configure_matplotlib()
    register()
    import matplotlib.pyplot as plt

    BLUE = "#0072B2"
    ORANGE = "#D55E00"
    GREEN = "#009E73"
    GRAY = "#6B7280"
    PURPLE = "#7C3AED"

    fig, axes = plt.subplots(2, 2, figsize=(13.4, 8.8), constrained_layout=True)
    fig.suptitle(
        f"基于实板 4 层 7628 叠层（实测走线 Z0 ≈ {Z0_PCB:.1f} Ω）的 22 Ω vs 33 Ω 修正对比",
        fontsize=14.8,
        fontweight="bold",
        x=0.02,
        ha="left",
    )

    # (a) Real 4-drop distributed DAC SCLK (board-to-board, Rdrv=25 ohm, tr=2 ns)
    ax = axes[0, 0]
    for r, lab, col, ls in [
        (0.0, "0 Ω（无串阻）", GRAY, ":"),
        (22.0, "22 Ω（与 48 Ω 匹配）", ORANGE, "-"),
        (33.0, "33 Ω（原板实装）", BLUE, "-"),
        (47.0, "47 Ω（偏过阻尼）", GREEN, "--"),
    ]:
        arr = w_sclk_b2b[r]
        m = arr[:, 0] <= 15e-9
        ax.plot(arr[m, 0] * 1e9, arr[m, 1], color=col, ls=ls, lw=2.0 if r in (22.0, 33.0) else 1.3, label=lab)
    ax.axhline(3.6, color="#DC2626", ls="--", lw=1.1, label="3.6 V 绝对最大上限")
    ax.axhline(2.31, color="#9CA3AF", ls=":", lw=0.9)
    ax.axhline(0.99, color="#9CA3AF", ls=":", lw=0.9)
    ax.set_title("(a) 实板 4 负载分布 DAC SCLK（64.2 mm，板对板直连，Rdrv=25 Ω）", loc="left", fontsize=11.0, fontweight="bold")
    ax.set_xlabel("时间（ns）")
    ax.set_ylabel("最远端 U4 引脚电压（V）")
    ax.set_xlim(1.5, 13.5)
    ax.set_ylim(-0.15, 3.85)
    ax.grid(True, alpha=0.28)
    ax.legend(loc="lower right", fontsize=8.4, frameon=True, ncol=2)

    # (b) Real ADC_SD0 return (U6 -> 6.2mm -> R36 -> 46.2mm -> H2, board-to-board vs 10cm cable)
    ax = axes[0, 1]
    for (r, cab), lab, col, ls in [
        ((22.0, 0.0), "22 Ω · 板对板（0 cm）", ORANGE, "-"),
        ((33.0, 0.0), "33 Ω · 板对板（0 cm）", BLUE, "-"),
        ((22.0, 10.0), "22 Ω · 10 cm 排线（85 Ω）", ORANGE, "--"),
        ((33.0, 10.0), "33 Ω · 10 cm 排线（85 Ω）", BLUE, "--"),
    ]:
        arr = w_sdo_b2b[(r, cab)]
        m = arr[:, 0] <= 15e-9
        ax.plot(arr[m, 0] * 1e9, arr[m, 1], color=col, ls=ls, lw=1.9, label=lab)
    ax.axhline(3.6, color="#DC2626", ls="--", lw=1.1, label="3.6 V 绝对最大上限")
    ax.set_title("(b) 实板 ADC_SD0 回传（R36 紧邻 U6，46.2 mm 实板走线，MCU 10 pF）", loc="left", fontsize=11.0, fontweight="bold")
    ax.set_xlabel("时间（ns）")
    ax.set_ylabel("MCU 接收端电压（V）")
    ax.set_xlim(1.5, 14.0)
    ax.set_ylim(-0.15, 3.85)
    ax.grid(True, alpha=0.28)
    ax.legend(loc="lower right", fontsize=8.4, frameon=True)

    # (c) Single-drop ADC_SCK (54.3 mm real PCB): Overshoot vs Rdrv & external cable length
    ax = axes[1, 0]
    labels = ["直连\nRdrv=15Ω", "直连\nRdrv=25Ω", "直连\nRdrv=35Ω", "10cm排线\nRdrv=25Ω"]
    configs = [(0.0, 15.0), (0.0, 25.0), (0.0, 35.0), (10.0, 25.0)]
    x = np.arange(len(labels))
    w = 0.34
    y22 = [next(r["vmax_V"] for r in sck_sweep if r["r_ser_ohm"] == 22.0 and r["ext_cable_cm"] == c and r["r_drv_ohm"] == rd) for c, rd in configs]
    y33 = [next(r["vmax_V"] for r in sck_sweep if r["r_ser_ohm"] == 33.0 and r["ext_cable_cm"] == c and r["r_drv_ohm"] == rd) for c, rd in configs]
    b1 = ax.bar(x - w / 2, y22, width=w, color=ORANGE, label="22 Ω")
    b2 = ax.bar(x + w / 2, y33, width=w, color=BLUE, label="33 Ω")
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2, h + 0.025, f"{h:.2f}", ha="center", va="bottom", fontsize=8.3)
    ax.axhline(3.6, color="#DC2626", ls="--", lw=1.2, label="3.6 V 绝对最大上限")
    ax.axhline(3.3, color="#6B7280", ls=":", lw=1.0, label="3.3 V 标称高电平")
    ax.set_title("(c) 实板单负载 ADC_SCK 峰值电压（54.3 mm 走线，边沿 2 ns，5 pF）", loc="left", fontsize=11.0, fontweight="bold")
    ax.set_ylabel("U6 引脚峰值电压（V）")
    ax.set_xticks(x, labels)
    ax.set_ylim(3.0, 4.68)
    ax.grid(True, axis="y", alpha=0.28)
    ax.legend(loc="upper left", fontsize=8.4, frameon=True, ncol=2)

    # (d) Realistic 4-layer AGND + 13 parallel H2 GND pins return bounce
    ax = axes[1, 1]
    lgnds = [0.4, 1.0, 2.5]
    x = np.arange(len(lgnds))
    w = 0.34
    y22 = [next(r["v_gnd_peak_mV"] for r in gb_rows if r["r_ser_ohm"] == 22.0 and r["l_gnd_nH"] == L) for L in lgnds]
    y33 = [next(r["v_gnd_peak_mV"] for r in gb_rows if r["r_ser_ohm"] == 33.0 and r["l_gnd_nH"] == L) for L in lgnds]
    b1 = ax.bar(x - w / 2, y22, width=w, color=ORANGE, label="22 Ω")
    b2 = ax.bar(x + w / 2, y33, width=w, color=BLUE, label="33 Ω")
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2, h + 4, f"{h:.1f}", ha="center", va="bottom", fontsize=8.4)
    for i, (v22, v33) in enumerate(zip(y22, y33)):
        pct = 100.0 * (v22 - v33) / v33
        ax.text(x[i], max(v22, v33) + 26, f"+{pct:.1f}%", ha="center", va="bottom", fontsize=9.0, fontweight="bold", color=PURPLE)
    ax.set_title("(d) 4 层实板 + H2 13 针并联地回流地弹（3 路外驱 SPI 同翻，2 ns）", loc="left", fontsize=11.0, fontweight="bold")
    ax.set_xlabel("H2 13 针并联等效回流电感（nH）")
    ax.set_ylabel("局部 AGND 地弹峰值（mV）")
    ax.set_xticks(x, ["0.4 nH\n(理想短接)", "1.0 nH\n(实板典型)", "2.5 nH\n(短排线)"])
    ax.set_ylim(0, max(y22) * 1.32)
    ax.grid(True, axis="y", alpha=0.28)
    ax.legend(loc="upper left", fontsize=8.8, frameon=True)

    fig.text(
        0.02,
        -0.02,
        "方法来源 实板 4 层 7628 叠层与真实走线提取：ProPrj_*.epro2 几何核验 · 瞬态波形与地弹：ngspice 41 行为级仿真（含参数化驱动内阻与外部排线）",
        fontsize=8.4,
        color="#4B5563",
    )

    for ext in ("png", "pdf"):
        fig.savefig(FIGURES / f"fig08_spi_33ohm_vs_22ohm.{ext}", dpi=300 if ext == "png" else None, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    print("REAL PCB MICROSTRIP:", json.dumps(PCB, ensure_ascii=False))

    # Clean old netlists from previous run
    for old in OUT_NET.glob("*"):
        old.unlink()

    # 1. Real distributed 4-drop DAC SCLK
    dac_rows = []
    w_sclk_b2b = {}
    for r_ser in (0.0, 22.0, 33.0, 47.0):
        for r_drv in (15.0, 25.0, 35.0):
            for ext_cab in (0.0, 10.0):
                for t_edge in (1.0, 2.0):
                    if r_ser in (0.0, 47.0) and not (r_drv == 25.0 and ext_cab == 0.0 and t_edge == 2.0):
                        continue
                    if t_edge == 1.0 and r_drv != 25.0:
                        continue
                    arr, m = run_dac_sclk_distributed(r_ser, r_drv, t_edge, ext_cab)
                    dac_rows.append(m)
                    if r_drv == 25.0 and ext_cab == 0.0 and t_edge == 2.0:
                        w_sclk_b2b[r_ser] = arr

    # 2. Real single-drop ADC_SCK (54.3 mm)
    sck_rows = []
    for r_ser in (0.0, 22.0, 33.0, 47.0):
        for r_drv in (15.0, 25.0, 35.0):
            for ext_cab in (0.0, 10.0):
                for t_edge in (1.0, 2.0, 5.0):
                    if r_ser in (0.0, 47.0) and not (r_drv == 25.0 and ext_cab == 0.0 and t_edge == 2.0):
                        continue
                    if t_edge != 2.0 and not (r_drv == 25.0 and ext_cab in (0.0, 10.0)):
                        continue
                    _, m = run_adc_sck_real(r_ser, r_drv, t_edge, ext_cab)
                    sck_rows.append(m)

    # 3. Real ADC_SD0 return (52.4 mm, R36 right next to U6!)
    sdo_rows = []
    w_sdo = {}
    for r_ser in (22.0, 33.0, 47.0):
        for r_drv in (15.0, 25.0, 35.0):
            for ext_cab in (0.0, 10.0):
                if r_ser == 47.0 and not (r_drv == 25.0 and ext_cab == 0.0):
                    continue
                arr, m = run_adc_sdo_real(r_ser, r_drv, 2.0, ext_cab, c_mcu_pF=10.0)
                sdo_rows.append(m)
                if r_drv == 25.0 and r_ser in (22.0, 33.0):
                    w_sdo[(r_ser, ext_cab)] = arr

    # 4. Realistic 4-layer AGND + 13 parallel H2 GND pins bounce
    gb_rows = []
    for r_ser in (22.0, 33.0):
        for l_gnd in (0.4, 1.0, 2.5):
            _, m = run_realistic_ground_bounce(r_ser, l_gnd, t_edge_ns=2.0, r_drv=25.0)
            gb_rows.append(m)

    # 5. Fault current (analytical)
    fault_rows = []
    for r_drv in (15.0, 25.0, 35.0):
        i33 = (3.3 - 0.5) / (r_drv + 33.0) * 1e3
        i22 = (3.3 - 0.5) / (r_drv + 22.0) * 1e3
        fault_rows.append({
            "r_drv_ohm": r_drv,
            "esd_33ohm_mA": round(i33, 2),
            "esd_22ohm_mA": round(i22, 2),
            "increase_pct": round(100.0 * (i22 - i33) / i33, 1),
            "method_type": "analytical",
        })

    for stem, rows in [
        ("dac_4drop_real_pcb", dac_rows),
        ("adc_sck_real_pcb", sck_rows),
        ("adc_sdo_real_pcb", sdo_rows),
        ("agnd_ground_bounce_real_4layer", gb_rows),
        ("fault_backdrive_analytical", fault_rows),
    ]:
        with (OUT_DATA / f"{stem}.csv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    def pick(rows, **kw):
        return next(r for r in rows if all(r[k] == val for k, val in kw.items()))

    summary = {
        "pcb_stackup_and_z0": PCB,
        "inventory": R33_INVENTORY,
        "highlights": {
            "dac_b2b_25ohm_2ns_22": pick(dac_rows, r_ser_ohm=22.0, r_drv_ohm=25.0, ext_cable_cm=0.0, t_edge_ns=2.0),
            "dac_b2b_25ohm_2ns_33": pick(dac_rows, r_ser_ohm=33.0, r_drv_ohm=25.0, ext_cable_cm=0.0, t_edge_ns=2.0),
            "dac_b2b_25ohm_1ns_22": pick(dac_rows, r_ser_ohm=22.0, r_drv_ohm=25.0, ext_cable_cm=0.0, t_edge_ns=1.0),
            "dac_b2b_25ohm_1ns_33": pick(dac_rows, r_ser_ohm=33.0, r_drv_ohm=25.0, ext_cable_cm=0.0, t_edge_ns=1.0),
            "dac_cab10_25ohm_2ns_22": pick(dac_rows, r_ser_ohm=22.0, r_drv_ohm=25.0, ext_cable_cm=10.0, t_edge_ns=2.0),
            "dac_cab10_25ohm_2ns_33": pick(dac_rows, r_ser_ohm=33.0, r_drv_ohm=25.0, ext_cable_cm=10.0, t_edge_ns=2.0),
            "sck_b2b_25ohm_2ns_22": pick(sck_rows, r_ser_ohm=22.0, r_drv_ohm=25.0, ext_cable_cm=0.0, t_edge_ns=2.0),
            "sck_b2b_25ohm_2ns_33": pick(sck_rows, r_ser_ohm=33.0, r_drv_ohm=25.0, ext_cable_cm=0.0, t_edge_ns=2.0),
            "sck_b2b_15ohm_2ns_22": pick(sck_rows, r_ser_ohm=22.0, r_drv_ohm=15.0, ext_cable_cm=0.0, t_edge_ns=2.0),
            "sck_b2b_15ohm_2ns_33": pick(sck_rows, r_ser_ohm=33.0, r_drv_ohm=15.0, ext_cable_cm=0.0, t_edge_ns=2.0),
            "sck_cab10_25ohm_2ns_22": pick(sck_rows, r_ser_ohm=22.0, r_drv_ohm=25.0, ext_cable_cm=10.0, t_edge_ns=2.0),
            "sck_cab10_25ohm_2ns_33": pick(sck_rows, r_ser_ohm=33.0, r_drv_ohm=25.0, ext_cable_cm=10.0, t_edge_ns=2.0),
            "sdo_b2b_25ohm_2ns_22": pick(sdo_rows, r_ser_ohm=22.0, r_drv_ohm=25.0, ext_cable_cm=0.0),
            "sdo_b2b_25ohm_2ns_33": pick(sdo_rows, r_ser_ohm=33.0, r_drv_ohm=25.0, ext_cable_cm=0.0),
            "sdo_cab10_25ohm_2ns_22": pick(sdo_rows, r_ser_ohm=22.0, r_drv_ohm=25.0, ext_cable_cm=10.0),
            "sdo_cab10_25ohm_2ns_33": pick(sdo_rows, r_ser_ohm=33.0, r_drv_ohm=25.0, ext_cable_cm=10.0),
            "gb_0p4nH_22": pick(gb_rows, r_ser_ohm=22.0, l_gnd_nH=0.4),
            "gb_0p4nH_33": pick(gb_rows, r_ser_ohm=33.0, l_gnd_nH=0.4),
            "gb_1p0nH_22": pick(gb_rows, r_ser_ohm=22.0, l_gnd_nH=1.0),
            "gb_1p0nH_33": pick(gb_rows, r_ser_ohm=33.0, l_gnd_nH=1.0),
            "gb_2p5nH_22": pick(gb_rows, r_ser_ohm=22.0, l_gnd_nH=2.5),
            "gb_2p5nH_33": pick(gb_rows, r_ser_ohm=33.0, l_gnd_nH=2.5),
        },
    }
    (OUT_DATA / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    sck_plot_rows = [r for r in sck_rows if r["t_edge_ns"] == 2.0 and r["r_ser_ohm"] in (22.0, 33.0)]
    make_figure(w_sclk_b2b, w_sdo, sck_plot_rows, gb_rows)
    print(json.dumps(summary["highlights"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
