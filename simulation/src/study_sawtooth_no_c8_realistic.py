"""Independent, explicit parasitic fixture; all plotted voltages come from ngspice.

Run with /home/lhh/miniconda3/envs/stm_sim/bin/python -B src/study_sawtooth_no_c8_realistic.py
No previous study is imported or executed. Assumed fixture values are not measurements.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import warnings

sys.dont_write_bytecode = True
import numpy as np

from config import PROJECT, NGSPICE_BIN

NAME = 'sawtooth_no_c8_realistic'
QA = PROJECT / 'validation' / NAME
DECKS = PROJECT / 'netlists' / NAME
FIG = PROJECT / 'figures/fig11_sawtooth_5Hz_no_C8_realistic_scope.png'
METRICS = PROJECT / 'data/sawtooth_no_c8_realistic_metrics.json'
DOC = PROJECT / 'docs/sawtooth_no_c8_realistic_model.md'
MODEL = PROJECT / 'models/ngspice/OPA627.LIB'
PERIOD, RESET, VMAX = .2, 100e-6, 3.3
RISE = PERIOD - RESET
SOURCES = {
    'TI': 'https://www.ti.com/lit/ds/symlink/opa627.pdf',
    'leakage': 'https://www.analog.com/en/resources/technical-articles/signal-conditioning-for-high-impedance-sensors.html',
    'resistor_model': 'https://www.vishay.com/docs/60107/freqresp.pdf',
    'RIGOL': 'https://www.rigol.com/dam/global/downloads/brochures/en/program-guide/oscilloscopes/DS1000Z_ProgrammingGuide_EN.pdf',
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def protected():
    """Hash existing study files, including all Phase 1--3 files, without writes."""
    excluded = {FIG, METRICS, DOC, Path(__file__).resolve()}
    files = [p for folder in ('src', 'data', 'docs', 'figures', 'models', 'netlists')
             for p in (PROJECT / folder).rglob('*') if p.is_file()
             and '__pycache__' not in p.parts and p not in excluded and DECKS not in p.parents]
    files += list(PROJECT.glob('run_phase*.sh'))
    return {str(p.relative_to(PROJECT)): sha(p) for p in files}


def parameters():
    rows = []

    def add(ref, value, unit, nodes, category, basis, effect):
        rows.append(dict(ref=ref, value=value, unit=unit, nodes=nodes,
                         basis_category=category, physical_basis=basis, waveform_effect=effect))

    standard, platform = '标准物理估计（非器件保证值）', '按实测平台条件设定的量级（未实测）'
    add('R3', 100e6, 'ohm', 'INPUT OUT', '原电路标称', '项目 circuit_truth.json：Ohmite HVC0603T1006FET；按标称，不拟合公差。', '约 −0.5 倍低频增益。')
    add('R2', 220, 'ohm', 'OUT pa_link', '原电路标称', '原板输出隔离电阻，反馈取自 R2 之前。', '隔离输出电缆及示波器电容。')
    add('Cf_par', .3e-12, 'F', 'INPUT OUT', standard,
        '0603 电阻端电极、焊盘、走线和 C8 空焊盘的合计有效跨反馈电容；0.3 pF 为布局估计，不能声称裸 0603 固有电容都为此值。', 'Rf×Cf≈30 µs；控制回扫响应与高频稳定性。')
    add('R_leak_fb', 20e9, 'ohm', 'INPUT OUT', platform,
        '未屏蔽裸板残留物的保守情景；20 GΩ 位于用户指定的 10–50 GΩ 范围，并非绝缘测试结果。', 'Rf 有效值降至约 99.50 MΩ，使斜坡幅度略减。')
    add('R_leak_gnd', 50e9, 'ohm', 'INPUT bg', platform,
        '板面高阻节点到本地地的表面绝缘路径；虚地端压差很小。', '对 DC 极小，不应按 15 V/50 GΩ 误算此支路。')
    for ref, value, rail in [('R_leak_p', 5e12, 'p15'), ('R_leak_n', 6e12, 'n15')]:
        add(ref, value, 'ohm', f'INPUT {rail}', platform,
            '电源轨通常比相邻反馈焊盘远，采用数 TΩ 微弱漏电；+15 V 约 +3 pA、−15 V 约 −2.5 pA，净约 +0.5 pA。', '净漏电仅约 −0.05 mV 输出偏置，不用它拟合数十 mV 偏差。')
    add('Cpar', 12e-12, 'F', 'INPUT bg', standard,
        'PCB 焊盘、U3 触点及短引线合计 10–15 pF 内取 12 pF；不含另列的杜邦线电容，也不重复加入宏模型内部输入电容。', '提高噪声增益，影响稳定性；不直接制造 50 Hz 干扰。')
    add('R_in', 200e6, 'ohm', 'vin in_remote', '外部测试电阻标称', '按标称 200 MΩ；安装位置假设为发生器侧、长高阻输入线之前。', '与 R3 决定 −0.5 倍增益。')
    add('Cp_in', .275e-12, 'F', 'vin in_remote', standard,
        '插件高阻电阻体、端帽与安装引线之间的有效并联电容；在用户给定 0.25–0.30 pF 区间取中值。具体型号未知，非手册典型值。', '100 µs 快速回扫产生电容前馈与正尖峰。')
    for tag, a, b in [('sig', 'in_remote', 'INPUT'), ('out', 'pa_link', 'scope'),
                       ('gnd', 'bg', '0'), ('pwr_p', 'supply_p', 'p15'), ('pwr_n', 'supply_n', 'n15')]:
        add(f'R_{tag}', .4, 'ohm', f'{a} {tag}_mid', platform,
            '假设约 20 cm 杜邦跳线，细铜线电阻约数十 mΩ，叠加 DSUB、杜邦端子及接触电阻后按总计 0.4 Ω；不是杜邦线统一规格。', '有限信号/电源/地回流压降。')
        add(f'L_{tag}', 200e-9, 'H', f'{tag}_mid {b}', standard,
            '20 cm、线半径约 0.15 mm，直导线部分电感 L≈μ0l/(2π)[ln(2l/r)−1]≈0.28 µH；邻近回线降低有效值，取 0.2 µH，未测互感。', '作用集中在快速边沿；50 Hz 电抗仅约 63 µΩ。')
    for ref, a, b, val in [('C_sig_remote', 'in_remote', '0', 15e-12),
                           ('C_sig_board', 'INPUT', 'bg', 15e-12),
                           ('C_out_remote', 'scope', '0', 15e-12),
                           ('C_out_board', 'pa_link', 'bg', 15e-12),
                           ('C_gnd_env', 'gnd_mid', '0', 30e-12),
                           ('C_pwr_p', 'p15', 'bg', 30e-12),
                           ('C_pwr_n', 'n15', 'bg', 30e-12)]:
        add(ref, val, 'F', f'{a} {b}', platform,
            '信号及输出各用 π 型两端 15 pF，总计 30 pF；涵盖 DSUB、端子及线对回线/环境耦合。电源线各 30 pF、地线对仪器地 30 pF；几何未知，不做电磁提取。', '输入电容负载或输出容性负载；避免把同一线间电容重复计算为对地电容。')
    add('Cpickup', .009e-12, 'F', 'field INPUT', platform,
        '220 Vrms/50 Hz 等效空间场源至裸露节点的有效耦合，取用户指定 0.007–0.010 pF 中的 0.009 pF。C≈ε0A/d，例如 A≈1 cm²、d≈10 cm 得 0.0089 pF；此式仅量级校验，不代表实际均匀平板几何。', '约 0.88 nA 峰值工频位移电流，产生约 0.175 Vpp 基波纹波。')
    for ref, value, unit, nodes, basis in [
        ('Vfield50', 220, 'Vrms', 'field50 0', '主等效场源，峰值 220√2 V，50 Hz，相位 0°。'),
        ('Vfield100', 22, 'Vrms', 'field100 field50', '100 Hz 等效局部场分量，主场电压的 10%，相位 0°。'),
        ('Vfield150', 11, 'Vrms', 'field field100', '150 Hz 等效局部场分量，主场电压的 5%，相位 0°。')]:
        add(ref, value, unit, nodes, platform, basis + ' 三个独立正弦电压源串联后仅经同一 Cpickup 耦合；不是 Python 叠加。谐波和相位是假设，未从照片识别。', '50/100/150 Hz 连续波浪；谐波电流比为 1:0.20:0.15。')
    for ref, val, unit in [('Rscope', 1e6, 'ohm'), ('Cscope', 13e-12, 'F'), ('Cprobe', 100e-12, 'F')]:
        add(ref, val, unit, 'scope 0', '端口标称' if ref != 'Cprobe' else platform,
            '采用直连/1× 测量情景：仪器端口 1 MΩ // 13 pF，外接约 1 m 测量同轴另加 100 pF；照片未给出探头倍率。不是 10× 探头模型。', 'R2 后加载；测量参考地为仪器 0 节点。')
    truth = json.loads((PROJECT / 'data/circuit_truth.json').read_text())['boards']['PreAmp']['components']
    for i in range(1, 7):
        ref = f'C{i}'
        val = 22e-6 if i in (2, 5) else 100e-9
        rail = 'p15' if i <= 3 else 'n15'
        add(ref, val, 'F', f'{ref}_cap bg', '原电路标称',
            f"circuit_truth.json：{truth[ref]['Value']}，保留 C1–C6 原有电容和电源/本地地连接。", '本地去耦，瞬态回流经本地地与杜邦地线。')
        add(f'RESR_{ref}', .05 if i in (2, 5) else .04, 'ohm', f'{rail} {ref}_esr', standard,
            'MLCC 的 ESR 量级估计；22 µF 未额外施加未知 DC 降额。', '去耦非理想损耗。')
        add(f'LESL_{ref}', 1e-9 if i in (2, 5) else .8e-9, 'H', f'{ref}_esr {ref}_cap', standard,
            '0603/0805 本体与短焊盘环路约 1 nH 的量级。', '去耦高频串联电感。')
    return rows


PARAMETERS = parameters()


def saw(t):
    phase = np.remainder(np.asarray(t), PERIOD)
    return np.where(phase <= RISE, VMAX * phase / RISE,
                    VMAX * (PERIOD - phase) / RESET)


def netlist(origin=0., stop=.6, step=2e-6, field=True, rail_leak=True, transient=True):
    lines = ['Independent realistic C8-removed OPA627 fixture',
             f'.include "{MODEL}"', '.temp 25',
             '.options method=gear maxord=2 reltol=1e-4 abstol=1e-16 vntol=1e-8 gmin=1e-15 itl1=500 itl2=500 itl4=300',
             '* bg = board ground; 0 = instrument/supply star ground.',
             '* Nominal and estimated fixture parameters: see generated JSON/Markdown.',
             'VP supply_p 0 15', 'VN supply_n 0 -15',
             'XU2 bg INPUT p15 n15 OUT OPA627', '* C8 removed; Cf_par is separate.']
    for p in PARAMETERS:
        ref = p['ref']
        if ref.startswith('Vfield'):
            hz = int(ref.removeprefix('Vfield'))
            amplitude = p['value'] * np.sqrt(2) if field else 0.
            lines += [f"{ref} {p['nodes']} SIN(0 {amplitude:.15g} {hz} 0 0 {360*hz*origin:.12g})"]
        elif not rail_leak and ref in ('R_leak_p', 'R_leak_n'):
            continue
        else:
            lines += [f"* {p['basis_category']}: {ref}", f"{ref} {p['nodes']} {p['value']:.15g}"]
    knots = [origin, origin+stop]
    for k in range(5):
        knots.extend(t for t in (k*PERIOD, k*PERIOD+RISE) if origin < t < origin+stop)
    pts = sorted(set(knots))
    pwl = ' '.join(f'{t-origin:.15g} {float(saw(t)):.15g}' for t in pts)
    lines += [f'Vin vin 0 DC {float(saw(origin)):.15g} PWL({pwl})', '.control',
              'set numdgt=16', 'set wr_singlescale', 'set wr_vecnames',
              'op', 'wrdata op.dat v(scope) v(INPUT) v(bg) v(p15) v(n15) i(VP) i(VN)']
    if transient:
        lines += [f'tran {step:.15g} {stop:.15g} 0 {step:.15g}',
                  'wrdata tran.dat v(vin) v(scope) v(INPUT) v(bg) v(OUT)']
    return '\n'.join([*lines, 'quit', '.endc', '.end', ''])


def simulate(name, **kwargs):
    folder = DECKS / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / '.spiceinit').write_text('set ngbehavior=ps\n')
    deck = folder / 'bench.cir'
    deck.write_text(netlist(**kwargs))
    print(f'Running ngspice: {name}', flush=True)
    with (folder / 'ngspice.log').open('w') as log:
        result = subprocess.run([str(NGSPICE_BIN), '-b', deck.name], cwd=folder,
                                stdout=log, stderr=subprocess.STDOUT, timeout=240)
    logtext = (folder / 'ngspice.log').read_text()
    if result.returncode or re.search(r'(?im)^\s*(error\b|fatal\b|doanalyses:)|simulation\(s\) aborted', logtext):
        raise RuntimeError(f'ngspice failed: {folder / "ngspice.log"}')
    vectors = {'op': np.loadtxt(folder / 'op.dat', skiprows=1, ndmin=2)}
    op = vectors['op']
    assert op.shape == (1, 8) and np.isfinite(op).all()
    assert abs(op[0, 1] + .4975*float(saw(kwargs.get('origin', 0.)))) < .01
    assert abs(op[0, 2]) < .001
    assert 14.9 < op[0, 4] < 15.1 and -15.1 < op[0, 5] < -14.9
    if kwargs.get('transient', True):
        data = np.loadtxt(folder / 'tran.dat', skiprows=1, ndmin=2)
        assert data.shape[1] == 6 and np.isfinite(data).all()
        assert abs(data[-1, 0] - kwargs.get('stop', .6)) < 1e-12
        assert np.max(np.diff(data[:, 0])) <= kwargs.get('step', 2e-6) * 1.0001
        assert np.max(abs(data[:, 1] - saw(data[:, 0] + kwargs.get('origin', 0.)))) < 1e-7
        vectors['tran'] = data
    np.savez_compressed(QA / f'{name}_vectors.npz', **vectors)
    for f in ('op.dat', 'tran.dat'):
        (folder / f).unlink(missing_ok=True)
    return vectors


def window(data, start=.2, end=.6):
    mask = (data[:, 0] > start) & (data[:, 0] < end)
    return np.vstack(([start, *[np.interp(start, data[:, 0], data[:, i]) for i in range(1, data.shape[1])]],
                      data[mask],
                      [end, *[np.interp(end, data[:, 0], data[:, i]) for i in range(1, data.shape[1])]]))


def reductions(main, clean, noleak, fine, finer):
    d = window(main['tran'])
    t, y = d[:, 0], d[:, 2]
    q = np.linspace(.202, .598, 79201)
    q = q[(q % PERIOD > .002) & (q % PERIOD < .198)]
    delta = np.interp(q, t, y) - np.interp(q, clean['tran'][:, 0], clean['tran'][:, 2])
    design = np.column_stack([np.ones(len(q)), *[v for hz in (50, 100, 150)
                             for v in (np.sin(2*np.pi*hz*q), np.cos(2*np.pi*hz*q))]])
    coeff = np.linalg.lstsq(design, delta, rcond=None)[0]
    tones = {str(hz): float(2*np.hypot(coeff[1+2*i], coeff[2+2*i])) for i, hz in enumerate((50, 100, 150))}
    tau = (1/(1/100e6+1/20e9)) * .3e-12
    # A sawtooth has no flat base: extrapolate clean central ramp to its reset start.
    fitq = np.linspace(.22, .38, 16001)
    fity = np.interp(fitq, clean['tran'][:, 0], clean['tran'][:, 2])
    ramp = np.polyfit(fitq-.2, fity, 1)
    base = float(np.polyval(ramp, RISE))
    on, off = main['op'][0], noleak['op'][0]
    probe = np.linspace(.205, .395, 38001)
    period_error = np.max(abs(np.interp(probe, t, y)-np.interp(probe+.2, t, y)))
    edge_metrics = []
    for result in (fine, finer):
        td = result['tran']
        keep = (td[:, 0] >= .0019) & (td[:, 0] <= .0023)
        k = np.flatnonzero(keep)[np.argmax(td[keep, 2])]
        edge_metrics.append({'Max_V': float(td[k, 2]), 'time_after_reset_us': float((td[k, 0]-.002)*1e6)})
    return {
        'Max_V': float(y.max()), 'Min_V': float(y.min()), 'Vpp_V': float(np.ptp(y)),
        'Base_V': base, 'Avg_V': float(np.trapezoid(y, t)/.4),
        'Vrms_V': float(np.sqrt(np.trapezoid(y*y, t)/.4)),
        'ramp_slope_V_per_s': float(ramp[0]), 'ramp_end_minus_start_V': float(ramp[0]*RISE),
        'ripple_50Hz_Vpp': tones['50'], 'ripple_harmonics_Vpp': tones,
        'combined_field_delta_Vpp': float(np.ptp(delta)),
        'tone_fit_residual_rms_V': float(np.sqrt(np.mean((delta-design@coeff)**2))),
        'ripple_method': 'Subtract independent field-off ngspice transient; LS fit sin/cos at 50/100/150 Hz on ramp interiors. Used for metrics only; plot uses unmodified main vectors.',
        'Base_definition': 'Proxy only: field-off central ramp line extrapolated to 199.9 ms; not RIGOL Top/Base histogram algorithm, no flat base on sawtooth.',
        'feedback_time_constant_us': float(tau*1e6),
        'dc_output_with_rail_leak_V': float(on[1]), 'dc_output_without_rail_leak_V': float(off[1]),
        'dc_rail_leak_shift_mV': float((on[1]-off[1])*1000),
        'dc_INPUT_V': float(on[2]), 'dc_board_ground_V': float(on[3]),
        'dc_supply_current_A': {'positive': float(on[6]), 'negative': float(on[7])},
        'ground_return_peak_to_peak_V': float(np.ptp(d[:, 4])),
        'cycle_2_vs_3_max_difference_V': float(period_error),
        'edge_convergence': {'origin_absolute_s': .398, 'steps_ns': [50, 25],
                             'results': edge_metrics,
                             'max_difference_uV': abs(edge_metrics[0]['Max_V']-edge_metrics[1]['Max_V'])*1e6,
                             'full_run_vs_fine_peak_difference_mV': (float(y.max())-edge_metrics[1]['Max_V'])*1000},
    }


def plot(data):
    os.environ['MPLCONFIGDIR'] = str(QA / 'matplotlib_cache')
    import matplotlib as mpl
    mpl.use('Agg')
    from matplotlib import pyplot as plt
    from matplotlib import font_manager
    from matplotlib.ticker import MultipleLocator
    from PIL import Image

    # Register already available system CJK face: all cache writes stay in this study.
    fontfile = Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')
    if not fontfile.exists():
        fontfile = PROJECT / 'validation/phase3/fonts/NotoSansCJKsc-Regular.ttf'
    font_manager.fontManager.addfont(str(fontfile))
    family = font_manager.FontProperties(fname=str(fontfile)).get_name()
    mpl.rcParams.update({'font.family': [family, 'DejaVu Sans'], 'font.size': 13,
                         'axes.unicode_minus': True, 'axes.spines.top': False,
                         'axes.spines.right': False, 'path.simplify': False})
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        fig, axes = plt.subplots(2, 1, figsize=(14, 8.4), sharex=True)
        fig.subplots_adjust(left=.10, right=.975, bottom=.12, top=.86, hspace=.14)
        fig.suptitle('C8 已拆除｜含板级、线缆与环境耦合的 ngspice 仿真', fontsize=19, fontweight='bold', y=.965)
        fig.text(.5, .914, 'OPA627AU 宏模型 · ±15 V · R3 = 100 MΩ · R_in = 200 MΩ · Cf_par = 0.3 pF · Cp_in = 0.275 pF',
                 ha='center', fontsize=10.5, color='#4b5563')
        fig.text(.5, .877, '寄生值为物理估计/平台情景假设；220 Vrms 等效场经 0.009 pF 耦合，含少量 100/150 Hz 分量',
                 ha='center', fontsize=10, color='#4b5563')
        d = window(data)
        x = (d[:, 0]-.2)*1000
        axes[0].plot(x, d[:, 1], color='#df8b00', lw=1.8, label='CH1 输入锯齿波（5 Hz，0～3.3 V）')
        axes[1].plot(x, d[:, 2], color='#0863bd', lw=1.5, label='CH2 前放输出（真实 ngspice 瞬态，含全部所列寄生）')
        axes[0].set(ylim=(-.25, 3.65), ylabel='输入电压 (V)', yticks=[0, 1, 2, 3])
        axes[1].set(ylim=(-1.9, .5), ylabel='输出电压 (V)', yticks=[-1.5, -1, -.5, 0, .5])
        for ax in axes:
            ax.set_xlim(0, 400)
            ax.xaxis.set_major_locator(MultipleLocator(50))
            ax.xaxis.set_minor_locator(MultipleLocator(10))
            ax.yaxis.set_minor_locator(MultipleLocator(.5 if ax is axes[0] else .25))
            ax.grid(which='major', color='#ced6df', lw=.8)
            ax.grid(which='minor', color='#e8ecf0', lw=.5)
            ax.axhline(0, color='#90969e', linestyle='--', lw=.8)
            ax.legend(loc='upper left' if ax is axes[0] else 'lower left', fontsize=11, framealpha=.96)
        axes[1].set_xlabel('时间 (ms)', fontsize=14)
        assert len(fig.axes) == 2 and axes.shape == (2,)
        assert axes[0].get_shared_x_axes().joined(*axes)
        assert axes[0].get_xlabel() == '' and axes[1].get_xlabel() == '时间 (ms)'
        assert all(tuple(ax.get_xlim()) == (0, 400) for ax in axes)
        assert np.array_equal(axes[1].lines[0].get_ydata(), d[:, 2])
        fig.savefig(FIG, dpi=300, facecolor='white')
        plt.close(fig)
    messages = [str(w.message) for w in caught]
    assert not any('Glyph' in m or 'missing from font' in m for m in messages), messages
    with Image.open(FIG) as im:
        im.load()
        size, dpi = im.size, im.info['dpi']
        assert size == (4200, 2520) and all(abs(v-300) < .1 for v in dpi)
    return dict(axes_count=2, layout='2x1', shared_x=True, xlabel='时间 (ms)',
                xlim_ms=[0, 400], output_ylim_V=[-1.9, .5], size_px=size, dpi=dpi,
                font=str(fontfile), warnings=messages, missing_glyph_warnings=0,
                plotted_data='Unmodified ngspice vin and scope vectors; absolute 200–600 ms shifted to 0–400 ms')


def documentation(payload):
    m = payload['simulation_metrics']
    rows = '\n'.join(f"| {p['ref']} | {p['value']:.6g} {p['unit']} | {p['nodes']} | {p['basis_category']}：{p['physical_basis']} | {p['waveform_effect']} |" for p in PARAMETERS)
    comparison = '\n'.join(f"| {r['metric']} | {r['simulation']:.6f} | {r['photo_display'] if r['photo_display'] is not None else '未提供读数'} | {format(r['difference'], '+.6f') if r['difference'] is not None else '不可计算'} | {r['note']} |" for r in payload['comparison'])
    return f'''# C8 拆除：真实寄生情景的 ngspice 瞬态

使用项目已有 TI 2022 OPA627.LIB（ngspice 兼容版本；SHA256 `{sha(MODEL)}`），没有用理想运放代替。宏模型为通用 OPA627，不能等同于手中某颗 AU 器件的个体测量。R3、R2 和 C1–C6 来源于 `data/circuit_truth.json`。未改动 Phase 1–3 及两个既有 sawtooth 脚本。

本次“完整”指所有请求类别都已显式进入主网表，不代表从照片提取了真实板子的全部寄生。数值分为原电路标称、标准物理估计、按实测平台条件设定的量级。未进行参数优化或逐点拟合；未知的湿度、布线位置、探头倍率、场源幅度与相位不能由照片唯一识别。照片黄色 CH1 是实测前放输出；新图 CH1 是输入、CH2 是仿真输出，名称不能直接当作照片通道编号。

## 网表与物理依据

| 元件 | 数值 | 节点 | 依据类别与物理依据 | 波形贡献 |
|---|---|---|---|---|
{rows}

电源和仪器以 `0` 为星形参考；板地为 `bg`，通过 R_gnd/L_gnd 接到 `0`。正输入、Cpar、板级去耦均接 bg；信号线和输出线有独立 R/L 及 π 型电容。假设 200 MΩ 电阻在输入长线之前，因此该线 30 pF 位于高阻端。若电阻实际位于板端，此线电容的作用会变，须按实际装配改网表。跨线耦合在此归并为信号与回线间的电容，未重复增加同一份电容。此集总模型未提取三维分布参数/互感。

宏模型的供电电流由 VP、VN 经电源线供给，地线承载求解得到的净地回流。对称双电源静态电流主要从正轨流向负轨，不人为把 7 mA 全部塞入地线。仿真地回流引起的地电压峰峰值仅 {m['ground_return_peak_to_peak_V']*1e6:.3f} µV，因此本情景的百 mV 波浪来自高阻端电场耦合。电源轨表面漏电 on/off 的独立 OP 验证仅改变输出 **{m['dc_rail_leak_shift_mV']:.6f} mV**；不能借此声称解释了照片 −27 mV 的均值差。

50/100/150 Hz 分别用真实 SIN 电压源串联为等效场，只经一个 Cpickup 耦入 INPUT。主分量为 220 Vrms/50 Hz，另设 10%/5% 电压谐波，均为零相位的情景假设；它们描述局部等效电场，不能宣称实际市电存在已测得的这些谐波。主分量注入峰值 `2πfCVpk`≈{2*np.pi*50*.009e-12*220*np.sqrt(2)*1e9:.3f} nA。没有后处理叠加正弦、随机毛刺或修改输出电平。确定性瞬态不自动生成器件热噪声，未伪造噪声或仪器显示像素。

## 实测对照

| 指标（V，频率项为 Hz） | 仿真 | RIGOL 照片 | 仿真−实测 | 定义/限制 |
|---|---:|---:|---:|---|
{comparison}

输入 5 Hz、0–3.3 V，199.9 ms 线性上升、100 µs 回扫。主瞬态 0–600 ms，取 200–600 ms 两个稳态周期并平移显示到 0–400 ms。Max/Min 为该窗口的原始 ngspice 极值，Avg 为时间积分而非非均匀采样的算术平均。照片测量窗口约 1.2 s，且 Freq=4.67 Hz（周期约 214 ms），与本次指定 5 Hz 并不相同。

**Base 仅作代理比较**：无场源仿真中，中央线性斜坡外推到回扫前所得 {m['Base_V']:.6f} V；锯齿没有平底，不能声称等同 RIGOL 的 Top/Base 自动电平算法。50 Hz 纹波 {m['ripple_50Hz_Vpp']*1000:.3f} mVpp，是主仿真减去独立无场源仿真后，在斜坡内部对 50/100/150 Hz 同时最小二乘拟合得到的基波幅度；此减法和拟合只用于指标，未进入主图。照片未显示 50 Hz 纹波的独立测量项，先前视觉估计约 80–200 mVpp 仅供量级参考，不能当作精确对照值。

本情景确实产生约 −1.65 V 的下降斜坡、连续工频波浪和约 +0.3 V 正尖峰；谷底计算值 {m['Min_V']:.4f} V，与 −1.80 V 的残差如表保留，未强行拉齐。Cp_in 通过回扫的电容前馈产生正峰；不是单纯由地线电阻或工频源制造。Cf_par 限制边沿恢复，R_leak_fb 使增益略小。均值和 Base 的差异仍可能涉及实际电阻/源幅度、记录窗口、场源相位及测量算法，照片不足以唯一定位。

## 运行与验证

运行：`/home/lhh/miniconda3/envs/stm_sim/bin/python -B src/study_sawtooth_no_c8_realistic.py`。

- 主网表、无场源对照、无轨漏电 OP、两次细步长边沿：`netlists/{NAME}/`（各含 ngspice.log）。原始数值向量：`validation/{NAME}/*_vectors.npz`。
- 全程最大步长 2 µs；回扫另在绝对 398–402 ms 用 50/25 ns 复核，两个峰值差 {m['edge_convergence']['max_difference_uV']:.3f} µV，主图与 25 ns 细步长的峰值差 {m['edge_convergence']['full_run_vs_fine_peak_difference_mV']:.6f} mV。
- 周期 2/3 内部输出差 {m['cycle_2_vs_3_max_difference_V']*1e6:.3f} µV；验证稳态。采用 Gear 二阶，`reltol=1e-4 abstol=1e-16 vntol=1e-8 gmin=1e-15`，不使用 UIC 跳过工作点。最初更紧容差下出现工作点收敛失败，诊断日志保留在 `netlists/{NAME}/diagnostic_*`；那些失败输出未用于图或指标。
- PNG 为 4200×2520、300 dpi，严格两个上下子图、共用 0–400 ms 横轴“时间 (ms)”，下图纵轴 −1.9 至 +0.5 V。校验绘图数据与原始 SPICE 向量完全相等；中文缺字警告为 0。JSON 重新解析、Markdown 表格与全部产物检查通过；旧文件 SHA256 前后核对。

物理机制参考：[TI OPA627 数据手册]({SOURCES['TI']})；[ADI 高阻电路、表面漏电与屏蔽]({SOURCES['leakage']})；[Vishay 电阻寄生模型]({SOURCES['resistor_model']})；[RIGOL 参数定义]({SOURCES['RIGOL']})。这些来源支持机制及器件定义，**不证明本板、杜邦线和未知 200 MΩ 电阻的具体估计值**；尤其 Vishay 的薄膜低阻例子不能直接当作本高阻电阻的电容实测值。
'''


def main():
    before = protected()
    QA.mkdir(parents=True, exist_ok=True)
    for p in (FIG, METRICS, DOC):
        p.parent.mkdir(parents=True, exist_ok=True)
    raw = simulate('main')
    clean = simulate('field_off', field=False)
    noleak = simulate('rail_leak_off_op', rail_leak=False, transient=False)
    fine = simulate('edge_50ns', origin=.398, stop=.004, step=50e-9)
    finer = simulate('edge_25ns', origin=.398, stop=.004, step=25e-9)
    metrics = reductions(raw, clean, noleak, fine, finer)
    print(json.dumps(metrics, ensure_ascii=False, indent=2), flush=True)
    assert metrics['cycle_2_vs_3_max_difference_V'] < 1e-5
    assert metrics['edge_convergence']['max_difference_uV'] < 100
    assert abs(metrics['edge_convergence']['full_run_vs_fine_peak_difference_mV']) < 2
    qa = plot(raw['tran'])
    photo = {'Max_V': .336, 'Min_V': -1.80, 'Vpp_V': 2.13, 'Base_V': -1.66,
             'Avg_V': -.852, 'Vrms_V': .986, 'ripple_50Hz_Vpp': None, 'Freq_Hz': 4.67}
    comparison = [dict(metric=k, simulation=5. if k == 'Freq_Hz' else metrics[k], photo_display=v,
                       difference=None if v is None else (5. if k == 'Freq_Hz' else metrics[k])-v,
                       note='Base 代理，非仪器内部算法' if k == 'Base_V' else
                            '照片无独立读数；视觉估计 0.08–0.20 Vpp 不能作精确值' if v is None else
                            '指定输入频率不同' if k == 'Freq_Hz' else '照片显示舍入值；窗口不同')
                  for k, v in photo.items()]
    after = protected()
    assert before == after, 'An existing study file was modified'
    payload = dict(method='Actual ngspice-41 transient / existing TI OPA627 macro-model; explicit parasitic fixture',
                   python=sys.executable, ngspice=str(NGSPICE_BIN), model=dict(path=str(MODEL), sha256=sha(MODEL),
                   limitation='Generic 2022 OPA627 model with existing compatibility adaptation, not AU unit-specific fitting'),
                   model_scope='All requested parasitic categories included, not an identified complete physical device model',
                   parameters=PARAMETERS, stimulus=dict(frequency_Hz=5, minimum_V=0, maximum_V=3.3,
                   rise_s=RISE, reset_s=RESET, transient_s=[0, .6], steady_window_s=[.2, .6], plot_window_ms=[0, 400]),
                   simulation_metrics=metrics, photo_readings=photo, comparison=comparison,
                   photo_notes='Photo yellow CH1 is measured amplifier output; simulated CH2 is output. Photo values manually transcribed, not waveform CSV. 50 Hz not established by FFT of photo.',
                   sources=SOURCES, validation={**qa, 'protected_file_count': len(before), 'protected_files_unchanged': True},
                   artifacts=dict(script=str(Path(__file__).resolve()), figure=str(FIG), json=str(METRICS),
                                  markdown=str(DOC), netlists=str(DECKS), raw_vectors=str(QA)))
    (QA / 'protected_sha256.json').write_text(json.dumps(before, indent=2)+'\n')
    DOC.write_text(documentation(payload), encoding='utf-8')
    assert DOC.read_text().count('| '+ 'Cp_in' +' |') == 1
    assert DOC.stat().st_size > 5000
    payload['validation'].update(markdown_verified=True, json_roundtrip_verified=True,
                                 png_sha256=sha(FIG), main_deck_sha256=sha(DECKS/'main/bench.cir'))
    METRICS.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2)+'\n', encoding='utf-8')
    assert json.loads(METRICS.read_text()) == json.loads(json.dumps(payload))
    assert protected() == before
    print(f'Validated: {FIG}\n{METRICS}\n{DOC}', flush=True)


if __name__ == '__main__':
    main()
