"""Run the TI op amp benchmarks and report results with data-sheet provenance."""
import hashlib
import json
import math
import os
import re
import subprocess

import numpy as np

from config import DATA, DOCS, MODELS, NGSPICE_BIN, PROJECT, VALIDATION, configure_matplotlib

FREQUENCIES = (10, 100, 1000, 10000)
RAW = MODELS / "vendor_raw"
WORK = VALIDATION / "models"
PARTS = {
    "OPA627": {
        "subckt": "OPA627", "rl": 1000, "slew_load_pf": 0, "femt": ("37", "38"),
        "reference": "OPA627", "pdf_revision": "SBOS165A，§6.5、图 5",
        "product": "OPA627AU/2K5", "package_map": {"A": [3, 2, 7, 4, 6]},
        "vos_uV": (280, 500), "ib_pA": (2, 10), "iq_mA": (7, 7.5),
        "aol_dB": (116, 106), "gbw_MHz": 16, "pm_deg": 75, "sr_V_per_us": (55, 40),
        "swing_V": (12.3, 11.5), "en_nV": (20, 10, 5.6, 4.8),
        "in_pA": (None, 0.0025, None, None),
    },
    "OPA2227": {
        "subckt": "OPAx227", "rl": 10000, "slew_load_pf": 100, "femt": ("39", "40"),
        "reference": "OPA2227P", "pdf_revision": "SBOS110B，§6.6、图 1、图 4",
        "product": "OPA2227P", "package_map": {"A": [3, 2, 8, 4, 1], "B": [5, 6, 8, 4, 7]},
        "vos_uV": (5, 75), "ib_pA": (2500, 10000), "iq_mA": (3.7, 3.8),
        "aol_dB": (160, 132), "gbw_MHz": 8, "pm_deg": 55, "pm_basis": "图 1，OPA227 核心典型曲线估读", "sr_V_per_us": (2.3, None),
        "swing_V": (None, 13), "en_nV": (3.5, 3, 3, None),
        "in_pA": (None, None, 0.4, None),
        "noise_curve_estimates": {"en": {10000: "≈3"}, "in": {10: "≈2", 100: "≈0.7", 10000: "≈0.4"}},
    },
}


def run_case(folder, name, model, spec, circuit, commands, compatibility=True,
             options="reltol=1e-5 abstol=1e-15 vntol=1e-9"):
    subfolder = folder / ("ps" if compatibility else "native")
    subfolder.mkdir(parents=True, exist_ok=True)
    (subfolder / ".spiceinit").write_text("set ngbehavior=ps\n" if compatibility else "unset ngbehavior\n")
    deck = subfolder / f"{name}.cir"
    relative_library = os.path.relpath(model, subfolder)
    deck.write_text(
        f"TI {spec['subckt']} {name}\n.include \"{relative_library}\"\n"
        f".temp 25\n.options {options}\n"
        "VP vcc 0 15\nVN vee 0 -15\n"
        f"XU p n vcc vee out {spec['subckt']}\n{circuit}\n"
        ".control\nset numdgt=16\nset wr_singlescale\nset wr_vecnames\n"
        f"{commands}\nquit\n.endc\n.end\n"
    )
    log = subfolder / f"{name}.log"
    with log.open("w") as output:
        result = subprocess.run([NGSPICE_BIN, "-b", deck.name], cwd=subfolder, text=True,
                                stdout=output, stderr=subprocess.STDOUT, timeout=60)
    log_text = log.read_text()
    failed = result.returncode or re.search(r"(?im)^\s*(error\b|fatal\b|.*analysis aborted|.*simulation\(s\) aborted)", log_text)
    if failed and compatibility:
        raise RuntimeError(f"ngspice failed: {log}")
    return subfolder, not bool(failed)


def load(folder, name, columns):
    values = np.loadtxt(folder / f"{name}.dat", skiprows=1, ndmin=2)
    if values.shape[1] != columns or not np.isfinite(values).all():
        raise ValueError(f"Invalid result dimensions or values: {folder}/{name}.dat")
    return values


def dc_tests(folder, model, spec):
    fixture = "VIN p 0 0\nVIM out n 0"
    path, _ = run_case(folder, "op", model, spec, fixture,
                       "op\nwrdata op.dat v(out) v(p) v(n) i(VIN) i(VIM) i(VP) i(VN)")
    _, vo, vp, vn, ip, im, isup, iinf = load(path, "op", 8)[0]
    # Force zero output with a high gain DC servo. The correcting input voltage is -Vos.
    path, _ = run_case(folder, "offset", model, spec, "VIN p 0 0\nEservo n 0 out 0 1e6",
                       "op\nwrdata offset.dat v(n) v(out)")
    _, vos, residual = load(path, "offset", 3)[0]
    if abs(residual) > 1e-7 or abs(vo) > 0.005 or not (isup < 0 < iinf):
        raise ValueError(f"Unexpected DC feedback or supply polarities in {folder.name}")
    return {"vo_V": vo, "vp_V": vp, "vn_V": vn, "offset_uV": vos * 1e6,
            "servo_output_V": residual, "ib_pos_pA": -ip * 1e12, "ib_neg_pA": im * 1e12,
            "iq_pos_mA": -isup * 1e3, "iq_neg_mA": iinf * 1e3}


def ac_tests(folder, model, spec):
    path, _ = run_case(
        folder, "open_loop", model, spec,
        f"VIN p 0 0\nVinj n fb DC 0 AC 1\nEfb fb 0 out 0 1\nRL out 0 {spec['rl']}",
        "ac dec 100 0.001 100meg\nlet aol = v(out)/(v(p)-v(n))\n"
        "let gain_db = db(aol)\nlet angle_deg = 180/PI*cph(aol)\n"
        "wrdata open_loop.dat gain_db angle_deg",
    )
    hz, gain, phase = load(path, "open_loop", 3).T
    edges = np.flatnonzero((gain[:-1] >= 0) & (gain[1:] < 0))
    if len(edges) != 1:
        raise ValueError(f"Expected one unity crossing for {folder.name}")
    j = edges[0]
    fraction = gain[j] / (gain[j] - gain[j + 1])
    unity_hz = 10 ** (math.log10(hz[j]) + fraction * math.log10(hz[j + 1] / hz[j]))
    phase_unity = phase[j] + fraction * (phase[j + 1] - phase[j])
    return {"aol_dB": gain[0], "aol_frequency_Hz": hz[0], "unity_MHz": unity_hz / 1e6,
            "phase_at_unity_deg": phase_unity, "phase_margin_deg": 180 + phase_unity}


def noise_vectors(block, elements):
    return " ".join(f"onoise_{kind}.xu.x_u{block}.{name}" for kind, name in elements)


def noise_case(folder, name, model, spec, input_port=None):
    load_res = f"RL out 0 {spec['rl']} noisy=0"
    diode_flicker = [("d", "d1_1overf"), ("d", "d2_1overf")]
    if input_port is None:
        fixture = f"VIN p 0 DC 0 AC 1\nVFB n out 0\n{load_res}"
        calibration = "VIN"
        vectors = noise_vectors("1", diode_flicker)
        count = 2
    else:
        drive = {"p": "n out", "n": "p 0"}[input_port]
        hold = {"p": "p 0", "n": "n out"}[input_port]
        fixture = f"Vfix {drive} 0\nLhold {hold} 1e6\nRhold {hold} 1meg noisy=0\nIcal 0 {input_port} AC 1\n{load_res}"
        calibration = "Ical"
        block = spec["femt"][0 if input_port == "p" else 1]
        if spec["subckt"] == "OPA627":
            measures = [("r", "r1"), ("r", "r2")]
            flicker = [("r", "r1_1overf"), ("r", "r2_1overf")]
        else:
            measures = [("r", f"r{i}") for i in range(1, 8)] + [("d", "d1"), ("d", "d2")]
            flicker = diode_flicker
        vectors = noise_vectors(block, measures + flicker)
        count = len(measures) + len(flicker)
    path, _ = run_case(folder, name, model, spec, fixture,
                       f"ac dec 1 10 10k\nlet transfer = mag(v(out))\nwrdata {name}_gain.dat transfer\n"
                       f"noise v(out) {calibration} dec 1 10 10k 1\nsetplot noise1\n"
                       f"wrdata {name}.dat inoise_spectrum onoise_spectrum {vectors}")
    frequencies, input_asd, output_asd, *contributors = load(path, name, 3 + count).T
    freq_cal, transfer = load(path, f"{name}_gain", 2).T
    if not (np.allclose(frequencies, FREQUENCIES) and np.allclose(freq_cal, frequencies) and
            np.allclose(input_asd, output_asd / transfer, rtol=1e-5, atol=0)):
        raise ValueError(f"Noise excitation calibration mismatch: {name} {folder}")
    flicker_asd = np.linalg.norm(contributors[-2:], axis=0) / transfer
    if input_port is None:
        return input_asd, flicker_asd
    return np.linalg.norm(contributors[:-2], axis=0) / transfer, flicker_asd


def large_signal(folder, model, spec):
    is_627 = spec["subckt"] == "OPA627"
    step = "PULSE(0 10 2u 1n 1n 10u 25u)"
    inputs = f"VIN src 0 {step}\nVREF p 0 0\nRin src n 10k\nRf out n 10k"
    options = "reltol=1e-5 abstol=1e-15 vntol=1e-9"
    if not is_627:
        inputs += f"\nCload out 0 {spec['slew_load_pf']}p"
        options += " method=gear itl1=500 itl2=500 itl4=100"
        options = options.replace("1e-5", "1e-3")
    path, _ = run_case(folder, "slew", model, spec, f"{inputs}\nRL out 0 {spec['rl']}",
                       "tran 2n 20u 0 2n\nwrdata slew.dat v(out)", options=options)
    time, output = load(path, "slew", 2).T
    slopes = {}
    for start, stop in ((1.99e-6, 10e-6), (11.99e-6, 20e-6)):
        mask = (start <= time) & (time <= stop)
        ts, ys = time[mask], output[mask]
        up = ys[-1] > ys[0]
        lower, upper = sorted((ys[0], ys[-1]))
        thresholds = (lower + 0.2 * (upper - lower), lower + 0.8 * (upper - lower))
        if not up:
            ys, ts = ys[::-1], ts[::-1]
        crossings = []
        for threshold in thresholds:
            hits = np.flatnonzero((ys[:-1] < threshold) & (ys[1:] >= threshold))
            if len(hits) != 1:
                raise ValueError(f"Ambiguous slew threshold {threshold} in {folder}")
            idx = hits[0]
            crossings.append(np.interp(threshold, ys[idx:idx + 2], ts[idx:idx + 2]))
        slopes["rising_V_per_us" if up else "falling_V_per_us"] = (
            (thresholds[1] - thresholds[0]) / abs(crossings[1] - crossings[0]) / 1e6
        )
    return slopes


def swing_tests(folder, model, spec):
    limit = 2.6 if spec["subckt"] == "OPA627" else 2.73
    result = {}
    for polarity, sign in (("positive", -1), ("negative", 1)):
        name = f"swing_{polarity}"
        path, _ = run_case(
            folder, name, model, spec,
            f"VIN src 0 0\nVREF p 0 0\nRIN src n 20k\nRF out n 100k\nRL out 0 {spec['rl']}",
            f"dc VIN 0 {sign * limit} {sign * 0.01}\nwrdata {name}.dat v(out)",
            options="method=gear reltol=1e-3 abstol=1e-15 vntol=1e-9 itl1=500 itl2=500",
        )
        stimulus, out = load(path, name, 2).T
        if not (np.isclose(stimulus[-1], sign * limit) and -sign * out[-1] > 10 and
                np.ptp(out[-5:]) < 0.003):
            raise ValueError(f"Swing sweep did not reach a stable plateau: {name} {folder}")
        result[f"swing_{polarity}_V"] = out[-1]
    return result


def benchmark(part, spec, provenance):
    model = RAW / provenance["library"]
    if hashlib.sha256(model.read_bytes()).hexdigest() != provenance["library_sha256"]:
        raise ValueError(f"Manufacturer library hash mismatch: {model}")
    subckt = re.search(rf"(?im)^\.SUBCKT {spec['subckt']} ([^\r\n]+)", model.read_text("ascii"))
    pins = subckt.group(1).split()
    if pins != ["IN+", "IN-", "VCC", "VEE", "OUT"]:
        raise ValueError(f"Unexpected model pin order for {part}: {pins}")
    folder = WORK / part
    _, native = run_case(folder, "parser_probe", model, spec, "VIN p 0 0\nVfb out n 0",
                         "op", compatibility=False)
    raw_en, _ = noise_case(folder, "en_vendor_unmodified", model, spec)
    adapted = MODELS / "ngspice" / model.name
    dc = dc_tests(folder, adapted, spec)
    ac = ac_tests(folder, adapted, spec)
    en, en_flicker = noise_case(folder, "en", adapted, spec)
    ip, ip_flicker = noise_case(folder, "in_plus", adapted, spec, "p")
    im, im_flicker = noise_case(folder, "in_minus", adapted, spec, "n")
    noise = [
        {"Hz": hz, "en_vendor_unmodified_nV_per_sqrtHz": raw_en[i] * 1e9,
         "en_nV_per_sqrtHz": en[i] * 1e9, "en_flicker_nV_per_sqrtHz": en_flicker[i] * 1e9,
         "in_pos_pA_per_sqrtHz": ip[i] * 1e12, "in_neg_pA_per_sqrtHz": im[i] * 1e12,
         "in_pos_flicker_pA_per_sqrtHz": ip_flicker[i] * 1e12,
         "in_neg_flicker_pA_per_sqrtHz": im_flicker[i] * 1e12}
        for i, hz in enumerate(FREQUENCIES)
    ]
    return {"official_model": provenance, "pins": pins, "native_probe_passed": native,
            "ps_mode_passed": True, "library_modified": True, "adapted_sha256": hashlib.sha256(adapted.read_bytes()).hexdigest(), "test_and_datasheet": spec,
            "spice_dc": dc, "spice_ac": ac, "spice_noise": noise,
            "spice_large_signal": {**large_signal(folder, adapted, spec), **swing_tests(folder, adapted, spec)}}


def render_report(results, version):
    lines = [
        "# Phase 1 TI 官方宏模型验证", "",
        f"分类为 **真实器件 SPICE 仿真（官方宏模型）**。{version}，±15 V，25 °C，单放大器核心。",
        "", "## 下载、引脚与兼容性", "",
        "| 型号 | TI 下载 | 子电路引脚顺序 | 对应封装引脚 |",
        "| --- | --- | --- | --- |",
    ]
    for name, result in results.items():
        model, spec = result["official_model"], result["test_and_datasheet"]
        mapping = "，".join(f"{channel} " + "/".join(map(str, pins))
                            for channel, pins in spec["package_map"].items())
        lines.append(f"| {name} | [{model['archive']} Rev. {model['archive_revision']}]({model['download_url']}) | "
                     f"{' / '.join(result['pins'])} | {mapping} |")
    lines += [
        "", "用设计存档和器件手册核对符号针名和封装针序。负反馈工作点与供电电流方向验证了端口。"
        "OPAx227 是单核心。板上每颗 OPA2227P 实例化两个核心，共用 8/4 脚供电。"
        "双核心相关噪声、电源耦合与串扰没有验证数据。",
        "", "两个原库在 ngspice 原生模式下均解析失败。兼容模式 set ngbehavior=ps 可加载原库，"
        "但测试发现 ngspice 仍给 R_NOISELESS 电阻计入热噪声。适配副本去掉该卡的 T_ABS=-273.15，"
        "给相应 R 实例加 noisy=0。OPA627 和 OPAx227 分别涉及 87 和 84 个电阻。"
        "保留原参数、拓扑和显式噪声源。"
        "[原始模型清单与 SHA-256](../models/vendor_raw/manifest.json) · "
        "[OPA627 diff](../models/ngspice/OPA627.LIB.diff) · "
        "[OPAx227 diff](../models/ngspice/OPAx227.LIB.diff)",
        "", "在 ADI ADR421 和 ST L79 的官方公开页面未找到可直接下载的对应 SPICE 库。"
        "[ADI ADR421](https://www.analog.com/en/products/adr421.html) · "
        "[ST L79](https://www.st.com/en/power-management/l79.html)",
        "", "## DC、开环和大信号", "",
        "DC 使用无外接负载的跟随器。流入输入脚为正。输入失调定义为伺服将输出置零时的 V− 减 V+。"
        "开环小信号通过反馈中的串联 AC 激励取 Vout/(V+−V−)，低频增益取 1 mHz，静态输出约 0 V。"
        "从 0 dB 交点插值得单位增益频率与相位裕度。OPA627 和 OPA2227 外负载分别为 1 kΩ、10 kΩ。"
        "手册开环增益的测试输出范围与台架静态点有差别。",
        "", "压摆率用反相增益 −1、10 V 阶跃、输出 20%–80% 测双方向。OPA2227 的负载并联 100 pF。"
        "单位增益跟随器的 10 V 大阶跃曾遇到 ngspice 收敛困难，正式压摆率使用反相配置及 Gear 积分。"
        "摆幅用 −5 倍反相台架，从零分别扫到正/负平台，并验证扫幅完整与末段平台稳定。",
        "", "| 指标 | OPA627 仿真 | OPA627AU 数据手册 | OPA2227 仿真 | OPA2227P 数据手册 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    a, b = (item["spice_dc"] for item in results.values())
    ac, bc = (item["spice_ac"] for item in results.values())
    ar, br = (item["spice_large_signal"] for item in results.values())
    lines += [
        f"| 跟随器输出（µV） | {a['vo_V']*1e6:.2f} | — | {b['vo_V']*1e6:.2f} | — |",
        f"| 输入失调幅值（µV） | {a['offset_uV']:.2f} | 280 典型，500 最大 | "
        f"{b['offset_uV']:.2f} | 5 典型，75 最大 |",
        f"| 输入偏置 IN+ / IN−（pA） | {a['ib_pos_pA']:.3g} / {a['ib_neg_pA']:.3g} | "
        f"2 典型，10 最大 | {b['ib_pos_pA']:.3g} / {b['ib_neg_pA']:.3g} | 2500 典型，10000 最大 |",
        f"| 静态电流正/负轨（mA/核心，幅值） | {a['iq_pos_mA']:.3f} / {a['iq_neg_mA']:.3f} | "
        f"7 典型，7.5 最大 | {b['iq_pos_mA']:.3f} / {b['iq_neg_mA']:.3f} | 3.7 典型，3.8 最大 |",
        f"| 开环增益（dB） | {ac['aol_dB']:.2f} | 116 典型，106 最小 | "
        f"{bc['aol_dB']:.2f} | 160 典型，132 最小 |",
        f"| 单位增益频率 / GBW（MHz） | {ac['unity_MHz']:.3f} | 16 | {bc['unity_MHz']:.3f} | 8 |",
        f"| 相位裕度（°） | {ac['phase_margin_deg']:.2f} | 75（图 5） | "
        f"{bc['phase_margin_deg']:.2f} | ≈55（图 1，OPA227 核心） |",
        f"| 压摆率上升/下降（V/µs） | {ar['rising_V_per_us']:.2f} / {ar['falling_V_per_us']:.2f} | "
        f"55 典型，40 最小 | {br['rising_V_per_us']:.3f} / {br['falling_V_per_us']:.3f} | 2.3 典型 |",
        f"| 输出摆幅正/负（V） | {ar['swing_positive_V']:+.3f} / {ar['swing_negative_V']:+.3f} | "
        f"±12.3 典型，±11.5 保证 | {br['swing_positive_V']:+.3f} / {br['swing_negative_V']:+.3f} | ±13 保证 |",
        "", "OPA627 的失调约 39.2 µV，明显低于板上 AU 档典型 280 µV 和最大 500 µV。"
        "偏置电流与开环增益也更接近手册高精度档典型量级。设计误差边界须单列 AU 档参数化工况。",
        "", "## 输入参考噪声", "",
        "跟随器低源阻抗电压噪声取 .noise 输入参考值。分别在 IN+、IN− 注入 1 A 的 AC 数学校准激励测跨阻。"
        "电流噪声按 TI FEMT 子电路的独立输出噪声贡献平方和开方，再除以该端跨阻。"
        "Lhold 提供直流回路，输出日志保留 1/f 分项。下表电流以每个输入端给出。",
        "", "| 型号 | 频率（Hz） | 电压原库（nV/√Hz） | 电压适配（nV/√Hz） | 手册电压（nV/√Hz） | "
        "电流 IN+ / IN−（pA/√Hz） | 手册电流（pA/√Hz） |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, result in results.items():
        spec = result["test_and_datasheet"]
        curve = spec.get("noise_curve_estimates", {})
        for index, row in enumerate(result["spice_noise"]):
            hz = row["Hz"]
            en, current = spec["en_nV"][index], spec["in_pA"][index]
            en_label = f"{en:g}" if en is not None else curve.get("en", {}).get(hz, "—")
            in_label = f"{current:g}" if current is not None else curve.get("in", {}).get(hz, "—")
            lines.append(f"| {name} | {hz} | {row['en_vendor_unmodified_nV_per_sqrtHz']:.3f} | "
                         f"{row['en_nV_per_sqrtHz']:.3f} | {en_label} | "
                         f"{row['in_pos_pA_per_sqrtHz']:.5g} / {row['in_neg_pA_per_sqrtHz']:.5g} | {in_label} |")
    lines += [
        "", "“≈”为 OPA2227P 图 4 的估读。“—”代表没有可直接比较的频点。"
        "OPA627 的电压噪声有 1/f 项，其幅度在四频点分别约 17.17/5.43/1.72/0.54 nV/√Hz。"
        "其两个电流噪声子电路只有白噪声，四频点均约 1.58 fA/√Hz，比 AU 档 100 Hz 表列典型值低约 37%。"
        "OPA2227 的电压和电流均有 1/f 项，1 kHz 电流实测 0.451 pA/√Hz，比手册典型值高约 13%。",
        "", "本地手册为 SBOS165A §6.5、图 5 和 SBOS110B §6.6、图 1、图 4。"
        "[TI OPA627](https://www.ti.com/product/OPA627) · [TI OPA2227](https://www.ti.com/product/OPA2227)",
        "", "[模型结果 JSON](../data/model_verification.json) · [台架、日志和波形](../validation/models/) · "
        "[噪声图](../validation/model_noise.png)",
    ]
    (DOCS / "model_verification.md").write_text("\n".join(lines) + "\n")


def plot_noise(results):
    configure_matplotlib()
    from matplotlib import pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(10.4, 4.2), layout="constrained")
    for color, (name, result) in zip(("#126c72", "#b45529"), results.items()):
        rows = result["spice_noise"]
        spec = result["test_and_datasheet"]
        for axis, model_key, handbook_key in zip(
            axes, ("en_nV_per_sqrtHz", "in_pos_pA_per_sqrtHz"), ("en_nV", "in_pA")
        ):
            axis.loglog(FREQUENCIES, [row[model_key] for row in rows], "o-", color=color,
                        label=f"{name} 宏模型")
            points = [(hz, value) for hz, value in zip(FREQUENCIES, spec[handbook_key]) if value is not None]
            axis.loglog(*zip(*points), "x", color=color, markersize=7, label=f"{name} 手册表值")
            axis.set_xticks(FREQUENCIES, ["10", "100", "1 k", "10 k"])
            axis.set_xlabel("频率（Hz）")
            axis.legend(fontsize=8, loc="best")
    axes[0].set(ylabel="电压噪声谱密度（nV/√Hz）", title="输入参考电压噪声")
    axes[1].set(ylabel="电流噪声谱密度（pA/√Hz）", title="输入参考电流噪声（IN+）")
    fig.savefig(VALIDATION / "model_noise.png")
    plt.close(fig)


def main():
    provenance = json.loads((RAW / "manifest.json").read_text())
    results = {part: benchmark(part, spec, provenance[part]) for part, spec in PARTS.items()}
    version_info = subprocess.check_output([NGSPICE_BIN, "--version"], text=True)
    version = re.search(r"ngspice-[^\s]+", version_info).group(0)
    report = {
        "classification": "真实器件 SPICE 仿真（官方宏模型）",
        "engine": version, "engine_binary": str(NGSPICE_BIN), "temperature_C": 25, "supply_V": [15, -15],
        "models": results, "bench_directory": str(WORK.relative_to(PROJECT)),
    }
    DATA.mkdir(exist_ok=True)
    DOCS.mkdir(exist_ok=True)
    (DATA / "model_verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    render_report(results, version)
    plot_noise(results)


if __name__ == "__main__":
    main()
