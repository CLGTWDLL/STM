"""Controller DAC-output boundary fixtures for the five OPA2227 channels."""
from concurrent.futures import ThreadPoolExecutor
from itertools import product

import numpy as np

from phase2_common import (
    LOGS, complex_data, gain_metrics, integrate, logat, margins, node, out, passive,
    pin, run, step_metrics, tian, truth, value, write_csv, write_json,
)

BOARD = "Controller"
MODEL = "OPAx227.LIB"
CHANNELS = {"X-Z": "U11", "-Z-X": "U8", "Y-Z": "U9", "-Z-Y": "U7", "BIAS": "U10"}
PORTS = tuple(node(name) for name in CHANNELS)
AXES = {"x": "XOUT", "y": "YOUT", "z": "ZOUT", "s": "SAMPLE"}
CAPS_NF = (0, 1, 5, 10, 33, 100)
SWING_OPTIONS = ("method=gear reltol=1e-3 abstol=1e-13 vntol=1e-8 itl1=500 itl2=500",)
TRANSIENT_OPTIONS = (
    "method=gear reltol=1e-4 abstol=1e-13 vntol=1e-9 itl4=100",
    "method=gear reltol=1e-3 abstol=1e-12 vntol=1e-8 itl4=250",
)
IDEAL = np.array([[1, 0, -1, 0], [-1, 0, -1, 0], [0, 1, -1, 0], [0, -1, -1, 0], [0, 0, 0, -1]])
VIKING = "https://www.viking.com.tw/Templates/att/ARG_Series.pdf?lng=zh-TW"
YAGEO = "https://yageogroup.com/download/specsheet/CC0603JRNPO9BN472"


def circuit(cap_nf=0, drive=None, overrides=None, loop_for=None):
    drive, overrides = drive or {}, overrides or {}
    comps = truth()[BOARD]["components"]
    signal_passives = {ref for ref in comps if ref.startswith(("R", "C")) and
                       ((ref.startswith("R") and 5 <= int(ref[1:]) <= 21) or
                        ref in ("R28", "R30", "R31", "R32", "C37", "C38", "C39", "C40", "C41", "C42", "C48"))}
    rails = {"AGND", "+15V", "-15V"}
    decoupling = {ref for ref, row in comps.items()
                  if ref.startswith("C") and set(row["pins"].values()) <= rails}
    lines = ["VP p15 0 15", "VN n15 0 -15"]
    for key, alias in AXES.items():
        lines.append(f"V{key} {node(alias)} 0 {drive.get(key, 'DC 0 AC 0')}")
    for ref in sorted(signal_passives | decoupling):
        lines.append(passive(BOARD, ref, overrides.get(ref)))
    for channel, part in CHANNELS.items():
        inplus, inminus, plus, minus, stage = (pin(BOARD, part, x) for x in (3, 2, 8, 4, 1))
        bplus, bminus, bstage = (pin(BOARD, part, x) for x in (5, 6, 7))
        lines += [f"X{part}A {inplus} {inminus} {plus} {minus} po_{part} OPAx227",
                  f"X{part}B {bplus} {bminus} {plus} {minus} {bstage} OPAx227"]
        if channel != loop_for:
            lines.append(f"Vsense{part} po_{part} {stage} 0")
        if cap_nf and channel != "BIAS":
            lines.append(f"Cload_{part} {node(channel)} 0 {cap_nf*1e-9:.13g}")
    return lines


def transfers(case, cap_nf, axis, overrides=None, sweep="dec 90 1 1meg", active_axes=None):
    sources = {key: "DC 0 AC 1" for key in (active_axes or (axis,))}
    result = run("drive_ac", case, circuit(cap_nf, sources, overrides), [
        f"ac {sweep}", out("ac", tuple(f"v({p})" for p in PORTS)),
    ], {"ac": (11, 2)}, model=MODEL)["ac"]
    return complex_data(result)


def signed_phase(f, transfer, sign):
    phase = np.unwrap(np.angle(transfer*sign))
    return phase * (180/np.pi), -np.gradient(phase, 2*np.pi*f)


def ac_axis(entry):
    cap, axis = entry
    f, h = transfers(f"c{cap}n_{axis}", cap, axis)
    names = ["Hz"]
    values = [f]
    summaries = {}
    for j, name in enumerate(CHANNELS):
        sign = IDEAL[j, tuple(AXES).index(axis)]
        names.extend((f"{name}_real_V_per_V", f"{name}_imag_V_per_V"))
        values.extend((h[:, j].real, h[:, j].imag))
        if sign:
            phase, delay = signed_phase(f, h[:, j], sign)
            names.extend((f"{name}_phase_excluding_polarity_deg", f"{name}_group_delay_s"))
            values.extend((phase, delay))
            summaries[name] = {**gain_metrics(f, h[:, j]),
                               "spot": {str(hz): {"gain_V_per_V": float(logat(f, abs(h[:, j]), hz)),
                                                  "phase_excluding_polarity_deg": float(logat(f, phase, hz)),
                                                  "group_delay_s": float(logat(f, delay, hz))}
                                        for hz in (100, 1000, 11288, 20000, 1e6)}}
    write_csv(f"D_ac_{cap}nF_{axis}", "real_spice", names, zip(*values))
    return {"cap_nF": cap, "axis": axis, "channels": summaries}


def dc_ray(case, axes):
    # The normalized ray source begins at zero on every solve. The four ideal
    # DAC boundary drivers remain low impedance behind separate source probes.
    drive = {key: "DC 0" for key in AXES}
    lines = circuit(drive=drive)
    lines = [line for line in lines if not any(line.startswith("V"+key+" ") for key in AXES)]
    lines += ["Vscan scan 0 0"]
    for key, weight in zip(AXES, axes):
        lines.append(f"E{key} {node(AXES[key])} 0 scan 0 {weight:.12g}")
    expected = 10.5*IDEAL@np.asarray(axes)
    def validate(waves):
        results = waves[-1,1:]
        linear = abs(expected) < 12.5
        return (np.isclose(waves[-1,0],10.5)
                and np.allclose(results[linear],expected[linear],atol=.001)
                and np.all((results[~linear]*np.sign(expected[~linear]) > 12.45)
                           & (abs(results[~linear]) < 13.2)))

    try:
        result = run("drive_dc", case, lines, [
            "dc Vscan 0 10.5 0.025", out("dc", tuple(f"v({p})" for p in PORTS)),
        ], {"dc": (6,421)}, model=MODEL, options=SWING_OPTIONS, timeout=5)["dc"]
        if validate(result) and np.max(abs(np.diff(result[:,1:],axis=0)))<.11:
            return result, "dc"
    except RuntimeError:
        # Clipping two cores at opposite rails can defeat the DC Newton solve.
        # The retry keeps all ten cores, rail, and connector connections.
        pass

    stimulus = {key:f"PWL(0 0 1m 0 11m {10*w:.12g} 12m {10*w:.12g} 12.5m {10.5*w:.12g} 14m {10.5*w:.12g})"
                for key,w in zip(AXES,axes)}
    wave = run("drive_dc_recovery", case, circuit(drive=stimulus), [
        "tran 1u 14m 0 1u",out("ramp",tuple(f"v({p})" for p in PORTS)),
    ],{"ramp":(6,13000)},model=MODEL,options=TRANSIENT_OPTIONS,timeout=12)["ramp"]
    command = np.linspace(0,10.5,421)
    sample = np.where(command<=10, .001+.001*command, .012+.001*(command-10))
    sample[0], sample[400], sample[-1] = .0009, .01195, .0139
    result = np.column_stack((command,*[np.interp(sample,wave[:,0],wave[:,i]) for i in range(1,6)]))
    drift = max(abs(wave[-1,1:]-np.array([np.interp(.0138,wave[:,0],wave[:,i]) for i in range(1,6)])))
    if not validate(result) or drift>2e-5:
        raise ValueError(f"Static drive fixture did not settle in a valid branch: {case}")
    old_log = LOGS/"drive_dc"/case/"ngspice.log"
    old_log.rename(old_log.with_name("dc_attempt_recovered.log"))
    return result, "slow_ramp_settled_endpoints"


def dc_section():
    signed_corners = [(f"corner_{i:02}", signs) for i, signs in enumerate(product((-1, 1), repeat=4))]
    cardinal = [(f"basis_{k}", axis) for k, axis in zip(AXES, np.eye(4))]
    rays = [(f"diamond_{i:02}", (np.cos(t), np.cos(t), np.sin(t), 0))
            for i, t in enumerate(np.arange(16)*np.pi/8)]
    fixtures = signed_corners + cardinal + rays
    with ThreadPoolExecutor(max_workers=5) as pool:
        measured = list(pool.map(lambda f: dc_ray(*f), fixtures))
    all_rows, boundary, at_quantities = [], [], {10: [], 10.5: []}
    matrix = []
    for (name, axes), (sweep, analysis_mode) in zip(fixtures, measured):
        command = np.multiply.outer(sweep[:, 0], axes)
        ideal = command @ IDEAL.T
        actual = sweep[:, 1:]
        all_rows.extend((name, analysis_mode, *r, *a, *b)
                        for r, a, b in zip(command, ideal, actual))
        if name.startswith("corner"):
            for quantity in at_quantities:
                i = np.argmin(abs(sweep[:, 0]-quantity))
                at_quantities[quantity].append(actual[i])
        if name.startswith("basis"):
            i = np.argmin(abs(sweep[:, 0]-1))
            matrix.append((actual[i]-actual[0])/sweep[i, 0])
        if not name.startswith("basis"):
            for j, label in enumerate(CHANNELS):
                delta = actual[:, j]-actual[0, j]
                # Ignore the small RC lag of the convergence-recovery ramp.
                # Below this bound the dilute ramp lag has no relation to clipping.
                first = np.flatnonzero((abs(ideal[:, j]) >= 11.5)
                                      & (abs(delta-ideal[:, j]) > .01*abs(ideal[:, j])))
                if len(first):
                    i = first[0]
                    boundary.append({"case": name, "analysis_mode": analysis_mode, "channel": label, "x_V": command[i, 0], "y_V": command[i, 1],
                                     "z_V": command[i, 2], "bias_command_V": command[i, 3],
                                     "commanded_V": ideal[i, j], "actual_V": actual[i, j]})
    matrix = np.array(matrix).T
    if not np.allclose(matrix, IDEAL, atol=5e-5):
        raise ValueError("DC transfer matrix disagrees with controller topology")
    results = {str(level): {name: {"min_V": float(np.min(outputs, axis=0)[i]),
                                  "max_V": float(np.max(outputs, axis=0)[i])}
                            for i, name in enumerate(CHANNELS)} for level, outputs in at_quantities.items()}
    write_csv("D_dc_all_rays", "real_spice", ("case", "analysis_mode", "X_V", "Y_V", "Z_V", "sample_V",
              *(f"{ch}_ideal_V" for ch in CHANNELS), *(f"{ch}_output_V" for ch in CHANNELS)), all_rows)
    write_csv("D_dc_clipping_boundary", "real_spice", tuple(boundary[0]), (r.values() for r in boundary))
    example_data = measured[15][0]
    positive_example = example_data[np.argmin(abs(example_data[:, 0]-10)), 1:]
    yx = [abs(row["commanded_V"]) for row in boundary if row["channel"] in ("-Z-X", "X-Z")]
    return {"matrix_channels": list(CHANNELS), "matrix_inputs": list(AXES), "dc_matrix_V_per_V": matrix.tolist(),
            "ranges_by_DAC_full_scale_V": results, "X_Z_equal_10V_example_V": dict(zip(CHANNELS, positive_example)),
            "first_1pct_clipping_ideal_command_abs_V": [min(yx), max(yx)],
            "endpoint_load": "external open, 220 Ω retained", "sampled_rays": len(fixtures),
            "quasistatic_recovered_rays":[name for (name,_),(_,method) in zip(fixtures, measured) if method!="dc"]}


def step_load(entry):
    cap, amplitude = entry
    edge = 20e-6
    stop = 600e-6
    drive = {key: f"PULSE(0 {amplitude} {edge} 100n 100n 1m 2m)" for key in ("x", "y", "s")}
    trace = run("drive_step", f"c{cap}n_v{amplitude:g}", circuit(cap, drive), [
        "tran 100n 600u 0 100n",
        out("waves", tuple(f"v({p})" for p in PORTS) + tuple(f"i(Vsense{p})" for p in CHANNELS.values())
            + tuple(f"v(po_{p})" for p in CHANNELS.values())),
    ], {"waves": (16, 5000)}, model=MODEL, options=TRANSIENT_OPTIONS, timeout=15)["waves"]
    t = trace[:, 0]
    if not np.isclose(t[-1], stop, rtol=1e-6):
        raise ValueError(f"Incomplete Controller step: {entry}")
    result = {}
    for i, ch in enumerate(CHANNELS):
        v, amps = trace[:, 1+i], trace[:, 6+i]
        pre = float(np.interp(edge, t, v))
        end = v[-1]
        result[ch] = {**step_metrics(t, v, edge, pre, end),
                      "max_abs_output_current_A": float(max(abs(amps))),
                      "max_connector_slew_V_per_us": float(max(abs(np.diff(v)/np.diff(t)))/1e6),
                      "max_core_slew_V_per_us": float(max(abs(np.diff(trace[:,11+i])/np.diff(t)))/1e6)}
    write_csv(f"D_step_{cap}nF_{amplitude:g}V", "real_spice",
              ("time_s", *(f"{ch}_V" for ch in CHANNELS), *(f"{ch}_core_A" for ch in CHANNELS), *(f"{ch}_core_V" for ch in CHANNELS)), trace)
    return {"cap_nF": cap, "stimulus_V": amplitude, "channels": result}


def stable_load(entry):
    cap, channel = entry
    part = CHANNELS[channel]
    stage = pin(BOARD, part, 1)
    f, gain, op = tian(circuit(cap, loop_for=channel), "drive_loop", f"c{cap}n_{part}", MODEL,
                       f"po_{part}", stage)
    ident = f"{cap}nF_{part}"
    write_csv(f"D_loop_{ident}", "real_spice", ("Hz", "loop_real", "loop_imag"), zip(f, gain.real, gain.imag))
    return {"cap_nF": cap, "channel": channel, "with_probe_stage_dc_V": op, **margins(f, gain)}


def output_noise(entry):
    cap, channel = entry
    terminal = node(channel)
    part = CHANNELS[channel]
    result = run("drive_noise", f"c{cap}n_{part}", circuit(cap, {"x": "DC 0 AC 1", "y": "DC 0 AC 1",
                                                           "s": "DC 0 AC 1"}), [
        f"noise v({terminal}) V{'s' if channel == 'BIAS' else 'y' if part in ('U7','U9') else 'x'} dec 80 0.1 1meg",
        "setplot noise1", out("noise", ("onoise_spectrum",)),
    ], {"noise": (2, 560)}, model=MODEL)["noise"]
    write_csv(f"D_noise_{cap}nF_{part}", "real_spice", ("Hz", "density_V_sqrtHz"), result)
    f, density = result.T
    return {"cap_nF": cap, "channel": channel, "output_noise_rms_V":
            {str(hz): integrate(f, density, .1, hz) for hz in (100, 1000, 10000, 100000, 1000000)},
            "density_1kHz_V_sqrtHz": float(logat(f, density, 1000))}


def ideal_pair(r, c, freq):
    """Ideal op-amp model that keeps the board feedback/divider topology."""
    s = 2j*np.pi*freq
    z_d = 1/(1/r["R10"] + s*c["C38"])
    z_s = 1/(1/r["R5"] + s*c["C37"])
    hpx = 1/(1+r["R12"]*(1/r["R11"]+s*c["C39"]))
    return (1+z_d/r["R13"])*hpx, -z_s/r["R7"], -z_d/r["R13"], -z_s/r["R8"]


X_R = ("R10", "R11", "R12", "R13", "R5", "R7", "R8")
X_C = ("C38", "C39", "C37")
Y_EQUIV = dict(zip((*X_R,*X_C), ("R18","R28","R21","R20","R15","R16","R17","C41","C42","C40")))
TOL_FREQ = np.array([1, 100, 1000, 5000, 10000, 15000, 20000], dtype=float)


def corner_select():
    top = {}
    all_cases = []
    for signs in product((-1,1), repeat=len(X_R)+len(X_C)):
        rr = {r: value(BOARD,r)*(1+.005*sign) for r,sign in zip(X_R,signs[:len(X_R)])}
        cc = {c: value(BOARD,c)*(1+.05*sign) for c,sign in zip(X_C,signs[len(X_R):])}
        xa, xb, za, zb = ideal_pair(rr, cc, TOL_FREQ)
        score = abs((xa+xb)/2), abs((za-zb)/2), abs(abs(xa)-abs(xb)), abs(np.angle(-xa/xb, deg=True))
        label = "".join("p" if sign>0 else "m" for sign in signs)
        for criterion, metric in zip(("X_cm", "Z_dm", "X_gain", "X_phase"), score):
            for hz, val in zip(TOL_FREQ, metric):
                key = (criterion, hz)
                if key not in top or val > top[key][0]:
                    top[key] = (float(val), label, {**rr, **cc})
        all_cases.append((label, *(np.max(x) for x in score)))
    write_csv("D_tolerance_ideal_corner_screen", "analytical",
              ("tolerance_signs_ordered_R10_R11_R12_R13_R5_R7_R8_C38_C39_C37",
               "max_X_to_cm_V_per_V", "max_Z_to_dm_V_per_V", "max_X_pair_abs_mismatch_V_per_V",
               "max_X_pair_phase_deg"), all_cases)
    return {f"corner_{label}": {**vals, **{Y_EQUIV[k]: v for k,v in vals.items()}}
            for _,label,vals in top.values()}


def tolerance_sample(case):
    name, overrides = case
    fx, hx = transfers(name+"_xy", 0, "x", overrides, sweep="dec 35 1 21k", active_axes=("x","y"))
    f, z = transfers(name+"_z", 0, "z", overrides, sweep="dec 35 1 21k")
    if not np.array_equal(f, fx):
        raise ValueError("Tolerance transfer grids differ")
    output = []
    for axis, i in (("X",0),("Y",2)):
        a,b,c,d = hx[:,i],hx[:,i+1],z[:,i],z[:,i+1]
        for freq in TOL_FREQ:
            h = [complex(logat(f, x.real, freq),logat(f,x.imag,freq)) for x in (a,b,c,d)]
            a0,b0,c0,d0 = h
            xcm, xdm, zcm, zdm = (a0+b0)/2,(a0-b0)/2,(c0+d0)/2,(c0-d0)/2
            output.append((name, axis, freq, abs(a0), abs(b0), abs(xcm), abs(xdm), abs(zcm), abs(zdm),
                           abs(abs(a0)-abs(b0)), float(np.angle(-a0/b0,deg=True)),
                           float(20*np.log10(max(abs(xdm),1e-20)/max(abs(xcm),1e-20))),
                           float(20*np.log10(max(abs(zcm),1e-20)/max(abs(zdm),1e-20))),
                           xcm.real,xcm.imag,zdm.real,zdm.imag))
    return output


def tolerance():
    rng = np.random.default_rng(20261129)
    resistors = (*X_R, *(Y_EQUIV[k] for k in X_R))
    capacitors = (*X_C, *(Y_EQUIV[k] for k in X_C))
    source = {"ARG03DTC3001": {"tolerance": .005, "manufacturer_url": VIKING},
              "CC0603JRNPO9BN472": {"tolerance": .05, "dielectric": "NP0/C0G", "manufacturer_url": YAGEO}}
    cases = {"nominal": {}}
    cases.update({f"Cdiff_{'plus' if sign>0 else 'minus'}_Cdiv_opposite": {
        "C38": value(BOARD,"C38")*(1+.05*sign), "C39": value(BOARD,"C39")*(1-.05*sign),
        "C41": value(BOARD,"C41")*(1+.05*sign), "C42": value(BOARD,"C42")*(1-.05*sign)}
        for sign in (-1,1)})
    cases.update(corner_select())
    for i in range(100):
        cases[f"mc_{i:03}"] = {ref:value(BOARD,ref)*(1+rng.uniform(-tol,tol))
                                for refs,tol in ((resistors,.005),(capacitors,.05)) for ref in refs}
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = [row for block in pool.map(tolerance_sample,cases.items()) for row in block]
    cols = ("case", "axis", "Hz", "diff_gain_V_per_V", "sum_gain_V_per_V", "XY_to_CM_V_per_V",
            "XY_to_DM_V_per_V", "Z_to_CM_V_per_V", "Z_to_DM_V_per_V", "XY_pair_abs_diff_V_per_V",
            "XY_pair_phase_diff_deg", "XY_CM_rejection_dB", "Z_DM_rejection_dB",
            "XY_to_CM_real", "XY_to_CM_imag", "Z_to_DM_real", "Z_to_DM_imag")
    write_csv("D_tolerance_samples", "real_spice", cols, rows)
    write_csv("D_tolerance_values", "real_spice", ("case", "ref", "nominal_SI", "sweep_value_SI"),
              ((case, ref, value(BOARD,ref), val) for case, changes in cases.items() for ref,val in changes.items()))
    measures = {"X_to_CM":5, "Z_to_DM":8, "pair_gain_mismatch":9, "pair_phase_mismatch_deg":10}
    summarized = {}
    for f in (1,100,1000,10000,20000):
        group = [row for row in rows if row[2]==f]
        rec = {}
        for label, choose in (("monte_carlo_uniform",lambda r:r[0].startswith("mc_")),
                              ("corner_candidates",lambda r:r[0].startswith("corner_")),
                              ("capacitors_only",lambda r:r[0].startswith("Cdiff")),
                              ("nominal",lambda r:r[0]=="nominal")):
            sel = [r for r in group if choose(r)]
            rec[label] = {metric: {"p95_abs":float(np.quantile([abs(r[i]) for r in sel],.95)),
                                   "max_abs":float(max(abs(r[i]) for r in sel))}
                          for metric,i in measures.items()}
        summarized[str(f)] = rec
    return {"BOM_sources":source, "monte_carlo_count":100, "seed":20261129, "independent_uniform":True,
            "screened_ideal_corners_per_axis":1024,
            "ngspice_corner_candidates_count":sum(case.startswith("corner_") for case in cases),
            "common_differential_definition":"half sum for common mode and half difference for differential; not mechanical Z",
            "spot_Hz":summarized, "one_Hz_row":"low-frequency AC approximation; all ideal-prototype tolerance terms have poles above kHz"}


def module_d():
    dc = dc_section()
    with ThreadPoolExecutor(max_workers=8) as pool:
        ac = list(pool.map(ac_axis, product(CAPS_NF, AXES)))
        steps = list(pool.map(step_load, product(CAPS_NF, (.1,5))))
        loops = list(pool.map(stable_load, product(CAPS_NF, CHANNELS)))
        noise = list(pool.map(output_noise, product(CAPS_NF, CHANNELS)))
    spread = tolerance()
    write_json("D_piezo_bias", "real_spice", {
        "assumptions":"DAC pins driven by ideal voltage sources; each external piezo electrode modeled as a capacitor to AGND; BIAS terminal open; rail sources ±15 V; 25 C",
        "dc":dc, "ac":ac, "step":steps, "loop":loops, "noise":noise, "tolerance":spread,
    })
    poles = [{"cap_nF":n,"pole_from_220ohm_Hz":1/(2*np.pi*220*n*1e-9) if n else None}
             for n in CAPS_NF]
    bias_rms = next(row["output_noise_rms_V"] for row in noise if row["channel"]=="BIAS" and row["cap_nF"]==0)
    coupling = [{"hypothetical_junction_dIdV_S": conductance,
                 "current_rms_A_by_BW_Hz": {key:conductance*val for key,val in bias_rms.items()}}
                for conductance in (1e-9, 10e-9, 100e-9)]
    sat = 13
    write_json("D_analytical", "analytical", {
        "feedback_pole_Hz":1/(2*np.pi*3000*4.7e-9), "connector_poles":poles,
        "dc_transfer_V_per_V":IDEAL.tolist(), "headroom_rule":"for both X electrodes |X|+|Z| ≤ Vsat, for Y use |Y|+|Z|",
        "no_load_nominal_cap_example_V":sat,
        "max_abs_axis_command_at_z_10V_using_13V_reference_V":sat-10,
        "max_abs_axis_command_at_z_10p5V_using_13V_reference_V":sat-10.5,
        "square_fraction_inside_diamond":{str(v):1-2*(1-sat/(2*v))**2 for v in (10,10.5)},
        "conversion":"i_bias(f)=dI/dV × v_BIAS(f), absolute coupling unverified, scenario conductance only",
        "bias_noise_coupling_from_simulated_noise":coupling})


if __name__ == "__main__":
    module_d()
