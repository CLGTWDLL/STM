"""Check Phase 2 coverage and render the quantitative Chinese summary."""
import csv
import hashlib
import json

from config import DATA, DOCS, SOURCE_ROOT
from phase2_common import LOGS, NETLISTS, RESULTS

METHODS = {
    "A_tia": "real_spice", "A_analytical": "analytical",
    "B_tia_parameter_sweep": "real_spice", "C_tia_stability": "real_spice",
    "C_tia_analytical": "analytical", "D_piezo_bias": "real_spice",
    "D_analytical": "analytical", "E_supply_tree": "behavioral_spice", "E_analytical": "analytical",
}


def check_outputs():
    records = {}
    for name, method in METHODS.items():
        path = RESULTS / f"{name}.json"
        result = json.loads(path.read_text())
        if result.get("method_type") != method:
            raise ValueError(f"Unexpected method metadata in {path}")
        records[name] = result
    for path in RESULTS.glob("*.csv"):
        with path.open(newline="") as file:
            rows = csv.reader(file)
            header = next(rows)
            if header[0] != "method_type" or len(set(header)) != len(header):
                raise ValueError(f"Bad CSV header in {path}")
            first = next(rows)
            if first[0] not in set(METHODS.values()) or len(first) != len(header):
                raise ValueError(f"Bad first CSV row in {path}")
            for row in rows:
                if len(row) != len(header) or row[0] != first[0]:
                    raise ValueError(f"Inconsistent CSV record in {path}")
    hashes = json.loads((DATA/"circuit_truth.json").read_text())["source_sha256"]
    for source, digest in hashes.items():
        if hashlib.sha256((SOURCE_ROOT/source).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Phase 1 source changed: {source}")
    if (len(records["B_tia_parameter_sweep"]["cases"]) != 26
        or len(records["C_tia_stability"]["cases"]) != 31
        or len(records["D_piezo_bias"]["step"]) != 12
        or len(records["D_piezo_bias"]["loop"]) != 30
        or len(records["D_piezo_bias"]["noise"]) != 30
        or len(records["D_piezo_bias"]["ac"]) != 24
        or records["D_piezo_bias"]["tolerance"]["monte_carlo_count"] != 100):
        raise ValueError("Phase 2 sweep coverage incomplete")
    return records


def render(records):
    a, at, b, c, ct, d, dt, _, et = (records[key] for key in METHODS)
    ao = a["loads_and_dc"]["open"]
    ast = a["step"]["open_0p1_to_1nA"]
    ovs = a["step"]["overload"]
    saturation = ao["dc"]["limits"]["positive_current"]
    dct = d["dc"]
    summary = [
        "# STM Phase 2 仿真汇总", "",
        "依据 Phase 1 的 BOM、TEL 与 EPRO2 核对结果生成拓扑。"
        "Phase 2 经 run_phase2.sh 完整运行，使用 ngspice 41。"
        "网表和成功日志分别位于 netlists/ 和 validation/phase2/，"
        "失败后采用同拓扑求解恢复的尝试单独留档。所有 JSON 与 CSV 带有 method_type。",
        "", "## A · PreAmp 跨阻与噪声",
        "", "**真实器件 SPICE 仿真，25 °C、±15 V。** OPA627 官方适配库，"
        "板上 R3=100 MΩ、C8=5 pF，R2=220 Ω，外加输入寄生基准 10 pF。"
        "宏模型本身还含 7 pF 共模和 8 pF 差模电容。连接 ADC 的候选工况含 0/50/150 pF 线缆，"
        "板端 R23=0.470 Ω、C65=330 pF，另以线性 1 MΩ 代表 ADC AFE 标称负载。",
        "", f"- 小信号 DC 跨阻 {ao['dc']['slope_ohm']/1e6:.6f} MΩ，"
        f"输出失调 {ao['dc']['opamp_offset_V']*1e6:.2f} µV，"
        f"等效输入偏移 {ao['dc']['equivalent_input_offset_A']*1e12:.3f} pA。"
        f"正向电流的 1% 非线性阈值夹在 {saturation['last_linear_bracket_A']*1e9:.1f}–"
        f"{saturation['first_1pct_deviation_A']*1e9:.1f} nA，负向同量级。空载平台约 ±12.96 V。"
        "Phase 1 的 ±12.23 V 对应 1 kΩ 负载台架。直接 .dc 至 ±125 nA，深削波采用等值电流保持至平台，确认末段漂移小于 0.2 mV。",
        f"- 低频增益 {ao['terminal']['low_frequency_dB']:.4f} dBΩ，"
        f"带宽 {ao['terminal']['bandwidth_Hz']:.4f} Hz。"
        "50/150 pF 候选线缆对 318 Hz 主极点的影响小于 0.001 Hz，影响主要出现在 MHz 段。",
        f"- 0.1→1 nA 和 1→10 nA 阶跃均约 {ast['rise_10_90_s']*1e3:.3f} ms（10–90%），"
        f"进入 1% / 0.1% 分别需 {ast['settle_1pct_s']*1e3:.3f} / {ast['settle_0p1pct_s']*1e3:.3f} ms，"
        f"过冲低于 0.001%。200 nA、2 ms 过载钳在 {ovs['extreme_output_V']:.3f} V，撤除后 "
        f"{ovs['recovery_settle_0p1pct_s']*1e3:.2f} ms 进入总阶跃的 0.1%，"
        f"{ovs['recover_1pct_of_baseline_signal_s']*1e3:.2f} ms 恢复至 0.1 nA 基准信号的 1%。",
        "- 50/300/1000 Hz 正弦的幅度保持率为 "
        + " / ".join(f"{tone['amplitude_vs_RF']*100:.2f}%" for tone in a["tone"])
        + "，去掉反相后的相位为 "
        + " / ".join(f"{tone['phase_excluding_inversion_deg']:.2f}°" for tone in a["tone"])
        + f"。10 pA、1 ms 脉冲保留 {a['weak_pulse']['fraction_of_quasistatic_peak']*100:.2f}% 准静态峰值。",
        "", "| 积分范围（Hz） | 输出 RMS（µV） | 频率逐点输入参考 RMS（pA） | 准静态等效 SNR=1 / 10（pA） |",
        "| --- | ---: | ---: | ---: |",
    ]
    for row in ao["integrated_noise"]:
        summary.append(f"| 1–{row['band_high_Hz']:,} | {row['output_rms_V']*1e6:.4f} | "
                       f"{row['input_referred_rms_A']*1e12:.4f} | "
                       f"{row['snr1_quasistatic_A']*1e12:.4f} / {row['snr10_quasistatic_A']*1e12:.4f} |")
    summary += [
        "", "积分为一侧谱的平方积分。逐频输入参考将输出除以该频点跨阻，等效于逆滤波。"
        "准静态门限按总输出 RMS 除以直流跨阻，适用于测量窗内近似恒定的电流。"
        f"以 500 kSPS 为混叠观察工况，250 kHz–1 MHz 占该台架 1 Hz–1 MHz 输出噪声方差的 "
        f"{ao['fraction_output_noise_variance_250kHz_to_1MHz']*100:.1f}%。尚无实际采样、抗混叠滤波和折叠噪声。",
        "", f"**理论解析。** RC 极点 {at['pole_Hz']:.4f} Hz。"
        f"R3 在 25 °C 的热噪声为 {at['intrinsic_R3_thermal_A_sqrtHz']*1e15:.3f} fA/√Hz。"
        "模型的 39.2 µV 输入失调单独折算为 0.392 pA，AU 档 280/500 µV 则为 2.8/5.0 pA。"
        "将手册偏置电流 2/10 pA 按同号叠加，得 4.8 pA 典型组合和 15 pA 上界工况。"
        "0.1/1/10 nA 散粒噪声分别为 5.66/17.9/56.6 fA/√Hz，"
        f"约在 {at['shot_equal_resistor_thermal_at_A']*1e9:.3f} nA 与反馈电阻热噪声相当。"
        "低于该电流时低频更容易受 R3 限制。超过该电流后，散粒噪声可在电压噪声尚未主导的频段占优。",
        "",
        "电压噪声项的等效输入谱为 en·|1/Rf+jω(Cf+Cin,total)|。"
        "以外加 5/20/50/100 pF 比较，理想高频噪声增益渐近值为 5/8/14/24 倍。"
        "适配宏模型中该项超过热噪声与输入电流噪声合成值的频点为 "
        + " / ".join(f"{next(row['voltage_noise_dominance_Hz'] for row in a['voltage_noise_dominance'] if row['case']['external_Cin_pF']==v)/1000:.2f} kHz"
                     for v in (5,20,50,100))
        + "。标称 10 pF 为 13.34 kHz。噪声增益的电容性抬升可见于分项频谱。"
        "本批 TIA 跨阻曲线没有显著窄峰。OPA627 宏模型输入电流噪声约 1.58 fA/√Hz，"
        "AU 档选用 100 Hz 典型 2.5 fA/√Hz 作独立平谱敏感度工况，散粒噪声也只作理论叠加。"
        "[TIA 仿真](../data/phase2/A_tia.json) · [噪声理论](../data/phase2/A_analytical.json)",
        "", "## B/C · TIA 参数扫描与稳定性",
        "", "**真实器件 SPICE 仿真。** 26 个 Rf/Cf/Cin 配置和 5 个输出总电容配置。"
        "使用 Tian 两端口电压/电流注入，串联电压源的 DC 值为 0，注入电流的 DC 值为 0。"
        "两次注入和闭环台架的输出工作点差均受 0.1 µV 阈值校验。"
        "相位裕度在返回比幅度降至 0 dB 的交越点读取，未观测到 −180° 交越时，GM 记 null。",
        "", "| Rf（MΩ） | 带宽（Hz） | 100 Hz 输入噪声（fA/√Hz） | 1 Hz–1 MHz 输入 RMS（pA） | 正向 1% 非线性首次采样（nA） |",
        "| ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in b["cases"]:
        if r["case_id"].startswith("rf_"):
            summary.append(f"| {r['Rf_ohm']/1e6:g} | {r['bandwidth_Hz']:.2f} | "
                           f"{r['noise_100Hz_A_sqrtHz']*1e15:.2f} | {r['noise_1Hz_1MHz_input_rms_A']*1e12:.2f} | "
                           f"{r['dc']['limits']['positive_current']['first_1pct_deviation_A']*1e9:.2f} |")
    by = {row["case_id"]:row for row in c["cases"]}
    cy = {row["case_id"]:row for row in ct["cases"]}
    c5, c500 = (by[key]["loop"] for key in ("cin_5p","cin_500p"))
    summary += [
        "", f"实板 Cf=5 pF 下，外加 Cin 从 5 pF 增至 500 pF，环路交越由 {c5['fc_Hz']/1e6:.2f} MHz"
        f" 降至 {c500['fc_Hz']/1e3:.0f} kHz，相位裕度由 {c5['PM_deg']:.1f}° 增至 {c500['PM_deg']:.1f}°。"
        "在扫描范围内，较高的 Cin 使噪声增益增加，并把环路交越推到开环相位滞后较小的频段。"
        f"在 Cin=50 pF、Cf=0.2 pF 的敏感度点，带宽 {by['cf_0.2p_cin_50p']['bandwidth_Hz']/1e3:.2f} kHz，"
        f"相位裕度 {by['cf_0.2p_cin_50p']['loop']['PM_deg']:.2f}°。"
        "0603 与 PCB 的 0.1–0.5 pF 寄生量级用于说明超小 Cf 的实现约束，实际板值待提取。"
        "[ADI 0603 示例](https://www.analog.com/en/resources/technical-articles/transimpedance-amplifier-noise-considerations.html) · "
        "[TI 寄生电容说明](https://www.ti.com/document-viewer/lit/html/SSZTBC4)",
        "",
        "**理论解析对照。** 用 AU 典型开环增益及双极点近似，结合输入与反馈阻抗计算 1/β 和 AOLβ，"
        "55 Ω 常数输出阻抗来自 1 MHz 手册典型点。若输出总电容为 5 nF，"
        f"实板 R2=220 Ω 的仿真 PM 为 {by['output_total_5000p']['loop']['PM_deg']:.2f}°，理论为 "
        f"{cy['output_total_5000p']['loop']['PM_deg']:.2f}°。"
        f"理论短接 R2 时为 {cy['output_total_5000p']['R2_short_counterfactual']['loop']['PM_deg']:.2f}°。"
        "短接曲线只用于理论对照，原理图和实板网表中的 R2 保留。"
        "[参数扫描 CSV](../data/phase2/BC_tia_sweep_summary.csv) · "
        "[真实环路](../data/phase2/C_tia_stability.json) · [理论环路](../data/phase2/C_tia_analytical.json) · "
        "[Tian 等，Striving for small-signal stability](https://kenkundert.com/docs/cd2001-01.pdf)",
        "", "## D · 压电四路与 BIAS",
        "", "**真实器件 SPICE 仿真。** 五颗双运放完整实例化，B 通道按实板接地跟随。"
        "以 DAC 输出针脚作为理想激励边界，使用等值接地电容作为压电电气工况。",
    ]
    low, high = dct["first_1pct_clipping_ideal_command_abs_V"]
    empty = next(row["channels"] for row in d["ac"] if row["axis"]=="x" and row["cap_nF"]==0)
    full = next(row["channels"] for row in d["ac"] if row["axis"]=="x" and row["cap_nF"]==100)
    full_step = next(row["channels"]["X-Z"] for row in d["step"] if row["cap_nF"]==100 and row["stimulus_V"]==5)
    loop = [row["PM_deg"] for row in d["loop"] if row["channel"]=="X-Z"]
    tol = d["tolerance"]["spot_Hz"]["20000"]
    printtol = tol["capacitors_only"]
    dn = next(row["output_noise_rms_V"] for row in d["noise"] if row["channel"]=="BIAS" and row["cap_nF"]==0)
    summary += [
        "", f"- 36 条静态扫描验证 X−Z、−Z−X、Y−Z、−Z−Y 与 −SAMPLE 的传输矩阵。"
        f"压电输出平台落在约 ±13.00–13.01 V，空载 1% 削波偏差在 {low:.2f}–{high:.2f} V 指令之间出现。"
        f"X=Z=10 V 时，−Z−X 为 {dct['X_Z_equal_10V_example_V']['-Z-X']:.3f} V，对应理想命令 −20 V。"
        "在 10 V 与 10.5 V 两个满量程工况均发生削波，BIAS 仍在约 ±10 V 和 ±10.5 V。"
        f"{len(dct['quasistatic_recovered_rays'])} 条困难工况用同拓扑低速斜坡解决收敛，满量程端点均保持到稳定。",
        f"- 空载 X−Z/−Z−X 带宽 {empty['X-Z']['bandwidth_Hz']/1000:.3f}/{empty['-Z-X']['bandwidth_Hz']/1000:.3f} kHz，"
        f"100 nF 加载后为 {full['X-Z']['bandwidth_Hz']/1000:.3f}/{full['-Z-X']['bandwidth_Hz']/1000:.3f} kHz。"
        f"X−Z 的相位裕度由 {loop[0]:.2f}° 到 {loop[-1]:.2f}°。"
        f"5 V、100 nF 时，X−Z 的 0.1% 建立 {full_step['settle_0p1pct_s']*1e6:.1f} µs，"
        f"核心电流峰值 {full_step['max_abs_output_current_A']*1e3:.2f} mA，"
        f"连接器最大斜率 {full_step['max_connector_slew_V_per_us']:.3f} V/µs。"
        "阶跃台架含 4.7 nF 信号滤波，连接器斜率反映该滤波和负载。",
        f"- Viking ARG03DTC3001 的 D 容差代码为 ±0.5%，YAGEO CC0603JRNPO9BN472 为 C0G/NP0、±5%。"
        f"100 次独立均匀蒙特卡洛另加 {d['tolerance']['ngspice_corner_candidates_count']} 组经理论筛选的角点实跑。"
        f"只令差分反馈和分压电容相反偏移 ±5% 时，20 kHz 的配对相位差为 "
        f"{printtol['pair_phase_mismatch_deg']['max_abs']:.2f}°，纯 X/Y 输入泄漏到共模 "
        f"{printtol['X_to_CM']['max_abs']*100:.3f}% V/V，纯 Z 泄漏到差模 "
        f"{printtol['Z_to_DM']['max_abs']*100:.3f}% V/V。角点复核中，20 kHz 共模泄漏达 "
        f"{tol['corner_candidates']['X_to_CM']['max_abs']*100:.2f}% V/V，相位差达 "
        f"{tol['corner_candidates']['pair_phase_mismatch_deg']['max_abs']:.2f}°。"
        "这些是连接器电气串扰，机械位移换算需要压电与装配数据。"
        f"[Viking]({d['tolerance']['BOM_sources']['ARG03DTC3001']['manufacturer_url']}) · "
        f"[YAGEO]({d['tolerance']['BOM_sources']['CC0603JRNPO9BN472']['manufacturer_url']})",
        f"- BIAS 空载从 0.1 Hz 积分到 100 kHz 得 {dn['100000']*1e6:.3f} µV RMS，"
        f"到 1 MHz 为 {dn['1000000']*1e6:.3f} µV RMS。各负载及通道的噪声谱已输出。",
        "",
        f"**理论解析。** 3 kΩ/4.7 nF 的单极点为 {dt['feedback_pole_Hz']/1000:.3f} kHz。"
        "两组输出同时无削波需要 |X|+|Z|≤Vsat 且 |Y|+|Z|≤Vsat。"
        "用空载 13 V 界限估算，当 |Z|=10 V 和 10.5 V 时，单轴指令余量分别只有 3 V 和 2.5 V。"
        "压电经 220 Ω 形成的标称二次极点在 100 nF 时为 7.23 kHz。"
        "BIAS 经隧穿结动态电导耦合，iₙ=(dI/dV)·vₙ。以 10 nS 为示例，"
        f"100 kHz 带宽约为 {dn['100000']*1e7:.2f} fA RMS，实际耦合待确认。"
        "[压电与 BIAS JSON](../data/phase2/D_piezo_bias.json) · [公差 CSV](../data/phase2/D_tolerance_samples.csv) · "
        "[理论结果](../data/phase2/D_analytical.json)",
        "", "## E · 双电池供电树",
        "", "**简化行为级模型仿真。** 双电池各扫描 17–22 V，每包串联 0.05/0.2/0.5 Ω。"
        "按 U14 将电池连接到真实去耦网络和四路独立稳压器钳位模型。"
        "Controller 采用 Phase 1 条件负载，PreAmp 两轨各加 7.5 mA 预算。"
        "输入 LED 采用零正向压降的电流上界工况。电池放电曲线、ESR、温漂、BMS、稳压器环路动态均未知。",
    ]
    ep = {r["regulator"]:r for r in et["example_20V_0p2ohm_at_60C"]}
    cut = {r["regulator"]:r for r in et["thresholds"] if r["Rbat_each_ohm"]==.5}
    summary += [
        "",
        "**理论解析。** 在每包 0.5 Ω 的负载工况下，"
        f"SL7815/L7915CV 达到手册输出精度表的电池开路电压约为 "
        f"{cut['U17']['input_table_min_ideal_BAT_V']:.3f}/{cut['U18']['input_table_min_ideal_BAT_V']:.3f} V。"
        "典型跌落模型的阈值分别约 17.063/16.146 V，后者低于已扫描电压，按模型外推。"
        f"20 V、0.2 Ω 时，U17/U18/U22/U16 理论耗散分别为 "
        + " / ".join(f"{ep[k]['dissipation_W']:.4f} W" for k in ("U17","U18","U22","U16"))
        + "。热分析以 60 °C 环境、125 °C 设计目标算所需板级热阻，列出的厂商封装热阻只作参考。",
        "",
        "以 120 Hz 稳压器 PSRR 和运放 DC PSRR 平坦延伸作灵敏度算例，单路原始电池纹波到 TIA 输出"
        "约有 146.7 dB 抑制，到压电求和输出约有 158.4 dB 抑制。"
        "实物的频率相关 PSRR、共地压降、DAC 基准和 ADC 电源耦合仍待核实。理想电池/R 模型没有开关载波，"
        "绝对噪声与开关电源的定量差还需对方纹波谱、输出阻抗及测量点。"
        "电池充满端也要核对稳压精度，MC7805C 的表列输入上限为 20 V，BD733L5FP-C 的精度表条件为 8–16 V。"
        "[行为级供电扫描](../data/phase2/E_supply_tree.csv) · [热耗散表](../data/phase2/E_regulator_losses_thermal.csv) · "
        "[理论裕量和 PSRR](../data/phase2/E_analytical.json)",
    ]
    (DOCS/"phase2_summary.md").write_text("\n".join(summary)+"\n")


if __name__ == "__main__":
    results = check_outputs()
    render(results)
    print(f"Verified {len(results)} JSON datasets, {len(list(RESULTS.glob('*.csv')))} CSV datasets, "
          f"{len(list(NETLISTS.rglob('bench.cir')))} decks and unchanged Phase 1 sources.")
