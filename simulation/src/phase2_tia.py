"""Phase 2 modules A, B and C, using the Phase 1 PreAmp connectivity."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from itertools import product
import json

import numpy as np

from phase2_common import (
    K, Q, TEMPERATURE, complex_data, gain_metrics, integrate, logat, margins,
    node, out, passive, pin, run, step_metrics, tian, value, write_csv, write_json,
)
from config import DATA

MODEL = "OPA627.LIB"
BOARD = "PreAmp"
RF = value(BOARD, "R3")
CF = value(BOARD, "C8")
RISO = value(BOARD, "R2")
RADC_SERIES = value("Controller", "R23")
CADC = value("Controller", "C65")
AMP = node("OUTPUT")
IN = node("INPUT")
RINPUT = 1e6
BANDS = (10, 100, 318, 1000, 10000, 100000, 1000000)
DC_OPTIONS = (
    "method=gear reltol=1e-4 abstol=1e-16 vntol=1e-9 itl1=500 itl2=500",
    "method=gear reltol=1e-3 abstol=1e-15 vntol=1e-8 itl1=800 itl2=800 gmin=1e-13",
)
TRANSIENT_OPTIONS = (
    "method=gear reltol=1e-4 abstol=1e-16 vntol=1e-9 itl4=100",
    "method=gear reltol=1e-3 abstol=1e-15 vntol=1e-8 itl4=250",
)


@dataclass(frozen=True)
class Case:
    rf_ohm: float = RF
    cf_pF: float = 5
    cin_pF: float = 10
    cable_pF: float | None = None

    @property
    def output(self):
        return "adc" if self.cable_pF is not None else "pa_link"


def circuit(case, stimulus="DC 0", loop=False):
    lines = [
        "VP p15 0 15", "VN n15 0 -15", f"IT 0 {IN} {stimulus}",
        f"XU2 {pin(BOARD, 'U2', 3)} {pin(BOARD, 'U2', 2)} "
        f"{pin(BOARD, 'U2', 7)} {pin(BOARD, 'U2', 4)} "
        f"{'amp_port' if loop else AMP} OPA627",
        *(passive(BOARD, f"C{i}") for i in (1, 2, 3, 4, 5, 6)),
        passive(BOARD, "R3", case.rf_ohm), passive(BOARD, "C8", case.cf_pF * 1e-12),
        passive(BOARD, "R2"), f"Cpar {IN} 0 {case.cin_pF * 1e-12:.12g}",
    ]
    if case.cable_pF is not None:
        if case.cable_pF:
            lines.append(f"Ccable pa_link 0 {case.cable_pF * 1e-12:.12g}")
        lines += [f"R23 pa_link adc {RADC_SERIES:.12g}", f"C65 adc 0 {CADC:.12g}", "Rafe adc 0 1meg"]
    return lines


def ac_noise(case, name, decompose=False):
    vectors = (f"v({case.output})", f"v({AMP})")
    data = run("tia", name, circuit(case, "DC 0 AC 1"), [
        "op", out("op", (f"v({IN})", *vectors)),
        "ac dec 90 0.1 10meg", out("ac", vectors),
        f"noise v({case.output}) IT dec 80 1 1meg" + (" 1" if decompose else ""),
        "setplot noise1", out("noise", ("onoise_spectrum", "inoise_spectrum") + (
            ("onoise_r3", "onoise_r.xu2.x_u38.r1", "onoise_r.xu2.x_u38.r2",
             "onoise_d.xu2.x_u1.d1", "onoise_d.xu2.x_u1.d2",
             "onoise_r.xu2.x_u1.r4", "onoise_r.xu2.x_u1.r5")
            if decompose else ())),
    ], {"op": (4, 1), "ac": (5, 720), "noise": (10 if decompose else 3, 480)}, model=MODEL)
    f, vectors = complex_data(data["ac"])
    return f, vectors[:, 0], vectors[:, 1], data["noise"], data["op"][0, 1:]


def dc(case, name):
    branch_data, fine_points, hold_points = {}, {}, {}
    fine = np.array([0, 1, 10, 100, 1000, 10000, 50000, 100000, 120000])*1e-12
    scale = 1e-9
    limit_nA = 12.5/case.rf_ohm/scale
    for sign, label in ((1, "positive_current"), (-1, "negative_current")):
        lines = circuit(case) + ["Vscan scan 0 0", f"Gscan 0 {IN} scan 0 1n"]
        step = sign*limit_nA/500
        targets = [(i, t/scale) for i,t in enumerate(fine) if t/scale<=limit_nA]
        vectors = (f"v({IN})", f"v({AMP})", f"v({case.output})")
        response = run("tia", f"dc_{name}_{label}", lines, [
            f"dc Vscan 0 {sign*limit_nA:.13g} {step:.13g}", out("dc", vectors),
            *(command for i,t in targets if i
              for command in (f"dc Vscan 0 {sign*t:.13g} {sign*t/10:.13g}", out(f"point{i}",vectors))),
        ], {"dc":(4,501), **{f"point{i}":(4,11) for i,_ in targets if i}},
           model=MODEL, options=DC_OPTIONS, timeout=8)
        sweep = response["dc"]
        sweep[:,0] *= scale
        branch_data[label] = sweep
        points = np.vstack((sweep[0], *[response[f"point{i}"][-1] for i,_ in targets if i]))
        points[1:,0] *= scale
        fine_points[label] = points

        # Deep-clamp Newton continuation can select invalid branches. Use
        # independent holds, checking plateau drift and polarity at each point.
        tau = case.rf_ohm*case.cf_pF*1e-12
        hold = max(.002, 18*tau)
        edge = 100e-6
        stop = edge+hold
        time_step = hold/1000
        held = []
        for level in (12.5, 12.75, 13, 13.25, 13.5, 14, 15, 18):
            current = sign*level/case.rf_ohm
            stimuli = (
                (f"PULSE(0 {current:.13g} {edge} 500n 500n {3*stop:.13g} {6*stop:.13g})",
                 "method=trap reltol=1e-3 abstol=1e-15 vntol=1e-8 itl4=500"),
                (f"PWL(0 0 {edge} 0 {edge+tau/10} {current:.13g})",TRANSIENT_OPTIONS[1]),
            )
            case_failures = []
            for attempt,(stimulus,options) in enumerate(stimuli):
                case_name = f"settled_{name}_{label}_{level:g}_{attempt}"
                try:
                    trace = run("tia", case_name, circuit(case,stimulus), [
                        f"tran {time_step:.13g} {stop:.13g} 0 {time_step:.13g}",out("trace",vectors)
                    ], {"trace":(4,1000)},model=MODEL,options=(options,),timeout=5)["trace"]
                except RuntimeError as failure:
                    case_failures.append(str(failure))
                    continue
                earlier = np.interp(edge+.88*hold,trace[:,0],trace[:,2])
                last = trace[-1]
                if (np.isclose(last[0],stop,rtol=1e-6) and abs(earlier-last[2])<.0002
                    and -sign*last[2] > 12.3 and -sign*last[2] < 13.3):
                    held.append([current,*last[1:]])
                    break
                case_failures.append(f"{case_name}: invalid saturation branch or incomplete hold")
            else:
                raise RuntimeError(f"Deep-clamp recovery exhausted: {case_failures}")
        hold_points[label] = np.array(held)

    positive,negative = branch_data.values()
    samples = np.vstack((negative[:0:-1],positive))
    points = np.vstack((fine_points["negative_current"][:0:-1],fine_points["positive_current"]))
    zero = positive[0,2]
    span = 1e-9
    p,n = (points[np.argmin(abs(points[:,0]-current)),2] for current in (span,-span))
    slope = (p-n)/(2*span)
    bounds = {}
    for label,branch in hold_points.items():
        ideal = slope*branch[:,0]
        deviation = abs(branch[:,2]-zero-ideal)
        indexes = np.flatnonzero(deviation>.01*abs(ideal))
        if not len(indexes):
            raise ValueError(f"Overload never reached in {name} {label}")
        prev = max(0,indexes[0]-1)
        bounds[label] = {"first_1pct_deviation_A": float(branch[indexes[0],0]),
                         "last_linear_bracket_A": float(branch[prev,0]),
                         "endpoint_current_A": float(branch[-1,0]),"endpoint_opamp_V":float(branch[-1,2])}
    hold_data = np.vstack((hold_points["negative_current"][::-1],hold_points["positive_current"]))
    write_csv(f"{'A' if name in ('open','adc') else 'B'}_{name}_overdrive_holds","real_spice",
              ("tunnel_current_A","input_V","opamp_V","terminal_V"),hold_data)
    return samples,points,{"slope_ohm":float(slope),"opamp_offset_V":float(zero),
                           "equivalent_input_offset_A":float(-zero/slope),"limits":bounds,
                           "linear_sweep":"ngspice .dc through ±12.5 V nominal command",
                           "saturation":"unchanged-circuit transient holds, output validated to 0.2 mV"}


def transient(case, name, low, high, *, overload=False, dc_targets=None):
    tau = case.rf_ohm*case.cf_pF*1e-12
    edge = 100e-6
    width = (2e-3 if overload else max(8e-4, 11*tau))
    until = edge+width
    stop = until+(max(16*tau, .012) if overload else 0)
    step = min(2e-6, tau/75)
    stimulus = f"PULSE({low:.12g} {high:.12g} {edge:.12g} 50n 50n {width:.12g} {2*stop:.12g})"
    result = run("tia", f"tran_{name}", circuit(case, stimulus), [
        f"tran {step:.12g} {stop:.12g} 0 {step:.12g}",
        out("tran", (f"v({case.output})", f"v({AMP})", f"v({IN})")),
    ], {"tran": (4, 100)}, model=MODEL, options=TRANSIENT_OPTIONS, timeout=18)["tran"]
    time, wave = result[:, :2].T
    if not np.isclose(time[-1], stop, rtol=1e-6):
        raise ValueError(f"Incomplete transient {name}")
    pre = float(np.interp(edge, time, wave))
    final = float(np.interp(edge+width*.98, time, wave))
    if dc_targets:
        pre, final = dc_targets
    metrics = step_metrics(time, wave, edge, pre, final, until)
    if overload:
        recovered = step_metrics(time, wave, until+50e-9, final, pre)
        metrics.update({f"recovery_{key}": item for key, item in recovered.items()})
        expected_return = abs(RF*low)
        # A second recovery criterion near the actual baseline, referred to its 0.1 nA operating signal.
        after = np.flatnonzero((time >= until+50e-9) & (abs(wave-pre) > .01*expected_return))
        ix = after[-1]+1 if len(after) else np.searchsorted(time, until+50e-9)
        metrics.update({"extreme_output_V": float(wave[np.argmax(abs(wave))]),
                        "recover_1pct_of_baseline_signal_s": float(time[ix]-until-50e-9) if ix < len(time) else None})
    return result, metrics


def tone(case, current, hz):
    period = 1/hz
    step = min(period/160, 2e-6)
    stop = 7*period
    result = run("tia", f"modulation_{hz:g}", circuit(case, f"SIN(1n {current} {hz})"), [
        f"tran {step:.12g} {stop:.12g} {4*period:.12g} {step:.12g}",
        out("tran", (f"v({case.output})",)),
    ], {"tran": (2, 300)}, model=MODEL, options=TRANSIENT_OPTIONS)["tran"]
    ts = np.linspace(4*period, 7*period, 1600, endpoint=False)
    v = np.interp(ts, result[:, 0], result[:, 1])
    phase = 2*np.pi*hz*ts
    regressors = np.c_[np.ones(len(ts)), np.sin(phase), np.cos(phase),
                       *[fn(k*phase) for k in (2, 3, 4, 5) for fn in (np.sin, np.cos)]]
    coeff = np.linalg.lstsq(regressors, v, rcond=None)[0]
    amp = np.hypot(coeff[1], coeff[2])
    inversion_removed = np.angle(-(coeff[1]+1j*coeff[2]), deg=True)
    thd = np.linalg.norm(coeff[3:])/amp
    write_csv(f"A_tone_{hz:g}Hz", "real_spice", ("time_s", "output_V", "stimulus_A"),
              zip(ts, v, 1e-9 + current*np.sin(phase)))
    return {"frequency_Hz": hz, "input_amplitude_A": current, "output_amplitude_V": float(amp),
            "amplitude_vs_RF": float(amp/(current*RF)), "phase_excluding_inversion_deg": float(inversion_removed),
            "THD_to_fifth_harmonic": float(thd)}


def weak_pulse(case):
    # Explicit instrumentation waveform, independent of any real STM motion.
    data = run("tia", "weak_10pA_pulse", circuit(case,"PULSE(0.1n 0.11n 100u 50n 50n 1m 20m)"),[
        "tran 1u 6m 0 1u",out("trace",(f"v({case.output})",))
    ],{"trace":(2,5900)}, model=MODEL, options=TRANSIENT_OPTIONS)["trace"]
    t, v = data.T
    baseline = float(np.interp(100e-6,t,v))
    excursion = abs(float(np.interp(1.1e-3,t,v))-baseline)
    write_csv("A_weak_pulse_10pA","real_spice",("time_s","output_V"),data)
    return {"input_dc_A":1e-10,"input_height_A":1e-11,"width_s":1e-3,"peak_excursion_V":excursion,
            "fraction_of_quasistatic_peak":excursion/(case.rf_ohm*1e-11)}


def theoretical(case, freq, riso=RISO):
    """Two-pole AU reference with datasheet 116 dB / 16 MHz / 75°, and constant 55 ohm Zout sensitivity."""
    s = 2j*np.pi*freq
    zf = 1/(1/case.rf_ohm+s*case.cf_pF*1e-12)
    yn = 1/1e12 + s*(case.cin_pF+15)*1e-12
    zout = 55
    if case.cable_pF is not None:
        yadc = 1/RINPUT + s*CADC
        ycable = s*case.cable_pF*1e-12 + yadc/(1+RADC_SERIES*yadc)
        yload = ycable/(1+riso*ycable)
        meter = 1/((1+riso*ycable)*(1+RADC_SERIES*yadc))
    else:
        yload, meter = 0, 1
    a0 = 10**(116/20)
    f2 = 16e6/np.tan(np.deg2rad(15))
    f1 = 16e6/a0*np.sqrt(1+(16e6/f2)**2)
    a = a0/((1+1j*freq/f1)*(1+1j*freq/f2))
    zin = 1/yn
    beta = zin/(zin + zf)
    al = a/(1+zout*(yload+1/(zin+zf)))
    vo_vin = (1/zf - a/zout)/(1/zout + 1/zf + yload)
    zt = meter*vo_vin/(yn + (1-vo_vin)/zf)
    return al*beta, zt, 1/beta, a, al


def noise_theory(case, freq, zt, cin_internal_pF=15):
    s = 2j*np.pi*freq
    yf = 1/case.rf_ohm+s*case.cf_pF*1e-12
    yin = s*(case.cin_pF+cin_internal_pF)*1e-12
    phase1 = json.loads((DATA/"model_verification.json").read_text())["models"]["OPA627"]["spice_noise"]
    flicker_10 = phase1[0]["en_flicker_nV_per_sqrtHz"]*1e-9
    white = np.sqrt(phase1[-1]["en_nV_per_sqrtHz"]**2-phase1[-1]["en_flicker_nV_per_sqrtHz"]**2)*1e-9
    en = np.hypot(white, flicker_10*np.sqrt(10/freq))
    au = np.exp(np.interp(np.log(freq), np.log([1, 10, 100, 1000, 10000]),
                          np.log([20*np.sqrt(10), 20, 10, 5.6, 4.8]))) * 1e-9
    thermal = np.full(len(freq), np.sqrt(4*K*TEMPERATURE/case.rf_ohm))
    current = np.full(len(freq), phase1[1]["in_pos_pA_per_sqrtHz"]*1e-12)
    ven, ven_au = en*abs(yin+yf), au*abs(yin+yf)
    shot = [np.full(len(freq), np.sqrt(2*Q*it)) for it in (0.1e-9, 1e-9, 10e-9)]
    total = np.sqrt(thermal**2+current**2+ven**2)
    return thermal, current, ven, ven_au, total, abs(zt)*abs(yin+yf), shot


def curves(name, case, response):
    freq, zt, vo, noise, _ = response
    write_csv(name+"_ac", "real_spice",
              ("Hz", "Zt_output_real_ohm", "Zt_output_imag_ohm", "Zt_core_real_ohm", "Zt_core_imag_ohm"),
              zip(freq, zt.real, zt.imag, vo.real, vo.imag))
    fields = ("output_V_sqrtHz", "input_A_sqrtHz", "R3_output_V_sqrtHz", "OPA_input_current_output_V_sqrtHz",
              "OPA_input_voltage_output_V_sqrtHz")
    if noise.shape[1] > 3:
        short = (noise[:, 3], np.linalg.norm(noise[:, 4:6], axis=1), np.linalg.norm(noise[:, 6:], axis=1))
    else:
        short, fields = (), fields[:2]
    write_csv(name+"_noise", "real_spice", ("Hz", *fields), zip(*noise[:, :3].T, *short))


def integration_table(noise, gain_dc):
    f, vo, ii = noise[:, :3].T
    rows = []
    for band in BANDS:
        volt = integrate(f, vo, 1, band)
        current = integrate(f, ii, 1, band)
        rows.append({"band_low_Hz": 1, "band_high_Hz": band, "output_rms_V": volt,
                     "input_referred_rms_A": current, "snr1_input_referred_A": current,
                     "snr10_input_referred_A": 10*current, "snr1_quasistatic_A": volt/gain_dc,
                     "snr10_quasistatic_A": 10*volt/gain_dc})
    return rows


def loop_metrics(case, name, baseline):
    f, loop, dc_out = tian(circuit(case, loop=True), "tia_loop", name, MODEL, "amp_port", AMP)
    if abs(dc_out-baseline) > 1e-7:
        raise ValueError(f"DC loop instrument differs from closed fixture: {name}")
    theory, zt, ng, aol, loaded = theoretical(case, f)
    m = margins(f, loop)
    write_csv("C_"+name+"_loop", "real_spice", ("Hz", "loop_real", "loop_imag"), zip(f, loop.real, loop.imag))
    write_csv("C_"+name+"_theory", "analytical", (
        "Hz", "loop_real", "loop_imag", "Zt_real_ohm", "Zt_imag_ohm",
        "noise_gain_magnitude", "open_loop_Aol_magnitude", "loaded_Aol_magnitude"
    ), zip(f, theory.real, theory.imag, zt.real, zt.imag, abs(ng), abs(aol), abs(loaded)))
    analytics = {"loop": margins(f, theory), "transfer": gain_metrics(f, zt)}
    if case.cable_pF is not None:
        comparison, zt0, _, _, _ = theoretical(case, f, riso=0)
        analytics["R2_short_counterfactual"] = {"loop": margins(f, comparison), "transfer": gain_metrics(f, zt0)}
        write_csv("C_"+name+"_R2_short_theory", "analytical",
                  ("Hz", "loop_real", "loop_imag", "Zt_real_ohm", "Zt_imag_ohm"),
                  zip(f, comparison.real, comparison.imag, zt0.real, zt0.imag))
    return {"loop": m, "opamp_dc_output_with_probe_V": dc_out,
            "dc_delta_with_probe_V": dc_out-baseline}, analytics


def case_info(case):
    return {"Rf_ohm": case.rf_ohm, "Cf_pF": case.cf_pF,
            "external_Cin_pF": case.cin_pF, "macro_internal_nominal_input_pF": 15,
            "cable_pF": case.cable_pF, "observation_node": case.output}


def noise_comparison(case, response, name):
    acf, zt, _, n, _ = response
    nf, vout, ii = n[:, :3].T
    z_abs = logat(acf, abs(zt), nf)
    if not np.allclose(ii, vout/z_abs, rtol=.003, atol=0):
        raise ValueError(f"ngspice input-referred noise does not agree with AC transfer: {name}")
    th, curr, ven, ven_au, total, ng_transfer, shot = noise_theory(case, nf, z_abs)
    au_total = np.sqrt(th**2+(2.5e-15)**2+ven_au**2)
    write_csv("A_"+name+"_noise_theory", "analytical", (
        "Hz", "R3_A_sqrtHz", "OPA_model_in_A_sqrtHz", "OPA_macro_en_A_sqrtHz", "OPA_AU_en_A_sqrtHz",
        "OPA_AU_typical_100Hz_spot_A_sqrtHz_flat_scenario", "total_macro_estimate_A_sqrtHz",
        "total_AU_scenario_A_sqrtHz", "shot_0p1nA_A_sqrtHz", "shot_1nA_A_sqrtHz",
        "shot_10nA_A_sqrtHz", "output_noise_gain_magnitude",
        "total_plus_shot_0p1nA_A_sqrtHz", "total_plus_shot_1nA_A_sqrtHz", "total_plus_shot_10nA_A_sqrtHz"),
        zip(nf, th, curr, ven, ven_au, np.full(len(nf), 2.5e-15), total, au_total, *shot, ng_transfer,
            *(np.hypot(total, x) for x in shot)))
    above = np.flatnonzero(ven > np.hypot(th, curr))
    real_volt = np.linalg.norm(n[:, 6:], axis=1) / z_abs
    ratio = real_volt / ven
    real_above = np.flatnonzero(real_volt > np.hypot(n[:, 3], np.linalg.norm(n[:, 4:6], axis=1))/z_abs)
    return {"case": case_info(case), "voltage_noise_dominance_theory_Hz": float(nf[above[0]]) if len(above) else None,
            "voltage_noise_dominance_spice_Hz": float(nf[real_above[0]]) if len(real_above) else None,
            "voltage_contribution_spice_over_theory_at_100k": float(logat(nf, ratio, 1e5)),
            "thermal_spice_vs_theory_at_100Hz": float(logat(nf, n[:, 3]/z_abs, 100)/th[0]),
            "shot_at_0p1_1_10nA_A_sqrtHz": [float(x[0]) for x in shot],
            "voltage_exceeds_shot_0p1_1_10nA_Hz": [
                float(nf[idx[0]]) if len(idx:=np.flatnonzero(ven > x)) else None for x in shot]}


def module_a():
    nominal = Case()
    loads = [("open", nominal)] + [(f"cable_{c}pF", replace(nominal, cable_pF=c)) for c in (0, 50, 150)]
    dc_rows, trans_rows, responses = {}, {}, {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        dc_open = pool.submit(dc, nominal, "open")
        dc_loaded = pool.submit(dc, replace(nominal, cable_pF=0), "adc")
        tone_jobs = [pool.submit(tone, nominal, amp, hz) for amp, hz in ((10e-12, 50), (1e-9, 300), (1e-9, 1000))]
        ovs = pool.submit(transient, nominal, "overload", 0.1e-9, 200e-9, overload=True)
        load_jobs = [(name, case, pool.submit(ac_noise, case, "A_"+name, True)) for name, case in loads]
        step_jobs = [(f"{name}_{label}", pool.submit(transient, case, f"{name}_{label}", low, high))
                     for name, case in (loads[0], loads[2])
                     for label, low, high in (("0p1_to_1nA", .1e-9, 1e-9), ("1_to_10nA", 1e-9, 10e-9))]
        for name, case, pending in load_jobs:
            response = pending.result()
            responses[name] = response
            f, z, core, n, _ = response
            curves("A_"+name, case, response)
            results = integration_table(n, abs(z[0]))
            rms_hi = integrate(n[:, 0], n[:, 1], 250e3, 1e6)
            dc_rows[name] = {"case": case_info(case), "terminal": gain_metrics(f, z),
                             "opamp": gain_metrics(f, core), "integrated_noise": results,
                             "fraction_output_noise_variance_250kHz_to_1MHz": rms_hi**2/results[-1]["output_rms_V"]**2,
                             "slopes_dB_per_decade": {f"{a:g}-{b:g}Hz": float(
                                 (logat(f, 20*np.log10(abs(z)), b)-logat(f, 20*np.log10(abs(z)), a))
                                 / np.log10(b/a)) for a,b in ((1e3,1e4),(1e4,1e5),(1e5,1e6),(1e6,1e7))}}
        for name, job in (("open", dc_open), ("adc", dc_loaded)):
            samples, points, fit = job.result()
            dc_rows.setdefault(name, {})["dc"] = fit
            for suffix, rows in (("sweep", samples), ("requested_points", points)):
                write_csv(f"A_dc_{name}_{suffix}", "real_spice",
                          ("tunnel_current_A", "input_V", "opamp_V", "terminal_V"), rows)
        for name, job in [*step_jobs, ("overload", ovs)]:
            waves, metrics = job.result()
            write_csv("A_tran_"+name, "real_spice", ("time_s", "terminal_V", "opamp_V", "input_V"), waves)
            trans_rows[name] = metrics
        tones = [job.result() for job in tone_jobs]

    comparison = [noise_comparison(nominal, responses["open"], "cin_10pF")]
    for cap in (5, 20, 50, 100):
        case = replace(nominal, cin_pF=cap)
        response = ac_noise(case, f"A_noise_cin_{cap}", True)
        curves(f"A_cin_{cap}pF", case, response)
        comparison.append(noise_comparison(case, response, f"cin_{cap}pF"))
    af, az, _, an, _ = responses["open"]
    nf = an[:,0]
    _, _, _, _, total, _, _ = noise_theory(nominal,nf,logat(af,abs(az),nf))
    measured_dominance = [
        {"case": row["case"], "voltage_noise_dominance_Hz":row.pop("voltage_noise_dominance_spice_Hz")}
        for row in comparison]
    integrated = dc_rows["open"]["integrated_noise"]
    write_csv("A_nominal_integrated_noise", "real_spice", tuple(integrated[0]),
              (row.values() for row in integrated))
    write_json("A_tia", "real_spice", {"±rails_V": 15, "temperature_C": 25,
               "loads_and_dc": dc_rows, "step": trans_rows, "tone": tones,
               "weak_pulse":weak_pulse(nominal),"voltage_noise_dominance":measured_dominance,
               "signal_boundary": "Cpar is external to the TI macromodel; candidate ADC is linear 1 MΩ // board C65, no sampling",
               "overload_work_condition": "2 ms 200 nA pulse from 0.1 nA with imposed 50 ns rise/fall",
               "tone_work_condition": "1 nA bias, modulation amplitude above, leading four periods discarded"})
    write_json("A_analytical", "analytical", {"pole_Hz": 1/(2*np.pi*RF*CF),
               "intrinsic_R3_thermal_A_sqrtHz": np.sqrt(4*K*TEMPERATURE/RF),
               "shot_equal_resistor_thermal_at_A": 2*K*TEMPERATURE/(Q*RF),
               "nominal_current_at_phase1_12p23V_clamp_A": 12.23/RF,
               "input_offset_Vos_only_A": {"model": 39.2005e-6/RF, "AU_typical": 280e-6/RF, "AU_max": 500e-6/RF},
               "offset_voltage_plus_same_sign_ib_A": {"AU_typical_example": 280e-6/RF+2e-12,
                                                       "AU_bound_25C": 500e-6/RF+10e-12},
               "AU_en_extrapolation": "log interpolation at table spots, sqrt(1/f) from 1 to 10 Hz and constant above 10 kHz",
               "AU_in_extrapolation": "2.5 fA/sqrtHz flat sensitivity scenario from the datasheet 100 Hz spot, not specified elsewhere",
               "capacitance_comparisons": comparison,
               "shot_and_total_band_RMS_A_nominal": {
                   str(band): {str(it): {"shot_A":float(np.sqrt(2*Q*it*(band-1))),
                                          "total_with_circuit_model_A":integrate(nf,np.hypot(total,np.sqrt(2*Q*it)),1,band)}
                               for it in (.1e-9,1e-9,10e-9)} for band in BANDS},
               "alias_band": "250 kHz Nyquist illustration for a 500 kSPS case; no actual ADC/filter or aliased PSD assumed"})


def study_case(item):
    name, case = item
    f, z, core, n, op = ac_noise(case, "B_"+name)
    curves("B_"+name, case, (f, z, core, n, op))
    key = {"case_id": name, **case_info(case)}
    entry = {**key, **gain_metrics(f, z),
             "noise_100Hz_A_sqrtHz": float(logat(n[:, 0], n[:, 2], 100)),
             "noise_1Hz_100kHz_input_rms_A": integrate(n[:, 0], n[:, 2], 1, 1e5),
             "noise_1Hz_1MHz_input_rms_A": integrate(n[:, 0], n[:, 2], 1, 1e6),
             "noise_1Hz_1MHz_output_rms_V": integrate(n[:, 0], n[:, 1], 1, 1e6)}
    measured, reference = loop_metrics(case, name, op[1])
    entry.update(measured)
    if name.startswith("cf_"):
        wave, step = transient(case, "B_"+name, .1e-9, 1e-9)
        write_csv("B_"+name+"_step", "real_spice", ("time_s", "terminal_V", "opamp_V", "input_V"), wave)
        entry["step"] = step
    if name.startswith("rf_"):
        sweep, _, stats = dc(case, name)
        write_csv("B_"+name+"_saturation", "real_spice", ("tunnel_current_A", "input_V", "opamp_V", "terminal_V"), sweep)
        entry["dc"] = stats
    return entry, {**key, **reference}


def modules_bc():
    base = Case()
    cases = [(f"rf_{m}M", replace(base, rf_ohm=m*1e6, cin_pF=15)) for m in (10,50,100,500,1000)]
    cases += [(f"cf_{cf:g}p_cin_{ci}p", replace(base, cf_pF=cf, cin_pF=ci))
              for ci, cf in product((10, 50), (.2,.5,1,2,5,10,20))]
    cases += [(f"cin_{c}p", replace(base, cin_pF=c)) for c in (5,15,30,50,100,200,500)]
    cases += [(f"output_total_{c}p", replace(base, cable_pF=c-330)) for c in (330,480,1000,2000,5000)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        pairs = list(pool.map(study_case, cases))
    real, theory = zip(*pairs)
    write_json("B_tia_parameter_sweep", "real_spice", {"cases": [row for row in real if not row["case_id"].startswith("output_")],
               "note": "Rf/Cf alternatives are sensitivity cases; Cin is external; temperature 25 C"})
    write_json("C_tia_stability", "real_spice", {"cases": real, "probe": "Tian two-port voltage/current injection, zero DC drop",
               "frequency_Hz": [0.1, 1e8], "GM_null": "no negative-real-axis crossing within the scan"})
    write_json("C_tia_analytical", "analytical", {"cases": theory,
               "Aol": "116 dB AU typical, two poles fitted to 16 MHz unity and 75 degree approximate phase margin, constant 55 ohm output impedance used as sensitivity",
               "capacitance": "Cpar external plus vendor-model 7pF common-mode and 8pF differential at grounded IN+",
               "R2_short_counterfactual": "analytical only; ADC R23 still 0.470 ohm and C65 still 330 pF"})
    headers = ("case_id", "Rf_ohm", "Cf_pF", "external_Cin_pF", "cable_pF", "bandwidth_Hz", "peaking_dB",
               "fc_Hz", "PM_deg", "GM_dB", "noise_100Hz_A_sqrtHz", "noise_1Hz_1MHz_input_rms_A",
               "step_overshoot_pct", "saturation_positive_input_A", "saturation_negative_input_A")
    write_csv("BC_tia_sweep_summary", "real_spice", headers, (
        (*(row.get(key) for key in headers[:7]), *(row["loop"][key] for key in headers[7:10]),
         *(row[key] for key in headers[10:12]), row.get("step", {}).get("overshoot_pct"),
         *(row.get("dc", {}).get("limits", {}).get(label, {}).get("first_1pct_deviation_A")
           for label in ("positive_current", "negative_current")))
        for row in real))


if __name__ == "__main__":
    module_a()
    modules_bc()
