"""Publication figures. Raw Phase 2 SPICE and Phase 3 derived curves keep their labels."""
import json
import warnings

import numpy as np
import pandas as pd

from config import PROJECT, VALIDATION, configure_matplotlib
from phase3_common import PHASE3, p2_csv, p2_json
from phase3_fonts import register

configure_matplotlib()
register()
from matplotlib import pyplot as plt
from matplotlib.ticker import FuncFormatter

BLUE, ORANGE, GREEN, PURPLE, GRAY, BLACK = "#0072B2", "#D55E00", "#00876B", "#8056A0", "#64707C", "#253142"
COLORS = (BLUE,ORANGE,GREEN,PURPLE)
FIGURES = PROJECT/"figures"
QA = VALIDATION/"phase3"
plt.rcParams.update({"font.size":11,"axes.titlesize":13,"axes.labelsize":11,
                     "xtick.labelsize":10,"ytick.labelsize":10,"legend.fontsize":9.0,
                     "lines.linewidth":1.85,"legend.frameon":True,"legend.framealpha":.94,
                     "legend.edgecolor":"#dce2e7","axes.labelcolor":BLACK,"text.color":BLACK,
                     "xtick.color":BLACK,"ytick.color":BLACK,"grid.color":"#c8d1da",
                     "grid.alpha":.45,"axes.titlepad":7,"savefig.facecolor":"white"})
LABELS = ("±12.288","±10.24","±6.144","±5.12","±2.56","0–12.288","0–10.24","0–6.144","0–5.12")


def p3(stem):
    return pd.read_csv(PHASE3/f"{stem}.csv")


def p3_json(stem):
    return json.loads((PHASE3/f"{stem}.json").read_text())


def board():
    return p2_json("D_piezo_bias")


def template(title, caption, columns=2):
    fig,axes = plt.subplots(2,columns,figsize=(12.8,8.4) if columns==2 else (15.6,8.5),layout="constrained")
    fig.get_layout_engine().set(h_pad=.1,w_pad=.1,hspace=.14,wspace=.10)
    fig.suptitle(title,fontsize=21,weight="bold",x=.035,ha="left")
    fig.supxlabel(caption,x=.035,ha="left",fontsize=9.0,color=GRAY)
    return fig,axes.ravel()


def panel(ax, index, title, x, y):
    ax.set_title(f"({chr(97+index)})  {title}",loc="left",weight="bold")
    ax.set(xlabel=x,ylabel=y)


def secondary(ax,label):
    other = ax.twinx()
    other.spines["right"].set_visible(True)
    other.grid(False)
    other.set_ylabel(label,color=PURPLE)
    other.tick_params(axis="y",colors=PURPLE)
    return other


def legend(ax,*also,loc="best",ncol=1,**kwargs):
    handles,labels = ax.get_legend_handles_labels()
    for extra in also:
        lines, names = extra.get_legend_handles_labels()
        handles += lines
        labels += names
    ax.legend(handles,labels,loc=loc,ncol=ncol,**kwargs)


def mag(frame,real,imag):
    return np.hypot(frame[real],frame[imag])


def note(ax,message,xy=(.035,.045)):
    ax.text(*xy,message,transform=ax.transAxes,fontsize=9,color=GRAY,
            bbox={"boxstyle":"round,pad=.25","facecolor":"white","edgecolor":"none","alpha":.93})


def save(fig,stem):
    FIGURES.mkdir(exist_ok=True)
    QA.mkdir(parents=True,exist_ok=True)
    with warnings.catch_warnings():
        warnings.filterwarnings("error",message=r"(?i).*glyph.*missing.*")
        warnings.filterwarnings("error",message=r"(?i).*constrained_layout.*")
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        width,height = fig.canvas.get_width_height()
        for ax in fig.axes:
            bounds = ax.get_tightbbox(renderer)
            if bounds is not None and (min(bounds.x0,bounds.y0)<-2 or bounds.x1>width+2 or bounds.y1>height+2):
                raise ValueError(f"{stem} axes outside page {bounds.bounds}")
        titles = [ax.title for ax in fig.axes]+[ax._left_title for ax in fig.axes]
        visible = [t.get_window_extent(renderer) for t in titles if t.get_text()]
        if any(a.overlaps(b) for i,a in enumerate(visible) for b in visible[i+1:]):
            raise ValueError(f"{stem} overlapped subplot titles")
        fig.savefig(FIGURES/f"{stem}.png",dpi=300)
        fig.savefig(FIGURES/f"{stem}.pdf",metadata={"Title":fig._suptitle.get_text(),
                                                    "Subject":"STM Phase 3 research figures"})
    plt.close(fig)


def fig01():
    fig,a=template("双 20 V 电池供电树与稳压余量",
                   "方法来源  电池与稳压器：行为级仿真  ·  精度边界、热阻及 PSRR：理论解析")
    rail=p2_csv("E_supply_tree")
    panel(a[0],0,"输入电压余量","单包电池开路电压（V）","稳压器输入幅值（V）")
    selected=rail[rail.Rbat_each_ohm==.5]
    a[0].plot(selected.battery_OCV_each_V,abs(selected.negative_raw_V),color=BLUE,label="L7915CV 输入")
    a[0].plot(selected.battery_OCV_each_V,selected.positive_raw_V,color=ORANGE,ls=":",label="SL7815 输入")
    for level,color,label in ((18.5,BLUE,"负轨精度下限"),(17.5,ORANGE,"正轨精度下限")):
        a[0].axhline(level,color=color,ls="--",alpha=.7,label=label)
    legend(a[0],loc="upper left",ncol=2)
    panel(a[1],1,"电池内阻压降","单包电池开路电压（V）","串联内阻压降（mV）")
    for color,(ohm,group) in zip(COLORS,rail.groupby("Rbat_each_ohm")):
        for name,style,arm in (("正轨","-","positive_raw_V"),("负轨","--","negative_raw_V")):
            a[1].plot(group.battery_OCV_each_V,1e3*(group.battery_OCV_each_V-abs(group[arm])),
                      color=color,ls=style,label=f"{ohm:g} Ω · {name}")
    legend(a[1],loc="center left",ncol=2)
    panel(a[2],2,"稳压器耗散与热阻约束","单包电池开路电压（V）","耗散（W）")
    losses=p2_csv("E_regulator_losses_thermal")
    t=losses[losses.Rbat_each_ohm==.2]
    for color,(device,x) in zip(COLORS,t.groupby("regulator",sort=False)):
        a[2].semilogy(x.battery_OCV_each_V,x.dissipation_W,color=color,label=device)
    legend(a[2],loc="upper left",ncol=2)
    nominal=t.loc[np.isclose(t.battery_OCV_each_V,20)]
    thermal=" / ".join(f"{v:.0f}" for v in nominal.theta_JA_allowable_C_per_W_at_60C_ambient_125C_limit)
    note(a[2],f"20 V，允许 θJA（°C/W）\nU17 / U18 / U22 / U16：{thermal}",(.035,.22))
    panel(a[3],3,"120 Hz 单轨纹波级联","抑制（dB）","传播检测点")
    power=p2_json("E_analytical")["ripple"][0]
    levels=[power["regulator_PSRR_dB"],power["OPA627_total_rejection_to_output_dB"],
            power["piezo_and_BIAS_rejection_dB"]["-Z-X"]]
    bars=a[3].barh(["稳压输出","TIA 输出","压电求和输出"],levels,color=[BLUE,GREEN,PURPLE],height=.52)
    a[3].bar_label(bars,fmt="%.1f dB",padding=6,fontsize=10)
    a[3].set_xlim(0,185)
    note(a[3],"运放 DC PSRR 平坦延伸算例",(.035,.665))
    save(fig,"fig01_power_supply_headroom")


def fig02():
    fig,a=template("OPA627 前置跨阻放大器的基本性能",
                   "方法来源  真实器件 SPICE：含候选线缆与 ADS8685 线性负载  ·  理论解析：理想 −100 MΩ 延伸线")
    panel(a[0],0,"直流跨阻和饱和","隧道电流（nA）","输出（V）")
    dense=p3("tia_dc_publication_verified")
    held=p2_csv("A_open_overdrive_holds")
    a[0].plot(dense.current_A*1e9,dense.terminal_V,color=BLUE,label="复核直流轨迹")
    a[0].plot(held.tunnel_current_A*1e9,held.terminal_V,"o",color=ORANGE,ms=4,label="过载保持")
    ix=np.array([-180,180])
    a[0].plot(ix,-.1*ix,color=GRAY,ls=":",label="−100 MΩ 理想延伸")
    legend(a[0],loc="upper right")
    panel(a[1],1,"跨阻幅频与相位","频率（Hz）","跨阻幅值（dBΩ）")
    b=secondary(a[1],"相位（扣除反相，°）")
    for color,st,label in zip(COLORS,("A_open","A_cable_0pF","A_cable_50pF","A_cable_150pF"),
                              ("空载","线缆 0 pF","线缆 50 pF","线缆 150 pF")):
        rr=p2_csv(st+"_ac")
        a[1].semilogx(rr.Hz,20*np.log10(mag(rr,"Zt_output_real_ohm","Zt_output_imag_ohm")),
                      label=label,color=color,ls="--" if st.endswith("50pF") else "-")
        if st=="A_open":
            zz=rr.Zt_output_real_ohm+1j*rr.Zt_output_imag_ohm
            b.semilogx(rr.Hz,np.unwrap(np.angle(-zz))*180/np.pi,color=PURPLE,alpha=.66,ls=":",label="空载相位")
    a[1].axvline(318.32,color=GRAY,lw=1,ls=":")
    legend(a[1],b,loc="lower left",ncol=2)
    panel(a[2],2,"阶跃与过载恢复","时间（ms）","相对输出幅度（归一化）")
    for st,label,color in (("A_tran_open_0p1_to_1nA","0.1 → 1 nA",BLUE),
                           ("A_tran_open_1_to_10nA","1 → 10 nA",GREEN),
                           ("A_tran_overload","200 nA，2 ms",ORANGE)):
        r=p2_csv(st)
        base=r.terminal_V.iloc[0]
        y=(r.terminal_V-base)/(r.terminal_V.min()-base)
        a[2].plot(r.time_s*1e3,y,label=label,color=color,ls="--" if color==GREEN else "-")
    legend(a[2],loc="center right")
    a[2].set_xlim(0,9)
    panel(a[3],3,"10 pA 微弱脉冲和正弦","时间（ms）","去直流输出（mV）")
    r=p2_csv("A_weak_pulse_10pA")
    s=p2_csv("A_tone_50Hz")
    a[3].plot(r.time_s*1e3,(r.output_V-r.output_V.iloc[0])*1e3,color=ORANGE,label="1 ms 脉冲")
    keep=s[(s.time_s-s.time_s.iloc[0])<=.02]
    a[3].plot((keep.time_s-keep.time_s.iloc[0])*1e3,(keep.output_V-s.output_V.mean())*1e3,
              color=BLUE,label="50 Hz 正弦")
    legend(a[3],loc="upper left")
    save(fig,"fig02_tia_dc_ac_transient")


def fig03():
    fig,a=template("TIA 噪声分解与检测限",
                   "方法来源  真实器件 SPICE：总噪声与检测门限  ·  理论解析：噪声分项及散粒噪声")
    panel(a[0],0,"输出与频率逐点输入参考","频率（Hz）","输出谱密度（nV/√Hz）")
    r=p2_csv("A_open_noise")
    b=secondary(a[0],"输入参考谱密度（fA/√Hz）")
    a[0].loglog(r.Hz,r.output_V_sqrtHz*1e9,color=BLUE,label="端口输出")
    b.loglog(r.Hz,r.input_A_sqrtHz*1e15,color=PURPLE,ls="--",label="输入参考")
    b.set_xscale("log")
    legend(a[0],b,loc="center left")
    panel(a[1],1,"四类独立噪声源","频率（Hz）","等效输入谱密度（fA/√Hz）")
    r=p2_csv("A_cin_10pF_noise_theory")
    for col,color,label,ls in (("R3_A_sqrtHz",BLUE,"100 MΩ 热噪声","-"),
                               ("OPA_model_in_A_sqrtHz",GRAY,"OPA627 输入电流噪声","-"),
                               ("OPA_macro_en_A_sqrtHz",ORANGE,"OPA627 输入电压噪声","-"),
                               ("shot_0p1nA_A_sqrtHz",GREEN,"散粒 · 0.1 nA","--"),
                               ("shot_1nA_A_sqrtHz",GREEN,"散粒 · 1 nA",":"),
                               ("shot_10nA_A_sqrtHz",GREEN,"散粒 · 10 nA","-.")):
        a[1].loglog(r.Hz,r[col]*1e15,color=color,label=label,ls=ls)
    legend(a[1],loc="upper left",ncol=2)
    panel(a[2],2,"输入寄生电容与噪声增益","频率（Hz）","电压项折算输入（fA/√Hz）")
    for cap,color in zip((5,20,50,100),COLORS):
        raw=p2_csv(f"A_cin_{cap}pF_noise_theory")
        a[2].loglog(raw.Hz,raw.OPA_macro_en_A_sqrtHz*1e15,color=color,label=f"外加 {cap} pF")
        threshold=np.flatnonzero(raw.OPA_macro_en_A_sqrtHz>np.hypot(raw.R3_A_sqrtHz,raw.OPA_model_in_A_sqrtHz))
        if len(threshold):
            i=threshold[0]
            a[2].plot(raw.Hz.iloc[i],raw.OPA_macro_en_A_sqrtHz.iloc[i]*1e15,"o",ms=4,color=color)
    a[2].axhline(12.93,ls=":",color=GRAY)
    legend(a[2],loc="upper left",ncol=2)
    panel(a[3],3,"积分带宽与准静态检测门限","积分上限（Hz），下限 1 Hz","等效电流（pA RMS）")
    q=p2_csv("A_nominal_integrated_noise")
    for col,label,color,style in (("snr1_quasistatic_A","SNR=1",BLUE,"o-"),("snr10_quasistatic_A","SNR=10",ORANGE,"s-"),
                                  ("input_referred_rms_A","逐频输入参考积分",GRAY,"^--")):
        a[3].loglog(q.band_high_Hz,q[col]*1e12,style,color=color,label=label,ms=4)
    legend(a[3],loc="upper left")
    save(fig,"fig03_tia_noise_analysis")


def fig04():
    fig,a=template("TIA 器件参数扫描与环路稳定性",
                   "方法来源  实板拓扑：真实器件 SPICE（Tian 注入）  ·  R2 短接：理论解析对照",3)
    tab=p2_csv("BC_tia_sweep_summary")
    rf=tab[tab.case_id.str.startswith("rf_")]
    panel(a[0],0,"Rf 增益、噪声与饱和权衡","反馈电阻（MΩ）","相对 100 MΩ 的归一化量")
    for col,values,color,mark in (("bandwidth_Hz","带宽",BLUE,"o-"),("saturation_positive_input_A","饱和边界",ORANGE,"s--"),
                                  ("noise_100Hz_A_sqrtHz","100 Hz 噪声",GREEN,"^-")):
        a[0].loglog(rf.Rf_ohm/1e6,rf[col]/rf.loc[rf.case_id=="rf_100M",col].iloc[0],mark,color=color,label=values,ms=4)
    a[0].loglog(rf.Rf_ohm/1e6,rf.Rf_ohm/1e8,color=PURPLE,ls=":",label="标称 DC 增益")
    legend(a[0],loc="upper center")
    panel(a[1],1,"Cf 对带宽的影响","反馈电容（pF）","−3 dB 带宽（Hz）")
    panel(a[2],2,"Cf 对相位裕度的影响","反馈电容（pF）","相位裕度（°）")
    for cap,color in ((10,BLUE),(50,ORANGE)):
        portion=tab[(tab.case_id.str.startswith("cf_"))&(tab.external_Cin_pF==cap)]
        for axis,col in ((a[1],"bandwidth_Hz"),(a[2],"PM_deg")):
            axis.semilogx(portion.Cf_pF,portion[col],"o-",color=color,label=f"外加 Cin={cap} pF",ms=4)
            axis.axvline(5,color=GRAY,ls=":",lw=.8)
    a[1].set_yscale("log")
    for axis in a[1:3]:
        legend(axis,loc="best")
    panel(a[3],3,"Tian 返回比幅频","频率（Hz）","环路增益（dB）")
    for cap,color in zip((5,50,200,500),COLORS):
        r=p2_csv(f"C_cin_{cap}p_loop")
        a[3].semilogx(r.Hz,20*np.log10(mag(r,"loop_real","loop_imag")),color=color,label=f"{cap} pF")
    a[3].axhline(0,color=GRAY,ls=":")
    legend(a[3],loc="lower left",ncol=2)
    panel(a[4],4,"Cin 与环路交越","外加输入电容（pF）","相位裕度（°）")
    c=tab[tab.case_id.str.startswith("cin_")]
    b=secondary(a[4],"交越频率（MHz）")
    a[4].semilogx(c.external_Cin_pF,c.PM_deg,"o-",color=BLUE,label="相位裕度")
    b.semilogx(c.external_Cin_pF,c.fc_Hz/1e6,"s--",color=PURPLE,label="交越频率")
    legend(a[4],b,loc="center right")
    panel(a[5],5,"220 Ω 隔离与容性负载","总负载电容（nF）","相位裕度（°）")
    real=p2_json("C_tia_stability")["cases"]
    theory={r["case_id"]:r for r in p2_json("C_tia_analytical")["cases"]}
    only=[r for r in real if r["case_id"].startswith("output_")]
    cap=[(r["cable_pF"]+330)/1000 for r in only]
    a[5].semilogx(cap,[r["loop"]["PM_deg"] for r in only],"o-",color=BLUE,label="220 Ω · SPICE")
    a[5].semilogx(cap,[theory[r["case_id"]]["loop"]["PM_deg"] for r in only],"^:",color=GREEN,label="220 Ω · 理论")
    a[5].semilogx(cap,[theory[r["case_id"]]["R2_short_counterfactual"]["loop"]["PM_deg"] for r in only],
                  "s--",color=ORANGE,label="短接 · 理论")
    a[5].set_xticks(cap,[f"{x:g}" for x in cap])
    a[5].xaxis.set_minor_formatter(plt.NullFormatter())
    legend(a[5],loc="center right")
    save(fig,"fig04_tia_sweeps_stability")


def fig05():
    fig,a=template("ADS8685 采样、混叠与分辨率",
                   "方法来源  前置频响与噪声：真实器件 SPICE  ·  采样与量化：行为级仿真  ·  折叠与数字平均预算：理论解析",3)
    panel(a[0],0,"10 pA 隧道电流正弦","时间（ms）","去直流输出（mV）")
    r=p3("adc_trace_4_500000")
    keep=r.time_s<=.022
    a[0].plot(r.time_s[keep]*1e3,r.filtered_signal_ac_V[keep]*1e3,color=BLUE,label="采样前 AFE 波形")
    a[0].plot(r.time_s[keep]*1e3,r.output_ac_V[keep]*1e3,".",color=ORANGE,alpha=.68,ms=3,label="±2.56 V 量化抽点")
    legend(a[0],loc="upper right")
    panel(a[1],1,"500 kSPS 相干 FFT","频率（Hz）","频点电压（dBV RMS）")
    for mode,color,label in ((0,GRAY,"±12.288 V"),(4,BLUE,"±2.56 V")):
        frame=p3(f"adc_fft_{mode}_500000").query("0 < Hz <= 3000")
        a[1].plot(frame.Hz,10*np.log10(np.maximum(frame.bin_power_V2,1e-26)),
                  color=color,label=label,alpha=.84,lw=.65)
    legend(a[1],loc="upper right")
    a[1].set_ylim(-166,-56)
    note(a[1],"50 Hz · 10 pA",(.20,.84))
    panel(a[2],2,"AFE 对折叠方差的抑制","ADC 采样率（kSPS）","带外噪声折入基带的方差（µV²）")
    r=p3("adc_alias_phase2_bridge").query("TIA_source=='A_cable_50pF_noise'").sort_values("sample_Hz")
    x=np.arange(3)
    a[2].bar(x-.17,r.direct_alias_variance_V2*1e12,.34,color=GRAY,label="宽带直采")
    a[2].bar(x+.17,r.AFE_alias_variance_V2*1e12,.34,color=GREEN,label="15 kHz 二阶 AFE")
    a[2].set_yscale("log")
    a[2].set_xticks(x,["10","100","500"])
    a[2].set_ylim(.001,6000)
    legend(a[2],loc="upper right",ncol=2,fontsize=8.25)
    panel(a[3],3,"量程、码宽与前置噪声","ADS8685 输入量程（V）","电压（µV）")
    r=p3("adc_resolution_ranges")
    x=np.arange(len(r))
    a[3].semilogy(x,r.lsb_V*1e6,"o-",color=BLUE,label="1 LSB",ms=4)
    a[3].semilogy(x,r.adc_dc_code_rms_V*1e6,"s-",color=ORANGE,label="ADC 中码噪声 RMS",ms=4)
    a[3].semilogy(x,r.quant_uniform_rms_V*1e6,"^--",color=PURPLE,label="理想量化 RMS",ms=4)
    a[3].axhline(r.TIA_1_318Hz_rms_V.iloc[0]*1e6,ls=":",color=GREEN,label="TIA 1–318 Hz RMS")
    a[3].set_xticks(x,LABELS,rotation=48,ha="right")
    a[3].set_ylim(12,645)
    legend(a[3],loc="upper right",ncol=2,fontsize=8.15)
    panel(a[4],4,"过采样的噪声与等效位数","矩形平均样本数（OSR）","最小电流变化（pA RMS）")
    d=p3("adc_OSR_analytical")
    b=secondary(a[4],"噪声等效位数（bit）")
    for key,label,color in (("0x0","±12.288 V",BLUE),("0x4","±2.56 V",ORANGE)):
        q=d.query("range==@key").sort_values("OSR")
        a[4].loglog(q.OSR,q.delta_I_min_A*1e12,"o-",color=color,label=label,ms=4)
        b.semilogx(q.OSR,q.electrical_noise_ENOB,ls="--",color=color,alpha=.57)
    a[4].axvline(786,color=GRAY,ls=":",lw=1)
    a[4].axvline(25000,color=GRAY,ls=":",lw=1)
    legend(a[4],loc="upper center")
    note(a[4],"虚线：等效位数",(.035,.43))
    panel(a[5],5,"自然抖动量级检验","ADS8685 输入量程（V）","量化前合成噪声（LSB RMS）")
    a[5].bar(x,r.prequant_combined_sigma_over_LSB,color=[BLUE if val>=.5 else ORANGE for val in r.prequant_combined_sigma_over_LSB])
    a[5].axhline(.5,ls="--",color=GRAY,label="0.5 LSB 判据")
    a[5].set_xticks(x,LABELS,rotation=48,ha="right")
    a[5].set_ylim(0,1)
    legend(a[5],loc="upper left")
    save(fig,"fig05_ads8685_resolution_limit")


def fig06():
    fig,a=template("压电驱动的削波、动态与串扰",
                   "方法来源  削波边界、频响与阶跃：真实器件 SPICE  ·  光栅和 DAC 台阶：行为级仿真  ·  串扰投影：理论解析",3)
    panel(a[0],0,"X/Z 菱形安全包络","X 指令（V）","Z 指令（V）")
    a[0].fill([0,13,0,-13],[13,0,-13,0],color=BLUE,alpha=.15,label="约 13 V 空载包络")
    a[0].plot([0,13,0,-13,0],[13,0,-13,0,13],color=BLUE,lw=1.4)
    a[0].plot([-10,10,10,-10,-10],[-10,-10,10,10,-10],color=GRAY,ls="--",label="±10 V DAC 边界")
    data=p2_csv("D_dc_clipping_boundary")
    data=data[data.channel.isin(["X-Z","-Z-X"])]
    a[0].scatter(data.x_V,data.z_V,color=ORANGE,s=13,zorder=4,label="SPICE 削波起点")
    a[0].set(xlim=(-14,14),ylim=(-14,14),aspect="equal")
    legend(a[0],loc="lower center",bbox_to_anchor=(.5,-.25),ncol=3,fontsize=7.25,handlelength=1.5)
    panel(a[1],1,"220 Ω 后的闭环幅频","频率（Hz）","X−Z 增益（dB）")
    for cap,color in zip((0,1,10,100),COLORS):
        r=p2_csv(f"D_ac_{cap}nF_x")
        a[1].semilogx(r.Hz,20*np.log10(mag(r,"X-Z_real_V_per_V","X-Z_imag_V_per_V")),
                      color=color,label=f"{cap} nF")
    a[1].set_xlim(1,1e6)
    a[1].axhline(-3,color=GRAY,ls=":",lw=1)
    legend(a[1],loc="lower left",ncol=2)
    panel(a[2],2,"5 V 阶跃（X−Z）","阶跃后时间（µs）","连接器输出（V）")
    for cap,color in zip((0,1,10,100),COLORS):
        r=p2_csv(f"D_step_{cap}nF_5V")
        cut=(r.time_s>=15e-6)&(r.time_s<=245e-6)
        a[2].plot((r.time_s[cut]-20e-6)*1e6,r["X-Z_V"][cut],color=color,label=f"{cap} nF")
    legend(a[2],loc="lower right",ncol=2)
    panel(a[3],3,"100 Hz 光栅折返点","相对折返点时间（µs）","归一化横向指令（V）")
    for cap,color in ((1,BLUE),(100,ORANGE)):
        q=p3(f"piezo_triangle_corner_{cap}nF")
        t=(q.time_s-.0025)*1e6
        if cap==1:
            a[3].plot(t,q.input_V,color=GRAY,ls="--",label="理想三角波")
        a[3].plot(t,q.output_command_equivalent_V,color=color,label=f"{cap} nF")
    legend(a[3],loc="upper center")
    panel(a[4],4,"50 Hz、512 像素台阶平滑","局部时间（µs）","相对起点输出（mV）")
    r=p3("piezo_staircase_example")
    t=(r.time_s-r.time_s.iloc[0])*1e6
    v0=r.ideal_V.iloc[0]
    for key,style,color,label in (("ideal_V","--",GRAY,"连续指令"),("DAC_V",":",BLUE,"DAC 零阶保持"),
                                  ("output_V","-",ORANGE,"100 nF 端口")):
        a[4].plot(t,(r[key]-v0)*1e3,style,color=color,label=label)
    legend(a[4],loc="upper right")
    panel(a[5],5,"公差引起的轴向到共模转换","频率（Hz）","伪 Z / 轴向指令（% V/V）")
    r=p3("piezo_crosstalk_tone")
    stats=r[r.case.str.startswith("mc_")].groupby("scan_Hz").apparent_Z_V_per_command_V
    low,median,high=stats.quantile(.05),stats.median(),stats.quantile(.95)
    a[5].fill_between(median.index,100*low,100*high,color=BLUE,alpha=.16,label="100 次 MC · P5–P95")
    a[5].loglog(median.index,100*median,color=BLUE,label="MC 中位数")
    each=r[r.case.str.startswith("Cdiff")].groupby("scan_Hz").apparent_Z_V_per_command_V.max()
    a[5].loglog(each.index,100*each,color=ORANGE,ls="--",label="仅电容反向 ±5%")
    a[5].set_ylim(6e-6,5)
    legend(a[5],loc="lower right")
    save(fig,"fig06_piezo_clarity_dynamics_crosstalk")


def fig07():
    fig,a=template("压电与 BIAS 的噪声及空间清晰度",
                   "方法来源  运放与阻容噪声：真实器件 SPICE  ·  全链路预算、动态范围及位移折算：理论解析算例")
    panel(a[0],0,"X 差分驱动的全链路噪声","频率（Hz）","输出谱密度（nV/√Hz）")
    r=p3("piezo_noise_spectrum_X1_Xdiff")
    for key,color,label,ls in (("total_V_sqrtHz",BLACK,"总谱","-"),("DAC_V_sqrtHz",ORANGE,"DAC 噪声代理","-."),
                               ("ADR_V_sqrtHz",GREEN,"共享 ADR421","--"),("OPA_V_sqrtHz",BLUE,"运放与阻容",":")):
        a[0].loglog(r.Hz,r[key]*1e9,color=color,label=label,ls=ls)
    legend(a[0],loc="upper right",ncol=2)
    note(a[0],"±10 V 量程，10 nF · X=1 V，Z=0 V")
    panel(a[1],1,"动态范围与噪声等效位数","积分上限（Hz），下限 0.1 Hz","正弦参考动态范围（dB）")
    r=p3("piezo_noise_budget").query("range=='b10' and cap_nF==10 and code_case=='X1'")
    for ch,color,label in (("X-Z",BLUE,"单电极 X−Z"),("Xdiff",ORANGE,"X 差分"),("Zcm_X",GREEN,"Z 共模")):
        q=r[r.projection==ch]
        a[1].semilogx(q.f_high_Hz,q.dynamic_range_dB,"o-",color=color,label=label,ms=4)
    y=a[1].secondary_yaxis("right",functions=(lambda d:(d-1.76)/6.02,lambda e:e*6.02+1.76))
    y.set_ylabel("噪声等效位数（bit）",color=PURPLE)
    y.tick_params(colors=PURPLE)
    legend(a[1],loc="upper right")
    panel(a[2],2,"条件位移清晰度","归一轴向灵敏度（nm/V）","空间步进或噪声（pm）")
    q=p3("piezo_spatial_mapping").query("range=='b10' and band_Hz==1000 and projection=='Xdiff'")
    pos=np.arange(3)
    a[2].bar(pos-.17,q.DAC_step_pm,.34,color=ORANGE,label="1 DAC LSB")
    a[2].bar(pos+.17,q.displacement_rms_pm,.34,color=BLUE,label="X 差分归一化 RMS")
    a[2].set_yscale("log")
    a[2].axhline(10,ls="--",color=GRAY,label="10 pm 比较基准")
    a[2].set_ylim(.004,150)
    a[2].set_xticks(pos,[f"{v:g}" for v in q.sensitivity_nm_per_normalized_command_V])
    legend(a[2],loc="upper left")
    panel(a[3],3,"BIAS 噪声耦合到隧道电流","积分上限（Hz），下限 0.1 Hz","等效隧道电流噪声（fA RMS）")
    data=p3("piezo_bias_current_coupling").query("range=='b10'")
    for color,(s,group) in zip(COLORS,data.groupby("conductance_S")):
        a[3].loglog(group.band_Hz,group.tunnel_current_rms_A*1e15,"o-",color=color,label=f"{s*1e9:g} nS",ms=4)
    legend(a[3],loc="upper left")
    note(a[3],"dI/dV 仅作参数化算例",(.55,.06))
    save(fig,"fig07_piezo_clarity_noise_spatial")


if __name__ == "__main__":
    for plot in (fig01,fig02,fig03,fig04,fig05,fig06,fig07):
        plot()
        print(f"{plot.__name__}: exported PNG and PDF",flush=True)
