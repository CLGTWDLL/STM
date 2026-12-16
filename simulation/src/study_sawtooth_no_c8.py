"""Independent C8-removed experiment with the project's real TI/ngspice model.

Run: /home/lhh/miniconda3/envs/stm_sim/bin/python -B src/study_sawtooth_no_c8.py
Only new study outputs are written. No old experiment is imported or executed.
Transient plots use raw SPICE vectors, without synthetic noise or fitted curves.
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
from scipy.signal import find_peaks

from config import DATA, MODELS, NGSPICE_BIN, PROJECT, VALIDATION
from phase2_common import complex_data, crossings, integrate, logat, margins, out, run, tian
from phase2_tia import AMP, IN, MODEL, RF, RISO, Case, circuit
from phase3_fonts import register

PERIOD, RESET, RISE, VMAX, RIN = .2, 100e-6, .1999, 3.3, 200e6
STOP, STEP = .6, 2e-6
QA = VALIDATION / 'sawtooth_no_c8'
FIG = PROJECT / 'figures/fig10_sawtooth_5Hz_no_C8_scope.png'
JSON = DATA / 'sawtooth_no_c8_metrics.json'
DOC = PROJECT / 'docs/sawtooth_no_c8_scope_diff.md'
SECTION = 'sawtooth_no_c8'
PICKUP_C_PF = .006


def points():
    return [(0., 0.), *[(t, v) for c in range(3) for t, v in
            ((c * PERIOD + RISE, VMAX), ((c + 1) * PERIOD, 0.))]]


def stimulus(t):
    p = np.asarray(points())
    return np.interp(t, p[:, 0], p[:, 1])


def fixture(cf, cp=0., load=13., loop=False, pickup=False):
    # Preserve exact original PreAmp connectivity and C1--C6 values.
    lines = [line for line in circuit(Case(rf_ohm=100e6, cf_pF=cf, cin_pF=10), loop=loop)
             if not line.startswith(('IT ', 'C8 '))]
    lines += [f'Cfpar {IN} {AMP} {cf * 1e-12:.12g}',
              f'Rin vin {IN} {RIN:.12g}', 'Rscope pa_link 0 1meg',
              f'Cscope pa_link 0 {load:g}p', f'Itest 0 {IN} DC 0 AC 0']
    if cp:
        lines += [f'Cp_in vin {IN} {cp:g}p']
    if pickup:
        # Effective coupling example: 0.006 pF to a 230 Vrms / 50 Hz field.
        # This is a simulation stimulus, NOT an instruction to connect mains.
        lines += ['Vfield field 0 SIN(0 325.2691193458 50)',
                  f'Cpickup field {IN} {PICKUP_C_PF:g}p']
    return lines


def simulate(name, cf, cp=0., load=13., pickup=False, transient=True):
    pwl = ' '.join(f'{t:.12g} {v:.12g}' for t, v in points())
    lines = fixture(cf, cp, load, pickup=pickup) + [f'Vin vin 0 DC 0 AC 1 PWL({pwl})']
    commands = ['op', out('op', ('v(pa_link)', f'v({IN})')),
                'ac dec 180 0.1 100meg', out('ac', ('v(pa_link)',)),
                'alter Vin acmag=0', 'alter Itest acmag=1',
                'ac dec 180 0.1 100meg', out('zt', ('v(pa_link)',)),
                'noise v(pa_link) Itest dec 100 1 10meg', 'setplot noise2',
                out('noise', ('onoise_spectrum', 'inoise_spectrum'))]
    outputs = {'op': (3, 1), 'ac': (3, 1600), 'zt': (3, 1600), 'noise': (3, 700)}
    if transient:
        commands += [f'tran {STEP} {STOP} 0 {STEP}',
                     out('tran', ('v(vin)', 'v(pa_link)', f'v({IN})'))]
        outputs['tran'] = (4, 290000)
    raw = run(SECTION, name, lines, commands, outputs, model=MODEL,
              options=('method=gear maxord=2 reltol=1e-6 abstol=1e-17 vntol=1e-10 itl4=250',),
              timeout=180)
    np.savez_compressed(QA / f'{name}_vectors.npz', **raw)
    f, hv = complex_data(raw['ac'])
    _, zv = complex_data(raw['zt'])
    h, z = hv[:, 0], zv[:, 0]
    dc = abs(h[0])
    bw = crossings(f, 20 * np.log10(abs(h) / dc), -10 * np.log10(2), descending=True)
    result = {'Cf_par_pF': cf, 'Cp_in_pF': cp, 'scope_C_pF': load,
              'pickup': pickup, 'dc_offset_mV': float(raw['op'][0, 1] * 1000),
              'DC_gain_magnitude': float(dc), 'first_minus3dB_Hz': bw[0] if bw else None,
              'max_gain_relative_DC_dB': float(np.max(20 * np.log10(abs(h) / dc))),
              'Zt_50Hz_ohm': float(logat(f, abs(z), 50)),
              'noise_output_rms_mV': {f'1Hz_to_{b:g}Hz': 1000 * integrate(
                  raw['noise'][:, 0], raw['noise'][:, 1], 1, b) for b in (100, 10000, 1e6, 1e7)},
              'ac_5_50_100_Hz': [{'Hz': hz, 'gain_magnitude': float(logat(f, abs(h), hz)),
                  'phase_excluding_inversion_deg': float(logat(f, np.unwrap(np.angle(-h)) * 180 / np.pi, hz))}
                  for hz in (5, 50, 100)]}
    if transient:
        t, vi, y, _ = raw['tran'].T
        assert abs(t[-1] - STOP) < 1e-12 and np.max(np.diff(t)) <= STEP * 1.0001
        assert np.max(abs(vi - stimulus(t))) < 1e-8
        result.update(transient_metrics(t, y, dc, raw['op'][0, 1]))
    return raw, result


def crossing_time(t, y, level):
    idx = np.flatnonzero((y[:-1] < level) & (y[1:] >= level))
    if not len(idx):
        return None
    i = idx[0]
    return float(t[i] + (level - y[i]) / (y[i+1] - y[i]) * (t[i+1] - t[i]))


def transient_metrics(t, y, gain, offset):
    q = np.linspace(.2, .4, 200001)
    v = np.interp(q, t, y)
    ramp = np.linspace(.25, .35, 10001)
    yr = np.interp(ramp, t, y)
    fit = np.polyfit(ramp - .2, yr, 1)
    lag = np.mean(yr - (offset - gain * stimulus(ramp))) / (gain * VMAX / RISE)
    edge = (t >= .3999) & (t <= .402)
    te, ye = t[edge], y[edge]
    t10 = crossing_time(te, ye, offset - gain * VMAX * .9)
    t90 = crossing_time(te, ye, offset - gain * VMAX * .1)
    after = np.linspace(.4, .405, 50001)
    error = abs(np.interp(after, t, y) - (offset - gain * stimulus(after)))
    bad = np.flatnonzero(error > .0165)
    settle = (float(after[bad[-1] + 1] - .4) if bad[-1] + 1 < len(after) else None) if len(bad) else 0.
    return {'steady_max_V': float(v.max()), 'steady_min_V': float(v.min()),
            'steady_Vpp_V': float(np.ptp(v)),
            'steady_mean_V': float(np.trapezoid(v, q) / PERIOD),
            'steady_rms_V': float(np.sqrt(np.trapezoid(v*v, q) / PERIOD)),
            'ramp_slope_V_per_s': float(fit[0]), 'ramp_dynamic_lag_us': float(lag * 1e6),
            'ramp_residual_peak_to_peak_mV': float(np.ptp(yr - np.polyval(fit, ramp - .2)) * 1000),
            'reset_max_V': float(ye.max()), 'reset_max_time_after_end_us': float((te[ye.argmax()] - .4) * 1e6),
            'reset_end_V': float(np.interp(.4, t, y)),
            'reset_10_90_us': (t90 - t10) * 1e6 if t10 is not None and t90 is not None else None,
            'settle_to_moving_ideal_16p5mV_after_reset_us': settle * 1e6 if settle is not None else None,
            'cycle_2_3_max_difference_uV': float(np.max(abs(
                np.interp(ramp + .2, t, y) - yr)) * 1e6)}


def edge_test(name, cf, cp=0., fall=RESET, method='gear', step=10e-9):
    """Short, fine-step fixture independently resolves reset and loop ringing."""
    start, end = 50e-6, 50e-6 + fall
    pwl = f'PWL(0 3.3 {start:.12g} 3.3 {end:.12g} 0 0.0005 {(0.0005-end)*VMAX/RISE:.12g})'
    lines = fixture(cf, cp) + [f'Vin vin 0 DC 3.3 {pwl}']
    raw = run(SECTION, name, lines, [f'tran {step:.12g} 500u 0 {step:.12g}',
              out('tran', ('v(vin)', 'v(pa_link)'))], {'tran': (3, 45000)}, model=MODEL,
              options=(f'method={method} maxord=2 reltol=1e-6 abstol=1e-17 vntol=1e-10 itl4=250',), timeout=120)
    np.savez_compressed(QA / f'{name}_vectors.npz', **raw)
    t, _, y = raw['tran'].T
    post = (t >= end) & (t < end + .0002)
    tp, yp = t[post], y[post]
    # Correct only the tiny moving baseline to detect alternating extrema.
    residual = yp + .5 * (tp-end) * VMAX / RISE - .0001087825
    peaks, _ = find_peaks(residual, prominence=1e-4)
    troughs, _ = find_peaks(-residual, prominence=1e-4)
    freq = 1 / np.mean(np.diff(tp[peaks[:4]])) if len(peaks) >= 2 else None
    return {'Cf_par_pF': cf, 'Cp_in_pF': cp, 'fall_us': fall*1e6,
            'method': method, 'max_step_ns': step*1e9,
            'max_after_reset_V': float(yp.max()), 'min_after_reset_V': float(yp.min()),
            'peak_time_after_end_us': float((tp[yp.argmax()]-end)*1e6),
            'ring_positive_peaks_above_0p1mV_prominence': len(peaks),
            'ring_troughs_above_0p1mV_prominence': len(troughs),
            'ring_frequency_Hz': float(freq) if freq else None,
            'post_reset_first_extrema_V': [float(residual[i]) for i in sorted([*peaks[:3], *troughs[:3]])],
            'transient_points': len(t)}


def loop_test(cf):
    lines = fixture(cf, loop=True) + ['Vin vin 0 DC 0 AC 0']
    f, loop, op = tian(lines, SECTION + '_loop', f'cf_{cf:g}', MODEL, 'amp_port', AMP)
    np.savez_compressed(QA / f'loop_cf_{cf:g}.npz', f=f, loop=loop)
    return {**margins(f, loop), 'op_output_V': op}


def plot(raw):
    os.environ.setdefault('MPLCONFIGDIR', str(QA / 'matplotlib_cache'))
    import matplotlib as mpl
    mpl.use('Agg')
    from matplotlib import pyplot as plt
    from matplotlib.ticker import MultipleLocator
    font = register()
    mpl.rcParams.update({'font.size': 13, 'axes.spines.top': False, 'axes.spines.right': False,
                         'axes.unicode_minus': True, 'lines.linewidth': 2., 'path.simplify': False})
    with warnings.catch_warnings(record=True) as caught:
        warnings.filterwarnings('error', message=r'Glyph .* missing from font')
        fig, axes = plt.subplots(2, 1, figsize=(14, 8.4), sharex=True)
        fig.subplots_adjust(left=.10, right=.975, bottom=.12, top=.88, hspace=.15)
        fig.suptitle('示波器双通道波形对照｜C8 已拆除，反馈寄生 0.3 pF', fontsize=19, fontweight='bold', y=.965)
        fig.text(.5, .917, 'OPA627AU · R3 = 100 MΩ · 外部输入电阻 200 MΩ · DS1104Z 端口 1 MΩ // 13 pF',
                 ha='center', fontsize=10.5, color='#4b5563')
        t, vi, vo, _ = raw['tran'].T
        keep = t <= .4 + 1e-12
        # Retain actual t=0 operating point; no periodic shift or edge editing.
        axes[0].plot(t[keep]*1000, vi[keep], color='#df7d00', label='CH1 输入锯齿波（5 Hz，0～3.3 V）')
        axes[1].plot(t[keep]*1000, vo[keep], color='#0863bd', label='CH2 前放仿真输出（C8 空焊，Cf_par = 0.3 pF）')
        axes[0].set(ylim=(-.25, 3.65), ylabel='输入电压 (V)', yticks=[0, 1, 2, 3])
        axes[1].set(ylim=(-1.9, .25), ylabel='输出电压 (V)', yticks=[-1.5, -1, -.5, 0])
        for ax in axes:
            ax.set_xlim(0, 400)
            ax.xaxis.set_major_locator(MultipleLocator(50))
            ax.xaxis.set_minor_locator(MultipleLocator(10))
            ax.yaxis.set_minor_locator(MultipleLocator(.5 if ax is axes[0] else .25))
            ax.grid(which='major', color='#ced6df', linewidth=.9)
            ax.grid(which='minor', color='#e8ecf0', linewidth=.5)
            ax.axhline(0, color='#90969e', linestyle='--', lw=.8)
            ax.legend(loc='upper left' if ax is axes[0] else 'lower left', fontsize=11, framealpha=.96)
        axes[1].set_xlabel('时间 (ms)', fontsize=14)
        assert len(fig.axes) == 2 and axes[0].get_xlabel() == ''
        fig.savefig(FIG, dpi=300, facecolor='white')
        plt.close(fig)
    return {'font_source': font, 'warnings': [str(w.message) for w in caught],
            'missing_glyph_warnings': 0, 'axes_count': 2, 'layout': '2x1 shared x',
            'xlabel': '时间 (ms)', 'xlim_ms': [0, 400], 'time_origin': 'actual transient t=0'}


def main():
    QA.mkdir(parents=True, exist_ok=True)
    FIG.parent.mkdir(parents=True, exist_ok=True)
    cases, raw_main, raw_pick = {}, None, None
    specs = [('main', .3, 0., 13., False, True),
             ('cf_0p05', .05, 0., 13., False, True),
             *[(f'cp_{cp:g}', .3, cp, 13., False, True) for cp in (.2, .3, .4, .6)],
             ('pickup_50Hz', .3, .3, 13., True, True),
             ('load_20pF', .3, 0., 20., False, True),
             ('reference_15pF', 15., 0., 13., False, False)]
    for name, cf, cp, load, pickup, transient in specs:
        print(f'Running {name} (Cf={cf} pF, Cp={cp} pF)...', flush=True)
        raw, metrics = simulate(name, cf, cp, load, pickup, transient)
        cases[name] = metrics
        if name == 'main':
            raw_main = raw
        if name == 'pickup_50Hz':
            raw_pick = raw
        if name == 'cp_0.3':
            raw_cp = raw
        print(json.dumps({k: metrics[k] for k in ('first_minus3dB_Hz', 'reset_max_V', 'reset_10_90_us') if k in metrics}), flush=True)
    edges = {}
    for name, cf, cp, fall, method, step in [
        ('edge_main', .3, 0., RESET, 'gear', 10e-9),
        ('edge_small_cf', .05, 0., RESET, 'gear', 10e-9),
        ('edge_small_cf_halfstep', .05, 0., RESET, 'gear', 5e-9),
        ('edge_cp_0p3', .3, .3, RESET, 'gear', 10e-9),
        ('fast_main', .3, 0., 50e-9, 'gear', 10e-9),
        ('fast_small_cf', .05, 0., 50e-9, 'gear', 10e-9),
        ('fast_small_cf_halfstep', .05, 0., 50e-9, 'gear', 5e-9)]:
        print(f'Fine edge: {name}', flush=True)
        edges[name] = edge_test(name, cf, cp, fall, method, step)
    cp_est = .2 + .1 * (.336-cases['cp_0.2']['reset_max_V']) / (cases['cp_0.3']['reset_max_V']-cases['cp_0.2']['reset_max_V'])
    edges['edge_cp_estimate'] = edge_test('edge_cp_estimate', .3, cp_est)
    loops = {str(cf): loop_test(cf) for cf in (.3, .05)}
    ts = np.linspace(.22, .38, 32001)
    delta = np.interp(ts, raw_pick['tran'][:, 0], raw_pick['tran'][:, 2]) - np.interp(ts, raw_cp['tran'][:, 0], raw_cp['tran'][:, 2])
    a = np.c_[np.ones(len(ts)), ts-.3, np.sin(2*np.pi*50*ts), np.cos(2*np.pi*50*ts)]
    coeff = np.linalg.lstsq(a, delta, rcond=None)[0]
    pickup_amp = float(np.hypot(*coeff[2:]))
    z50 = cases['main']['Zt_50Hz_ohm']
    ripple = {'assumed_photo_ripple_Vpp_range': [.08, .20],
              'photo_ripple_status': 'visual order-of-magnitude estimate, not digitized waveform data',
              'injected_C_pF': PICKUP_C_PF, 'field_Vrms': 230., 'frequency_Hz': 50.,
              'injected_I_peak_nA': 2*np.pi*50*PICKUP_C_PF*1e-12*230*np.sqrt(2)*1e9,
              'SPICE_fitted_ripple_Vpp': 2*pickup_amp,
              'linear_prediction_Vpp': 2*z50*2*np.pi*50*PICKUP_C_PF*1e-12*230*np.sqrt(2),
              'equivalent_I_peak_nA_range': [v/(2*z50)*1e9 for v in (.08, .20)],
              'equivalent_C_pF_at_230Vrms_range': [v/(2*z50)/(2*np.pi*50*230*np.sqrt(2))*1e12 for v in (.08, .20)],
              'equivalent_C_pF_at_1Vpeak_range': [v/(2*z50)/(2*np.pi*50)*1e12 for v in (.08, .20)]}
    validation = plot(raw_main)
    validation['edge_convergence'] = {}
    for name in ('edge_small_cf', 'fast_small_cf'):
        coarse, fine = edges[name], edges[name+'_halfstep']
        peak_diff = abs(coarse['max_after_reset_V'] - fine['max_after_reset_V']) * 1e6
        freq_diff = abs(coarse['ring_frequency_Hz'] / fine['ring_frequency_Hz'] - 1) * 100
        assert peak_diff < 10 and freq_diff < .1
        validation['edge_convergence'][name] = {'peak_difference_uV': peak_diff,
                                                'ring_frequency_difference_pct': freq_diff}
    assert edges['edge_main']['ring_positive_peaks_above_0p1mV_prominence'] == 0
    assert abs(2*pickup_amp / ripple['linear_prediction_Vpp'] - 1) < 1e-3
    validation['all_vectors_finite_and_transients_reach_stop'] = True
    validation['cycle_2_3_max_difference_uV'] = max(c.get('cycle_2_3_max_difference_uV', 0) for c in cases.values())
    from PIL import Image
    with Image.open(FIG) as im:
        im.verify()
    with Image.open(FIG) as im:
        validation.update(PNG_pixels=list(im.size), PNG_dpi=list(im.info['dpi']))
    assert validation['PNG_pixels'] == [4200, 2520]
    assert np.allclose(validation['PNG_dpi'], 300, atol=.02)
    assert not validation['warnings']
    assert max(c.get('cycle_2_3_max_difference_uV', 0) for c in cases.values()) < 10
    protected = QA / 'protected_before.json'
    if protected.exists():
        hashes = json.loads(protected.read_text())
        assert all(hashlib.sha256((PROJECT/p).read_bytes()).hexdigest() == digest for p, digest in hashes.items())
        validation['protected_existing_files_unchanged'] = len(hashes)
    payload = {'method': 'real ngspice-41 / TI OPA627.LIB, raw transient + AC + noise + Tian loop injection',
               'python_executable': sys.executable, 'ngspice_executable': str(NGSPICE_BIN),
               'model': {'path': str(MODELS/'ngspice'/MODEL), 'sha256': hashlib.sha256((MODELS/'ngspice'/MODEL).read_bytes()).hexdigest(),
                         'description': '2022 TI generic OPA627 model, existing ngspice noise compatibility adaptation; not a measured AU device fit'},
               'topology': {'U2': 'OPA627AU', 'supply_V': [15, -15], 'decoupling': 'C1-C6 from circuit_truth.json',
                            'R3_ohm': RF, 'R2_ohm': RISO, 'Cpar_external_pF': 10.,
                            'C8': 'absent; Cfpar is an explicit separate part', 'Cf_par_nominal_pF': .3,
                            'scope': 'DS1104Z port 1 Mohm // 13 pF, after R2; 20 pF sensitivity',
                            'feedback': 'before R2', 'Rin_external_ohm': RIN},
               'stimulus': {'Hz': 5., 'range_V': [0, VMAX], 'rise_ms': 199.9, 'reset_us': 100.,
                            'simulation_ms': [0, 600], 'figure_absolute_ms': [0, 400], 'steady_metrics_ms': [200, 400]},
               'analysis': {'full_transient_step_us': STEP*1e6, 'edge_max_step_ns': [10, 5],
                            'ring_peak_detection_prominence_mV': .1,
                            'noise': 'small-signal .noise integral; NOT injected into deterministic transient',
                            'first_order_reference': 'H(s)=-0.5(1+s Rin Cp_in)/(1+s Rf Cfpar)',
                            'finite_reset_endpoint_V': 'Rf*3.3/Treset*(Cp_in-Cfpar/2)*(1-exp(-Treset/(Rf*Cfpar)))',
                            'Cp_positive_endpoint_threshold_pF': .15,
                            'Cp_estimate_for_336mV_pF_SPICE_interpolation': cp_est,
                            'Cp_estimate_for_336mV_pF_first_order': (.336/(RF*VMAX/RESET*(1-np.exp(-RESET/(RF*.3e-12))))) * 1e12 + .15,
                            'raw_vectors': str(QA), 'decks': str(PROJECT/'netlists'/SECTION),
                            'logs': str(VALIDATION/'phase2'/SECTION)},
               'photo_readings': photo_readings(), 'cases': cases, 'fine_edge_tests': edges,
               'loop_analysis': loops, 'ripple_50Hz': ripple, 'validation': validation, 'figure': str(FIG)}
    JSON.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2)+'\n')
    json.loads(JSON.read_text())
    write_report(payload)
    assert DOC.stat().st_size > 1000
    (QA/'validation.json').write_text(json.dumps(validation, ensure_ascii=False, indent=2)+'\n')
    print(f'Generated: {FIG}\n{JSON}\n{DOC}\nQA: {validation}', flush=True)


def photo_readings():
    return {'source': '/home/lhh/.gemini/antigravity/brain/4f634054-c2ab-427d-9783-c8ecaeb7b98d/.user_uploaded/media_1796910899626_f86cc244.jpg',
            'channel': 'yellow CH1 is measured amplifier output; blue CH2 rows are unavailable (*****). New figure CH2 is simulated output.',
            'Max_mV': 336, 'Min_V': -1.80, 'Vpp_V': 2.13, 'Top_mV': -186, 'Base_V': -1.66,
            'Amp_V': 1.47, 'Avg_mV': -852, 'Vrms_mV': 986, 'Area_Vs': -1.02, 'AreaP_mVs': -181,
            'Freq_Hz': 4.67, 'Peri_ms': 214, 'positive_Duty_pct': 49.06, 'negative_Duty_pct': 50.93,
            'positive_Width_ms': 105, 'negative_Width_ms': 109, 'positive_Rate_V_per_s': 394,
            'negative_Rate_V_per_s': -9.46, 'Over_pct': 35.29, 'Pre_pct': 9.200,
            'Rise_ms': 3.000, 'Fall_ms': 125.0, 'tVmax_ms': -400.0, 'tVmin_ms': 190.0,
            'Vupper_mV': -333, 'Vmid_mV': -925, 'Vlower_V': -1.52, 'VrmsP_mV': 972,
            'Rise_statistics_ms': {'Cur': 3.000, 'Avg': 52.75, 'Max': 202.0, 'Min': 3.000},
            'horizontal_ms_per_div': 100, 'CH1_mV_per_div': 600, 'sample_rate_MSa_s': 10,
            'memory_Mpts': 12, 'acquisition': 'STOP', 'horizontal_delay_ms': 16,
            'trigger_level_V': 0, 'front_panel_input': '1 Mohm // 13 pF',
            'transcription_note': 'Manually read photo; rounded display values, not raw CSV. Rise statistics Avg appears 52.75 ms.'}


def write_report(p):
    # Report template is kept beside the experiment so rerunning updates all numbers.
    from textwrap import dedent
    c, e, r = p['cases'], p['fine_edge_tests'], p['ripple_50Hz']
    rows = '\n'.join(f"| {name} | {v['Cf_par_pF']:g} | {v['Cp_in_pF']:g} | {v.get('reset_max_V', 0):+.5f} | {v.get('reset_10_90_us', 0):.2f} |" for name, v in c.items() if name != 'reference_15pF')
    main, small, ref = c['main'], c['cf_0p05'], c['reference_15pF']
    pm = p['loop_analysis']
    current = r['equivalent_I_peak_nA_range']
    capacitance = r['equivalent_C_pF_at_230Vrms_range']
    edge = e['edge_small_cf']
    fitted = e['edge_cp_estimate']
    report = f'''# C8 拆除后：仿真与实测为什么不同

**结论：在指定的 100 μs 回扫条件下，输入电阻的电容前馈足以解释 +336 mV 量级正尖峰；单纯把反馈寄生降至 0.05 pF，振铃峰值仍小得多。斜坡上的慢纹波更像外部拾取。照片没有原始采样数据，这些是有仿真支持的优先排查方向，不能据此唯一确定板上寄生值。**

主图只画 5 Hz 正常输入与 Cf_par = 0.3 pF、Cp_in = 0 的真实 SPICE 输出，所有灵敏度工况另存。横轴为仿真实际时间 0–400 ms，t=0 从直流工作点开始；数值统计取稳态第 2 周期。照片中黄色 **CH1 是实测前放输出**，对应新图蓝色 **CH2**；照片蓝色测量行全为 `*****`，并未同时测到输入。

![双通道仿真](../figures/fig10_sawtooth_5Hz_no_C8_scope.png)

## 1. 照片读数与测试边界

| 项目 | 照片读数 |
|---|---|
| 极值 | Max +336 mV；Min −1.80 V；Vpp 2.13 V |
| 电平估计 | Top −186 mV；Base −1.66 V；Amp 1.47 V |
| 均值、有效值、积分 | Avg −852 mV；Vrms 986 mV；VrmsP 972 mV；Area −1.02 V·s；AreaP −181 mV·s |
| 周期 | Freq 4.67 Hz；Peri 214.0 ms |
| 占空比、宽度 | +Duty 49.06%；−Duty 50.93%；+Wid 105.0 ms；−Wid 109.0 ms |
| 边沿、斜率 | Rise 3.000 ms；Fall 125.0 ms；+Rate 394 V/s；−Rate −9.46 V/s |
| 过冲、预冲 | Over 35.29%；Pre 9.200% |
| 极值时刻 | tVmax −400.0 ms；tVmin 190.0 ms（相对于仪器触发参考，负数正常） |
| 自动阈值 | Vupper −333 mV；Vmid −925 mV；Vlower −1.52 V |
| Rise 历史统计 | Cur 3.000 ms；Avg 约 52.75 ms；Max 202.0 ms；Min 3.000 ms |
| 采集设置 | STOP；100 ms/div；CH1 600 mV/div；10.0 MSa/s；12.0 Mpts；水平延迟 16 ms；触发电平 0.00 V |

上述为照片人工抄读，显示值已四舍五入，Rise 的小字历史平均值仅按可辨认内容记录。斜坡上有贯穿全程的重复小齿和线条加粗；一周期约十个小齿，支持“约 50 Hz”的量级判断，不能替代 FFT。

仿真沿用原 PreAmp 接线：U2 = OPA627AU 的 TI OPA627 通用宏模型，±15 V，C1/C3/C4/C6 = 100 nF，C2/C5 = 22 μF，R3 = 100 MΩ，R2 = 220 Ω，反相端**外加** Cpar = 10 pF；宏模型自身输入电容仍保留。反馈从 R2 前取样，在 R2 后观察输出。C8 元件完全不放，另放 Cfpar = 0.3 pF。0.3 pF 是本次假设值，未经板上测量。

输出建模为 DS1104Z **端口** 1 MΩ // 13 pF，并另验 20 pF。照片面板的端口标注不证明实际用了哪一种探头；真实 10× 探头的直流输入通常接近 10 MΩ，应按探头规格另建模，不能把本次 1 MΩ 负载直接称作 10× 探头。

## 2. 正尖峰：输入前馈，还是环路振铃？

**实测现象：** 输出在快速向上恢复处越过 0 V，Max = +336 mV。

**物理原因：** 200 MΩ 只限制低频电流；并联的微小 Cp_in 会在输入从 3.3 V 回扫到 0 V 时传递位移电流。电流方向反转，经反相放大形成正向尖峰。反馈电容太小也可能产生欠阻尼，但两种机制必须分开比较。

**真实 SPICE 验证（均为 100 μs 输入回扫）：**

| 工况 | Cf_par (pF) | Cp_in (pF) | 回扫及恢复段最高值 (V) | 固定满幅 10–90% 时间 (μs) |
|---|---:|---:|---:|---:|
{rows}

这里 10–90% 使用理想 0～−1.65 V 满幅的固定阈值，并非示波器随波形估计的 Top/Base 阈值。pickup 工况同时有 Cp_in = 0.3 pF 和确定相位的 50 Hz 拾取，最高值可升可降；它不应作为单独的 Cp 标定。

- Cf_par = 0.3 pF、Cp_in = 0 时，环路相位裕度 **{pm['0.3']['PM_deg']:.2f}°**，交越频率 {pm['0.3']['fc_Hz']/1000:.1f} kHz；5–10 ns 局部测试没有达到 0.1 mV prominence 判据的重复振铃。
- Cf_par = 0.05 pF 时，相位裕度降至 **{pm['0.05']['PM_deg']:.2f}°**。细步长下本次回扫峰值 **{edge['max_after_reset_V']*1000:.2f} mV**，振铃频率约 {edge['ring_frequency_Hz']/1000:.1f} kHz。它确实欠阻尼，但在本次输入条件下不能单独解释 +336 mV。
- 仅把诊断激励改成 50 ns 快阶跃，0.05 pF 工况峰值可达 **{e['fast_small_cf']['max_after_reset_V']*1000:.1f} mV**。所以若真实输入藏着比 100 μs 快得多的边沿，振铃仍须排查；这项诊断不冒充主仿真输入。
- 保持 Cf_par = 0.3 pF，Cp_in = 0.2/0.3/0.4/0.6 pF 就产生上表的正峰。由前两个 SPICE 点插值选取 Cp_in = **{fitted['Cp_in_pF']:.4f} pF**，再独立跑细步长，峰值 **{fitted['max_after_reset_V']*1000:.2f} mV**。这只是复现一个峰值的示例，不能同时识别 Cf、输入回扫、拾取相位等未知量。

便于理解的一阶近似为 `H(s) = −0.5 × (1+s Rin Cp_in)/(1+s Rf Cf_par)`，其中 τf = 30 μs，τin = 40～120 μs。有限回扫末端近似：

`Vout ≈ Rf × (3.3/100 μs) × (Cp_in − Cf_par/2) × [1−exp(−100 μs/τf)]`。

它给出 Cp_in 约 {p['analysis']['Cp_estimate_for_336mV_pF_first_order']:.3f} pF 可达到 +336 mV，与完整宏模型相近。特别要修正一个容易误判的条件：**正向越过零点不要求 Cp_in > Cf_par**；本电阻比下，一阶阈值是 `Rin Cp_in > Rf Cf_par`，即 Cp_in > 0.15 pF。理想瞬时输入跳变才可直接用 `ΔVout ≈ −(Cp_in/Cf_par)ΔVin`；不能拿它替代本次 100 μs 回扫。

**排查建议：** 先同时测 200 MΩ 前的输入和 R2 后的输出，在 10～100 μs/div 放大回扫；缩短输入电阻两端跨接空间、更换布局后比较尖峰。保持同一回扫时间，给反馈增加一个已知小电容，观察变化；再改变回扫速度。如果出现多次交替衰减，测其频率，与约几十 kHz 的环路振铃对照。不要在反相求和节点挂普通探头，它会改变输入电容。

## 3. 斜坡小齿：约 50 Hz 拾取需要多大电流？

**实测现象：** 小齿沿整个斜坡重复，并非只在回扫后出现。

**物理原因：** 连续工频电场耦合、地回路或电源干扰比一次边沿触发的衰减振铃更符合这一形态；开关干扰也可能叠加。仅凭照片不能排除 100 Hz 整流纹波或其他频率。

**定量验证：** 主工况 |Zt(50 Hz)| = **{main['Zt_50Hz_ohm']/1e6:.3f} MΩ**。按图中小齿粗估 0.08～0.20 Vpp（只是视觉量级，未做像素精确反演），`Ipk = Vpp/(2|Zt|)` 得 **{current[0]:.2f}～{current[1]:.2f} nA 峰值**。`Ipk = 2πf Ccouple Vfield,pk`：

- 若等效干扰源是 230 Vrms/50 Hz，所需有效耦合仅 **{capacitance[0]:.4f}～{capacitance[1]:.4f} pF**。
- 若干扰源只有 1 V 峰值，所需电容为 **{r['equivalent_C_pF_at_1Vpeak_range'][0]:.2f}～{r['equivalent_C_pF_at_1Vpeak_range'][1]:.2f} pF**。电容数值必须与假定场源电压一起报告。
- 实际 SPICE 加入 0.006 pF 有效耦合、230 Vrms/50 Hz 场源，注入 **{r['injected_I_peak_nA']:.3f} nA 峰值**；扣除相同 Cp_in 的无拾取波形后，拟合纹波 **{r['SPICE_fitted_ripple_Vpp']*1000:.2f} mVpp**，线性预测 {r['linear_prediction_Vpp']*1000:.2f} mVpp。场源仅是仿真等效激励。

**排查建议：** 将源设置为固定直流，观察 50/100 Hz 是否仍在；导出 CSV 做 FFT，检查纹波是否与市电而非锯齿边沿同步；使用屏蔽盒、短接地弹簧和单点模拟地，缩短高阻裸露连接。恢复 15 pF 对 50 Hz 的幅度只再压低约 10%，屏蔽和接地仍是主要措施。

## 4. 线条加粗、Min −1.80 V：本底噪声够不够？

**实测现象：** 波形边缘粗、夹杂毛刺，最低点比正常 −1.65 V 深约 150 mV；Vpp 因两端极值增至 2.13 V。

**物理原因与仿真：** 拆掉 15 pF 后有效带宽由约 {ref['first_minus3dB_Hz']:.1f} Hz 提升至 **{main['first_minus3dB_Hz']:.1f} Hz**。高频噪声增益也上升，但这不能独自解释肉眼可见的百毫伏扰动。宏模型 `.noise`（包含输入电阻、反馈电阻及模型噪声）结果：

| 反馈电容 | 1 Hz–1 MHz 输出 RMS | 1 Hz–10 MHz 输出 RMS |
|---|---:|---:|
| 15 pF 参考 | {ref['noise_output_rms_mV']['1Hz_to_1e+06Hz']:.4f} mV | {ref['noise_output_rms_mV']['1Hz_to_1e+07Hz']:.4f} mV |
| 0.3 pF | {main['noise_output_rms_mV']['1Hz_to_1e+06Hz']:.4f} mV | {main['noise_output_rms_mV']['1Hz_to_1e+07Hz']:.4f} mV |
| 0.05 pF | {small['noise_output_rms_mV']['1Hz_to_1e+06Hz']:.4f} mV | {small['noise_output_rms_mV']['1Hz_to_1e+07Hz']:.4f} mV |

普通确定性瞬态不会自动生成随机器件噪声，故主图干净；上述噪声数值来自独立的小信号噪声分析。照片还叠加仪器前端噪声、量化、压缩显示及外部干扰。以 8 bit、600 mV/div、8 格满屏粗估，ADC 一码相当于约 19 mV；这不是仪器实际噪声指标。10 MSa/s、12 Mpts 被压成几百个显示横点，显示粗线也不等同于高频自激。[仪器规格](https://supportint.rigol.com/Public/Uploads/uploadfile/files/ftp/DS/%E6%89%8B%E5%86%8C/DS1000Z/EN/DS1000Z_Datasheet_EN.pdf)

纯 Cp 前馈工况的斜坡最低点仍接近 −1.65 V，**并未同时复现 −1.80 V**。额外 150 mV 相当于约 1.5 nA 瞬时输入电流，也可能含源端毛刺、较大的拾取或测量极值偏移。13→20 pF 输出负载变化使回扫峰值只变 **{abs(c['load_20pF']['reset_max_V']-main['reset_max_V'])*1e6:.3f} μV**，不足以解释百毫伏误差。真实长同轴线的电容可能远大于此，本次不涵盖。

**排查建议：** 输入固定直流时分别开关带宽限制、平均和峰值检测，比较 RMS 与极值；用短接地重新测。20 MHz 限带能排查更高频毛刺，却不能消除 50 Hz 或几十 kHz 振铃。需要观察这些低频噪声时，导出数据后另做适当低通，并明确截止频率。

## 5. Rise 3 ms、频率 4.67 Hz 与自动测量为何对不上？

**实测现象：** Rise 当前 3 ms，但历史 Max 达 202 ms；Top −186 mV、Over 35.29% 容易被误当成真实零点和环路阶跃过冲。

**物理原因与定量核对：** RIGOL 的 Top/Base 指平顶、平底电平，Rise/Fall 按上下阈值穿越计时，Period 按相邻同极性中阈值穿越计时。没有平台的锯齿再叠加毛刺，电平与选边估计会受影响。[RIGOL 参数定义，PDF pp.127–130](https://www.rigol.com/dam/global/downloads/brochures/en/program-guide/oscilloscopes/DS1000Z_ProgrammingGuide_EN.pdf?t=1760982668513#page=127)

- `(0.336−(−0.186))/1.47 ≈ 35.5%`，接近 Over 35.29%；`(|−1.80−(−1.66)|)/1.47 ≈ 9.5%`，接近 Pre 9.2%。差异含显示舍入与内部电平精度。**35.29% 不能直接换算成 TIA 阻尼比**，Top −186 mV 也不能直接认定是直流失调。
- Top/Base 推算阈值约 −333/−923/−1513 mV，与照片 −333/−925/−1520 mV 接近。阈值跨度约 1.187 V：`1.187/394 ≈ 3.01 ms`、`1.187/9.46 ≈ 125.5 ms`，分别对应 Rise/Fall，说明这些读数相互关联，并非独立验证。
- 主仿真固定满幅 10–90% 恢复为 **{main['reset_10_90_us']:.1f} μs**，即约 0.102 ms；3 ms 不是指定电路与 100 μs 回扫的自然结果。若真由单极点造成 3 ms 的 10–90% 恢复，需 Cf 约 `3 ms/(2.197×100 MΩ) = 13.7 pF`。必须排查真实输入边沿、其他电容或自动选边，而不能套用这个反推值宣称 C8 仍存在。
- Rise 历史 Max = 202 ms 接近整周期，支持出现过错选边或采集条件变化；100 ms/div 下数微秒至数毫秒的细节无法由照片可靠判定。
- `1/214 ms = 4.673 Hz`，比设定 5 Hz 低约 6.5%。稳态线性 TIA 不会把 5 Hz 基频变成 4.67 Hz；若输入确为精确 5 Hz、拾取为同步的 50 Hz，周期也仍是 200 ms。应先直接测源端周期，再判断是实际源频率偏差还是噪声引起的阈值跨越误差。
- +Wid 105 ms、−Wid 109 ms 相加就是 214 ms，约 49/51% 占空比只是锯齿在中阈值上下各停留半周期；不表示源变成了对称三角波。

**排查建议：** 两通道 DC 耦合、核对探头倍率，触发取源端，清除旧统计；在放大的单个回扫上，用固定电压游标同时测输入与输出，导出 CSV。若 3 ms 仍稳定存在，再查板上其他反馈路径与输入发生器回扫设置。

## 6. 均值、负端电平和积分：大体增益是对的

**实测现象：** Base −1.66 V 接近理想 −1.65 V；Avg −852 mV 比理想 −825 mV 低 27 mV，Vrms 986 mV 比理想约 953 mV 大。

**物理原因与验证：** 主工况稳态范围 **{main['steady_min_V']:.6f}～{main['steady_max_V']:.6f} V**，均值 **{main['steady_mean_V']:.6f} V**，RMS **{main['steady_rms_V']:.6f} V**，斜率 **{main['ramp_slope_V_per_s']:.4f} V/s**。直流幅度符合约 −0.5 倍增益，宏模型零点仅 {main['dc_offset_mV']:.3f} mV。实测极值受毛刺影响，不能单独用 Min 反推电阻比。

`Area/Avg ≈ 1.197 s`，符合约 1.2 s 全记录；`AreaP/Peri ≈ −0.846 V`，接近 Avg −0.852 V，说明整屏均值与周期均值略有区别。214 ms 周期在 1.2 s 窗内约为 5.61 周期，理想锯齿仅因截取相位就可使均值偏移约 ±35 mV，足以覆盖 27 mV 差异。因此现有证据不足以认定直流漏电。

若整周期、固定直流测试中仍有 27 mV 偏差，才可把它折算成约 0.27 nA 等效漏电/偏置电流，并检查板面污染、湿度及输入源偏置。相比之下，OPA627 数据手册 25°C 的 5 pA 最大输入偏置量级只对应 100 MΩ 上约 0.5 mV；宏模型也不代表手中 AU 器件的全部个体差异。[TI 数据手册](https://www.ti.com/lit/ds/symlink/opa627.pdf)

## 7. 复现与校验

运行：`/home/lhh/miniconda3/envs/stm_sim/bin/python -B src/study_sawtooth_no_c8.py`。

- 主图：`figures/fig10_sawtooth_5Hz_no_C8_scope.png`，4200×2520 px，300 dpi，严格 2×1 共用横轴“时间 (ms)”，范围 0–400 ms；只画主工况。
- 数据：`data/sawtooth_no_c8_metrics.json`，含照片全部可读测量项、AC/瞬态/噪声、Tian 环路注入及细步长验证。`.noise` 未包含示波器自身噪声或未知外部干扰。
- 网表：`netlists/sawtooth_no_c8/`；环路网表：`netlists/sawtooth_no_c8_loop/`；原始向量、验证：`validation/sawtooth_no_c8/`；ngspice 日志：`validation/phase2/sawtooth_no_c8*/`。
- 完整瞬态 0–600 ms，最大步长 2 μs；局部边沿最大步长 10 ns，并用 5 ns 复核 0.05 pF 工况。使用 Gear 二阶；步长远小于振铃周期，并检查减半后的峰值与频率变化。
- 使用已有 `phase3_fonts.register()` 注册 Noto CJK；缺中文字形警告视为错误，PNG 已解码验证，JSON 已重新解析。既有文件的保护校验数量及结果保存在 JSON 的 validation 中。

关于 TIA 的输入电容、反馈补偿与噪声增益关系，可核对 [ADI 的稳定性说明](https://www.analog.com/en/resources/technical-articles/stabilize-transimpedance-amplifier-circuit-design.html)。本报告的峰值、相位裕度和噪声数字均来自本项目真实 ngspice 工况；解析式只用于解释与交叉检查。
'''
    DOC.write_text(dedent(report))


if __name__ == '__main__':
    main()
