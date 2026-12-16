"""Validate Phase 3 datasets and final PDF/PNG exports, then render the stage summary."""
import csv
import json
import re
import subprocess

import numpy as np
import pandas as pd
from PIL import Image

from config import DOCS, PROJECT, VALIDATION
from phase3_common import METHODS, PHASE3

FIGS = [
    ("fig01_power_supply_headroom", "双电池供电余量"),
    ("fig02_tia_dc_ac_transient", "TIA 基本性能"),
    ("fig03_tia_noise_analysis", "TIA 噪声与检测限"),
    ("fig04_tia_sweeps_stability", "TIA 扫参与环路稳定性"),
    ("fig05_ads8685_resolution_limit", "ADC 混叠与分辨率"),
    ("fig06_piezo_clarity_dynamics_crosstalk", "压电动态、削波与串扰"),
    ("fig07_piezo_clarity_noise_spatial", "压电、BIAS 与位移清晰度"),
]
RANGE_TEXT = ("±12.288","±10.24","±6.144","±5.12","±2.56","0–12.288","0–10.24","0–6.144","0–5.12")


def table(stem):
    return pd.read_csv(PHASE3/f"{stem}.csv")


def data(stem):
    return json.loads((PHASE3/f"{stem}.json").read_text())


def numeric_qa():
    count = 0
    for file in PHASE3.glob("*.csv"):
        with file.open(newline="") as handle:
            rd = csv.reader(handle)
            head = next(rd)
            if head[0]!="method_type" or len(set(head))!=len(head):
                raise ValueError(f"Bad CSV columns in {file}")
            first = next(rd)
            if first[0] not in METHODS or len(first)!=len(head):
                raise ValueError(f"Invalid data method or width in {file}")
            if any(len(row)!=len(head) or row[0]!=first[0] for row in rd):
                raise ValueError(f"Inconsistent width or method in {file}")
            count += 1
    for file in PHASE3.glob("*.json"):
        obj = json.loads(file.read_text(),parse_constant=lambda _: (_ for _ in ()).throw(ValueError(file)))
        if obj.get("method_type") not in METHODS:
            raise ValueError(f"Bad method type in {file}")
    resolution = table("adc_resolution_ranges")
    dither = resolution.prequant_combined_sigma_over_LSB
    if len(resolution)!=9 or sum(dither>=.5)!=7:
        raise ValueError("Missing ADC ranges or incorrect threshold classification")
    alias = table("adc_alias_phase2_bridge")
    reference = alias.query("sample_Hz==500000 and TIA_source=='A_open_noise'").iloc[0]
    if not (.38<reference.direct_alias_fraction<.40 and reference.alias_suppression_dB>49):
        raise ValueError("Phase 2 alias bridge inconsistent with the source PSD")
    osr=table("adc_OSR_analytical")
    if len(osr)!=81 or not osr.query("OSR in [786,2500,25000]").ADC_below_TIA.all():
        raise ValueError("Decimation coverage or comparison incorrect")
    tones=table("adc_tone_metrics")
    if len(tones)!=78 or len(tones.query("clipped_fraction==1"))!=24:
        raise ValueError("Missing transient/FFT cases, or wrong unipolar polarity")
    noise=table("piezo_noise_budget")
    if not np.allclose(noise.total_rms_V**2,noise.ADR_rms_V**2+noise.DAC_proxy_rms_V**2+noise.real_spice_OPA_rms_V**2):
        raise ValueError("Invalid independent-source noise budget")
    cf=table("piezo_shared_reference_coefficients").query("range=='b10' and cap_nF==10")
    if not (abs(cf.query("code_case=='zero'").common_Vref_gain_near_DC_V_per_V).max()<1e-10
            and abs(cf.query("code_case=='XeqZ5' and projection=='X-Z'").common_Vref_gain_near_DC_V_per_V.iloc[0])<1e-5):
        raise ValueError("Shared reference cancellation check failed")
    dc=data("tia_dc_publication_check")["sweeps"]
    if any(row["accepted_DC_points"]!=1001 or row["max_KCL_residual_A"]>8e-15 for row in dc.values()):
        raise ValueError("Unverified TIA physical branch")
    return count


def run_tool(args):
    result=subprocess.run(args,check=True,capture_output=True,text=True,timeout=40)
    if result.stderr.strip():
        raise RuntimeError(f"{args[0]}: {result.stderr}")
    return result.stdout


def vector_qa():
    results = []
    preview = VALIDATION/"phase3"/"pdf_previews"
    preview.mkdir(parents=True,exist_ok=True)
    for name,_ in FIGS:
        pdf=PROJECT/"figures"/f"{name}.pdf"
        png=pdf.with_suffix(".png")
        info=run_tool(["pdfinfo",str(pdf)])
        fonts=run_tool(["pdffonts",str(pdf)])
        images=run_tool(["pdfimages","-list",str(pdf)])
        text=run_tool(["pdftotext",str(pdf),"-"])
        if (not re.search(r"(?m)^Pages:\s+1$",info) or len(images.strip().splitlines())!=2
            or not re.search(r"NotoSansCJKSC-Regular\s+CID TrueType\s+Identity-H\s+yes\s+yes\s+yes",fonts)
            or not re.search(r"NotoSansCJKSC-Bold\s+CID TrueType\s+Identity-H\s+yes\s+yes\s+yes",fonts)
            or not all(re.search(c,text) for c in ("方法来源","频率" if name[3:5] not in ("01","07") else "\\("))
            or "(a)" not in text or "(d)" not in text
            or "\uFFFD" in text):
            raise ValueError(f"Vector PDF check failed for {name}")
        with Image.open(png) as i:
            i.verify()
        with Image.open(png) as i:
            dpi=i.info.get("dpi",(0,0))
            pixels=i.size
        if not all(abs(d-300)<.1 for d in dpi) or any(d<2400 for d in pixels):
            raise ValueError(f"Not publication-resolution: {png}")
        run_tool(["pdftoppm","-scale-to","1450","-singlefile","-png",str(pdf),str(preview/name)])
        results.append({"figure":name,"pixels":pixels,"dpi":dpi,"pdf_pages":1,
                        "pdf_embedded_CID_TrueType_with_ToUnicode":True,"pdf_image_objects":0,
                        "pdf Chinese source footer and subplot labels extracted":True})
    (VALIDATION/"phase3"/"figure_checks.json").write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n")
    return results


def summary(count,figures):
    raw=table("adc_resolution_ranges")
    aliases=table("adc_alias_phase2_bridge")
    file=data("ads8685_datasheet")
    tv=table("adc_tone_metrics")
    av=table("adc_OSR_analytical")
    stm=table("piezo_staircase_metrics")
    gl=table("piezo_major_carry_glitch")
    dn=table("piezo_dynamic_tracking")
    zs=table("piezo_Z_step_metrics")
    ct=table("piezo_crosstalk_raster_summary")
    clipped=table("piezo_clipping_metrics")
    noise=table("piezo_noise_budget")
    sens=table("piezo_shared_reference_coefficients")
    spatial=table("piezo_spatial_mapping")
    bc=table("piezo_bias_current_coupling")
    load=table("piezo_DAC_DC_loading_sensitivity")
    tia=data("tia_dc_publication_check")["sweeps"]
    lines=[
        "# STM Phase 3 仿真与图表汇总","",
        f"run_phase3.sh 完成 ADC、压电和图表三项工作，输出 {count} 份 CSV 和 7 对 PNG/PDF。"
        "真实器件 SPICE、行为级仿真、理论解析分别以 real_spice、behavioral_sim、analytical 标记。"
        "采样、DAC 码、压电等效负载和机械灵敏度均按工况列明。",
        "", "## TIA 直流数据复核", "",
        f"绘图复核在 Phase 2 密集直流表中检出空载 {tia['open']['original_phase2_dense_outliers_above_5mV']} 个、"
        f"ADC 线性负载 {tia['adc']['original_phase2_dense_outliers_above_5mV']} 个偏离物理解的点。"
        "对两个原拓扑重新进行 ±125 nA、0.25 nA 步进的 ngspice 实验。"
        f"每组 1,001 点均通过输入工作点、R3 电流平衡及增益连续性检查，最大 KCL 残差 "
        f"{max(x['max_KCL_residual_A'] for x in tia.values()):.2e} A。"
        "图 2 采用复核轨迹及独立过载平台。ADC 分析继续使用 Phase 2 小信号复数频响、噪声谱和独立 DC 请求点。"
        "[复核记录](../data/phase3/tia_dc_publication_check.json) · [偏差审计表](../data/phase3/tia_dc_phase2_outlier_audit.csv)",
        "", "## ADS8685 采样、混叠和分辨率", "",
        "ADS8685IPWR 为 16 位、最大 500 kSPS，PW 封装内部基准为 4.096 V。"
        "数据手册给出二阶 AFE 的 15 kHz（−3 dB）与 2.5 kHz（−0.1 dB），"
        f"通过两点拟合得到 Q≈{file['AFE']['fitted_Q']:.3f}。"
        "有四档量程的标称输入阻抗为 1.2 MΩ，其余为 1.0 MΩ。"
        "动态表列 SNR/SINAD 典型为 90–92 dB，ADS8685 的 THD/SFDR 典型分别为 −112/114 dB。"
        "INL/DNL 典型 ±0.5/±0.4 LSB，最大 ±1.2/±0.7 LSB。失调典型幅值 0.2 mV，双极性最大 1 mV、单极性最大 2 mV。"
        "中码直方图报的是量化后的码方差，行为仿真按码均值和方差反推量化前噪声，独立保留 SNR 换算值，避免重复计入量化噪声。"
        "[ADS8685 参数 JSON](../data/phase3/ads8685_datasheet.json) · [TI 手册](https://www.ti.com/lit/ds/symlink/ads8685.pdf)",
        "", "| 量程（V） | 1 LSB（µV / pA） | 中码噪声（µV RMS） | 量化前合成抖动（LSB RMS） |",
        "| --- | ---: | ---: | ---: |",
    ]
    for label,r in zip(RANGE_TEXT,raw.itertuples()):
        lines.append(f"| {label} | {r.lsb_V*1e6:.2f} / {r.lsb_input_A*1e12:.3f} | "
                     f"{r.adc_dc_code_rms_V*1e6:.1f} | {r.prequant_combined_sigma_over_LSB:.3f} |")
    lines+=[
        "",
        f"50 pF 候选线缆与实板 ADC 端接工况下，TIA 输出积分噪声在 1–318 Hz、1–15 kHz、1–1 MHz 分别为 "
        f"{raw.TIA_1_318Hz_rms_V.iloc[0]*1e6:.2f}、{raw.TIA_1_15kHz_rms_V.iloc[0]*1e6:.2f}、"
        f"{raw.TIA_1_1MHz_rms_V.iloc[0]*1e6:.2f} µV RMS。经过 AFE 的总幅值为 "
        f"{raw.TIA_AFE_1_1MHz_rms_V.iloc[0]*1e6:.2f} µV RMS。"
        "九档原始码均由 ADC 中码噪声主导。318 Hz 以下的 TIA 分项预算以 100 MΩ 热噪声为主，"
        "约 0.514 nA 时散粒噪声达到电阻热噪声量级，偏置大于该值仍需把散粒噪声加回实验预算。",
        "正 1 nA 偏置经反相 TIA 后令四档单极性量程削波。反向偏置工况另行运行，量程寄存器和实际电流极性仍需实机确认。",
        "", "| 采样率（kSPS） | 直采折叠占比（%） | AFE 后折叠占比（%） | 折叠方差抑制（dB） |",
        "| ---: | ---: | ---: | ---: |",
    ]
    for r in aliases.query("TIA_source=='A_cable_50pF_noise'").itertuples():
        lines.append(f"| {r.sample_Hz/1000:g} | {r.direct_alias_fraction*100:.3f} | "
                     f"{r.AFE_alias_fraction*100:.5f} | {r.alias_suppression_dB:.2f} |")
    old=aliases.query("TIA_source=='A_open_noise' and sample_Hz==500000").iloc[0]
    a0=tv.query("range=='0x0' and sample_Hz==500000 and input_tone_peak_A < 5e-11").iloc[0]
    a4=tv.query("range=='0x4' and sample_Hz==500000 and input_tone_peak_A < 5e-11").iloc[0]
    lines +=[
        "",
        f"Phase 2 空载 PSD 在 500 kSPS 时的 38.87% 带外方差，用同一 AFE 模型复算后，折叠方差抑制 "
        f"{old.alias_suppression_dB:.2f} dB。以上积分只使用已仿真的 1 Hz–1 MHz PSD。",
        f"50 Hz、10 pA 峰值的相干 FFT 中，±12.288 V 和 ±2.56 V 的弱信号 SINAD 为 "
        f"{a0.sinad_dB:.2f}/{a4.sinad_dB:.2f} dB，SFDR 为 {a0.sfdr_dBc:.2f}/{a4.sfdr_dBc:.2f} dBc。"
        "表列的满幅折算等效位数和弱信号等效位数均单列。合成 INL/DNL 扰动用于敏感度试算。",
        "", "| 有效带宽 | 500 kSPS 平均样本数 | ±12.288 V ADC/TIA RMS | ±12.288 V 最小 ΔI | ±2.56 V 最小 ΔI |",
        "| ---: | ---: | ---: | ---: | ---: |",
    ]
    for band,m in ((318,786),(100,2500),(10,25000)):
        left=av.query("OSR==@m and range=='0x0'").iloc[0]
        right=av.query("OSR==@m and range=='0x4'").iloc[0]
        lines.append(f"| {band} Hz | {m:,} | {left.adc_to_TIA_rms_ratio:.3f} | "
                     f"{left.delta_I_min_A*1e12:.4f} pA | {right.delta_I_min_A*1e12:.4f} pA |")
    lines+= [
        "",
        "白码噪声与有色 TIA 谱经矩形平均的理论预算显示，三档有效带宽下九档 ADC 随机噪声均低于 TIA。"
        "±12.288 V 与 ±10.24 V 在典型直方图拟合下分别为 0.498/0.489 LSB，低于 0.5 LSB 经验判据。"
        "其余七档达到该量级。行为仿真记录了三种分数码相位的均值偏差和组间波动。"
        "平均收益取决于样本相关性和自然抖动，静态失调、增益漂移和 INL 仍需校准。"
        "[行为模型](../data/phase3/ads8685_analysis.json) · [理论预算](../data/phase3/ads8685_analytical.json) · "
        "[抽取试算](../data/phase3/adc_OSR_trials.csv)",
        "", "## 压电四路和 BIAS 的六维清晰度", "",
        "AD5761RBRUZ 为 16 位 B 档。±10、±5、±3、0–10 V 的 1 LSB 分别为 "
        "305.18、152.59、91.55、152.59 µV。INL 最大 ±2 LSB，16/20 V 单极性档为 ±4 LSB，DNL 最大 ±1 LSB。"
        "20/10 V 阶跃至 1 LSB 的典型建立分别为 9/7.5 µs，512 LSB 阶跃为 5 µs。"
        "±10 V 主进位毛刺为典型 8 nV·s、15 mV；同档 10 kHz 噪声密度为 80 nV/√Hz，100 kHz 积分 35 µV RMS，"
        "均为外部基准测试。DAC 典型直流输出阻抗为 0.5 Ω，±10 V 档输出温度系数最大幅值 3 ppm FSR/°C。"
        "ADR421BRZ 的 2.500 V 基准初值 ±1 mV，温漂典型/最大 1/3 ppm/°C。"
        "0.1–10 Hz 噪声为 1.75 µVpp，1 kHz 为 80 nV/√Hz。"
        "最大负载调整率 70 ppm/mA 对应静态输出阻抗等效上界约 0.175 Ω，宽带阻抗随频率变化。"
        "[参数与手册溯源](../data/phase3/piezo_datasheet_parameters.json) · "
        "[ADI AD5761R](https://www.analog.com/media/en/technical-documentation/data-sheets/AD5761R_5721R.pdf) · "
        "[ADI ADR421](https://www.analog.com/en/products/adr421.html)",
        "",
    ]
    stair=stm.query("range=='b10' and line_frequency_Hz==50 and pixels_per_line==512 and cap_nF==100").iloc[0]
    impulse=gl.query("range=='b10' and channel=='X-Z' and cap_nF==100").iloc[0]
    q=dn.query("projection=='Xdiff' and line_Hz==100 and cap_nF==100").iloc[0]
    zq=zs.query("projection=='Zcm_X' and cap_nF==100").iloc[0]
    wc=clipped.query("X_peak_V==8 and Z_DC_V==10 and cap_nF==10").iloc[0]
    refplus=sens.query("range=='b10' and cap_nF==10 and code_case=='XeqZ5' and projection=='X-Z'").iloc[0]
    refminus=sens.query("range=='b10' and cap_nF==10 and code_case=='XeqZ5' and projection=='-Z-X'").iloc[0]
    vals=noise.query("range=='b10' and cap_nF==10 and code_case=='X1' and f_high_Hz==1000").set_index("projection")
    xn=vals.loc["Xdiff"]; sd=vals.loc["X-Z"]
    bias=vals.loc["BIAS"]
    sp=spatial.query("range=='b10' and projection=='Xdiff' and band_Hz==1000")
    bi=bc.query("range=='b10' and band_Hz==1000 and conductance_S==1e-8").iloc[0]
    lc=load.query("case=='Z10_X1' and axis=='z'").iloc[0]
    lines +=[
        f"1. **台阶和毛刺。** ±10 V、50 Hz、512 像素、25.6 kHz 更新、100 nF 场景下，"
        f"线性段去趋势台阶 RMS 从 {stair.input_ripple_rms_V*1e3:.3f} mV 降到 "
        f"{stair.output_ripple_rms_V*1e3:.3f} mV（{stair.ripple_change_dB:.1f} dB）。"
        f"保留手册面积和峰值的孤立等效毛刺，在 X−Z 只剩 {impulse.output_peak_abs_V*1e6:.0f} µV 峰值"
        f"（{impulse.peak_change_dB:.1f} dB）。毛刺原形和极性待测。",
        f"2. **噪声与共用基准。** 由传递式 Vout=Vref·(mD/65536−c)，固定码时基准灵敏度为 Vout/Vref。"
        "±10 V 档全跨度系数为 8，单码输出相对零点的灵敏度为 −4 至 +4，中码为 0。"
        f"X=Z=5 V 时，X−Z 与 −Z−X 的近 DC 共享基准系数分别约为 {refplus.common_Vref_gain_near_DC_V_per_V:.2g} 和 "
        f"{refminus.common_Vref_gain_near_DC_V_per_V:.2f}。"
        "各路复数系数按同一 ADR421 随机源先相加再平方。"
        f"±10 V、X=1 V、Z=0 V、10 nF、0.1–1 kHz 下，单电极与 X 差分总噪声为 "
        f"{sd.total_rms_V*1e6:.2f}/{xn.total_rms_V*1e6:.2f} µV RMS，DR 为 "
        f"{sd.dynamic_range_dB:.1f}/{xn.dynamic_range_dB:.1f} dB，噪声等效位数 "
        f"{sd.noise_limited_bits:.2f}/{xn.noise_limited_bits:.2f}。"
        "DAC 噪声代理来自外部基准的综合规格，实验室基准分量无法拆除，板上共享基准单列叠加属于预算算例。",
        f"3. **动态保真。** 100 Hz、100 nF 的归一 X 差分相位滞后为 "
        f"{abs(q.triangle_fundamental_phase_deg):.3f}°，相当于 {q.fundamental_delay_s*1e6:.1f} µs，"
        f"三角波拐点峰值损失 {q.corner_peak_loss_pct:.3f}%。1 V Z 指令阶跃的 0.1% 电气建立时间为 "
        f"{zq.settle_to_0p1pct_s*1e6:.1f} µs。"
        "三角波跟踪、相位和正弦 THD 扫描覆盖 1/10/50/100 Hz 与 1/10/100 nF。Z 阶跃使用闭环系统的指令边界，未代入未知的 STM 控制器。",
        f"4. **差共模串扰。** ±0.5% R、±5% C 的 100 次结果投影到 1 V 峰值三角扫描，"
        f"50 Hz 时 P95 电气伪 Z 为 {ct.query('scan_Hz==50').MC_p95_apparent_Z_rms_V.iloc[0]*1e3:.3f} mV RMS。"
        f"仅电容反向失配时，1→100 Hz 的伪 Z 从 {ct.iloc[0].capacitors_only_max_apparent_Z_rms_V*1e6:.3f} µV "
        f"增至 {ct.iloc[-1].capacitors_only_max_apparent_Z_rms_V*1e6:.2f} µV RMS。"
        "在 20 kHz 单频处同一电容工况的泄漏约 0.754% V/V。机械高度须用实装灵敏度换算。",
        f"5. **无削波工作区。** 两轴按各自 |轴向指令|+|Z|≤约 13 V 的条件规划。"
        f"50 Hz、X 峰值 8 V、Z=10 V、10 nF 时，每电极约 {wc.clip_fraction_electrode_plus*100:.1f}% 周期被钳位，"
        f"完整差分基波降至线性值的 {wc.diff_gain_clipped_relative*100:.1f}%，THD 为 {wc.diff_THD_clipped_dBc:.1f} dBc。"
        f"另以 DAC 标称 0.5 Ω 做 DC 负载敏感度，Z 驱动四个输入支路，名义小信号负载约 750 Ω，"
        f"低于 DAC 手册 ±10 V 档的 1 kΩ 表征负载；Z=10 V、X=Y=1 V 工况估计下降 {abs(lc.deviation_V)*1e3:.2f} mV。",
        "6. **位移与偏置。** 按归一化轴向指令（全差分的一半）取 2/10/50 nm/V，"
        "±10 V 档的 1 LSB 对应 "+"/".join(f"{v:.3f}" for v in sp.DAC_step_pm)+" pm，"
        "0.1–1 kHz 的归一 X 噪声折算为 "+"/".join(f"{v:.4f}" for v in sp.displacement_rms_pm)+" pm RMS。"
        "50 nm/V 场景的码步超过 10 pm 比较基准。"
        f"同一 50 Hz 光栅在 10 nm/V 假设下，未校准的示例 P95 伪 Z 对应 "
        f"{sp.query('sensitivity_nm_per_normalized_command_V==10').pseudo_Z_from_1V_XY_triangle_50Hz_MC_p95_pm.iloc[0]:.1f} pm RMS。"
        f"BIAS 同带宽全链路预算 {bias.total_rms_V*1e6:.2f} µV RMS，dI/dV=10 nS 时等效 {bi.tunnel_current_rms_A*1e15:.1f} fA RMS。",
        "",
        "[压电行为仿真](../data/phase3/piezo_clarity.json) · [端到端理论预算](../data/phase3/piezo_analytical.json) · "
        "[分项噪声表](../data/phase3/piezo_noise_budget.csv) · [参数化位移表](../data/phase3/piezo_spatial_mapping.csv)",
        "", "## 科研图版", "",
        "每张图同时输出 300 DPI PNG 与单页矢量 PDF。PDF 嵌入 Noto Sans CJK SC Regular/Bold TrueType，"
        "中文和子图编号可提取，图页面没有嵌入位图。自动通过字体、边界与标题重叠检查，"
        "PDF 单页预览保存在 validation/phase3/pdf_previews/。",
        "",
    ]
    for name,label in FIGS:
        lines.append(f"- {label}  [PNG](../figures/{name}.png) · [矢量 PDF](../figures/{name}.pdf)")
    (DOCS/"phase3_summary.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    count=numeric_qa()
    figures=vector_qa()
    summary(count,figures)
    print(f"Verified {count} CSV tables, {len(list(PHASE3.glob('*.json')))} JSON datasets and {len(figures)} PNG/PDF pairs.")
