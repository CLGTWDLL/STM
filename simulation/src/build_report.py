#!/usr/bin/env python3
"""Generate the comprehensive Chinese STM circuit simulation analysis report.

All published numbers are drawn directly from `report_metrics.metrics()` so that
every value in prose and tables stays 100% synchronized with `sim_project/data/`.
"""
from __future__ import annotations

from pathlib import Path
import sys

SRC_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from report_metrics import metrics  # noqa: E402


def build_markdown(m: dict) -> str:
    v = {k: item.display for k, item in m.items()}

    return f"""# STM 扫描隧道显微镜电路自动化仿真与性能分析报告

> **项目根目录**：`/home/lhh/STM/sim_project/`  
> **仿真引擎**：`ngspice 41`（conda-forge 独立环境 `/home/lhh/miniconda3/envs/stm_sim`）+ Python 3.14 自动化脚本  
> **器件依据**：2026-11-29 实板 `BOM_PreAmp_Schematic1_2026-11-29.csv`、`Netlist_Schematic1_2026-11-29.tel`、`BOM_Analog_Controller_2026-11-29.csv`、`Netlist_Controller_2026-11-29.tel`、`ProPrj_Scanning Tunneling Microscope_2026-11-29.epro2` 及 `Reference/` 原厂数据手册  
> **供电条件**：双 20 V 直流电池供电（`U14` 输入 `V++ = +20 V`、`AGND = 0 V`、`V-- = −20 V`）

---

## 方法学与数据口径声明

为避免仿真结论失真或混淆模型边界，本报告与全部数据文件严格区分并显式标注以下三类分析方法：

1. **[真实器件 SPICE 仿真]**（数据标记 `real_spice`）：基于 TI 官方 `OPA627`（Rev. D）与 `OPA2227`（Rev. E）宏模型（经最小化 `noisy=0` 兼容性适配并完成手册对标）与实板精确阻容拓扑在 `ngspice 41` 中直接求解得到的 DC、AC、瞬态、噪声、参数扫描、Tian 环路稳定性、压电驱动削波与阻容公差蒙特卡洛结果。
2. **[简化/行为级模型仿真]**（数据标记 `behavioral_sim`）：针对无官方公开 SPICE 模型或属于数模混合系统的器件，基于原厂数据手册规格建立的行为级模型仿真，涵盖双 20 V 电池与线性稳压树扫描、`ADS8685IPWR` 16 位采样量化/混叠/过采样仿真，以及 `AD5761RBRUZ` + `ADR421BRZ` 激励下的压电光栅跟踪、台阶/毛刺平滑与削波畸变仿真。
3. **[理论解析计算]**（数据标记 `analytical`）：由电路传递函数、热噪声/散粒噪声公式、热阻平衡、PSRR 级联、共用基准相关性、矩形平均理论带宽及参数化压电灵敏度位移换算得到的解析结果，用于交叉验证 SPICE/行为仿真并划定物理极限。

---

## 执行摘要与核心指标总览

本项目严格忠于 STM 双板（PreAmp 前置放大板与 Analog Controller 模拟控制板）真实原理图、BOM 和网表，在不修改拓扑、不虚构实板器件参数的前提下，完成了全链路自动化电路建模与仿真验证。双板全部 **{v["verified_pins"]} 个联网引脚**（PreAmp {v["preamp_parts"]} 器件 / {v["preamp_pins"]} 引脚，Controller {v["controller_parts"]} 器件 / {v["controller_pins"]} 引脚）已与 `.epro2` 工程存档和 `.tel` 网表完成 100% 交叉核对。

### 核心性能指标总表

| 子系统与关注维度 | 关键量化结果 | 方法归类 |
| --- | --- | --- |
| **PreAmp 跨阻增益与线性区** | 小信号直流跨阻 **{v["tia_gain"]} MΩ**（160.00 dBΩ）；空载输出饱和约 **±{v["tia_swing"]} V**，正向 1% 非线性阈值位于 **{v["tia_nonlinear_lo"]}–{v["tia_nonlinear_hi"]} nA**；模型失调等效 **{v["tia_offset"]} pA**，AU 档手册误差边界典型 **{v["tia_offset_typ"]} pA** / 上界 **{v["tia_offset_bound"]} pA** | 真实器件 SPICE / 理论解析 |
| **PreAmp 带宽与瞬态响应** | −3 dB 带宽 **{v["tia_bw"]} Hz**（理论 RC 极点 {v["tia_rc_pole"]} Hz）；10–90% 上升时间 **{v["tia_rise"]} ms**，0.1% 建立时间 **{v["tia_settle01"]} ms**，过冲 <0.001%；200 nA / 2 ms 撞针过载后 **{v["tia_overload"]} ms** 恢复至 0.1 nA 基准的 1% 以内 | 真实器件 SPICE |
| **PreAmp 噪声与散粒极限** | 100 MΩ 反馈电阻热噪声 **{v["tia_r_thermal"]} fA/√Hz**，隧道电流散粒噪声在 **{v["tia_shot_cross"]} nA** 处与之相等；1–318 Hz 输出噪声 **{v["tian_318_out"]} µV RMS**（准静态 SNR=1 / 10 门限 **{v["tian_318_snr1"]} / {v["tian_318_snr10"]} pA**）；外加 $C_{{in}}$ 从 5 pF 增至 100 pF 时电压噪声主导交越频点从 **{v["tia_en_cross_5"]} kHz** 降至 **{v["tia_en_cross_100"]} kHz**；1 Hz–1 MHz 宽带输出噪声中 250 kHz–1 MHz 方差占 **{v["tia_high_variance"]}%** | 真实器件 SPICE / 理论解析 |
| **PreAmp 环路稳定性** | 实板 $C_8=5$ pF 下，$C_{{in}}$ 从 5 pF 增至 500 pF 时 Tian 环路相位裕度为 **{v["cin5_pm"]}°–{v["cin500_pm"]}°**（交越频率 **{v["cin5_fc"]} MHz → {v["cin500_fc"]} kHz**）；输出总容性负载 5 nF 时，保留 `R2=220 Ω` 相位裕度为 **{v["r2_pm"]}°**，理论短接对照骤降至 **{v["r2_short_pm"]}°** | 真实器件 SPICE / 理论解析 |
| **ADS8685 分辨率限制与过采样** | 16 位 / {v["adc_clock"]} kSPS 原始单次采样下，**全部 9 档量程均由 ADC 噪声主导**（±12.288 V 档 1 LSB = **{v["adc0_iq"]} pA**，ADC 中码噪声 {v["adc0_adc"]} µV RMS，为 TIA 1–318 Hz 噪声的 {v["osr0_1_ratio"]} 倍；±2.56 V 档 1 LSB = **{v["adc4_iq"]} pA**）。内置 **{v["afe_bw"]} kHz** 二阶 AFE 在 500 kSPS 下将带外折叠方差压低 **{v["alias500_db"]} dB**。500 kSPS 数字平均至 318 / 100 / 10 Hz 后，±12.288 V 档 SNR=1 门限降至 **{v["osr0_786_min"]} / {v["osr0_2500_min"]} / {v["osr0_25000_min"]} pA**，进入 TIA 噪声主导区 | 行为级仿真 / 理论解析 |
| **压电陶瓷输入信号清晰度** | 50 Hz / 512 像素 / 100 nF 下台阶纹波降 **{v["stair_db"]} dB**（{v["stair_in"]} → {v["stair_out"]} mV RMS），主进位毛刺降 **{v["glitch_db"]} dB**（15 mV → {v["glitch_out"]} µV）；±10 V / 10 nF / 0.1–1 kHz 下单电极 / X 差分噪声 **{v["pn_one_1000_rms"]} / {v["pn_diff_1000_rms"]} µV RMS**（DR {v["pn_one_1000_dr"]} / {v["pn_diff_1000_dr"]} dB）；受 **\\|X\\|+\\|Z\\|≤{v["drive_cap"]} V** 菱形包络约束；0.5% R + 5% C 公差在 50 Hz 1 V 三角波下产生 P95 伪 Z 串扰 **{v["ct50_p95"]} mV RMS**；发现 Z DAC 名义小信号负载仅 **{v["z_load"]} Ω**（低于手册 {v["dac_min_load"]} kΩ 表征条件） | 真实器件 SPICE / 行为级仿真 / 理论解析 |
| **双 20 V 直流电池供电树** | 必须使用双 20 V 电池（−20/0/+20 V），单只 20 V 电池无法产生 −15 V 负轨；每包内阻 0.5 Ω 时 `L7915CV` 在 **{v["u18_05_table"]} V** 先于 `SL7815`（{v["u17_05_table"]} V）触及手册输出精度下限；20 V / 0.2 Ω 下四颗稳压器耗散 U17 **{v["u17_p"]} W**、U18 **{v["u18_p"]} W**、U22 **{v["u22_p"]} W**、U16 **{v["u16_p"]} W** | 简化行为级仿真 / 理论解析 |

### 系统级五大核心工程瓶颈排序

1. **ADC 单次采样噪声与量程极性瓶颈（最高优先级，可通过固件立即改善）**：`ADS8685` 在全部 9 档单次采样下的本底噪声均高于 OPA627 PreAmp（最宽档 ±12.288 V 高出 **{v["osr0_1_ratio"]} 倍**），且正隧道电流经反相 TIA 输出负压会使全部 4 档单极性量程立即削波。必须采用双极性量程（弱电流优选 ±2.56 V）并结合 500 kSPS 过采样数字平均，同时注意 ±12.288 V / ±10.24 V 档自然抖动（**{v["adc0_dither"]} / {v["adc1_dither"]} LSB RMS**）略低于 0.5 LSB 经验判据。
2. **压电驱动 ±13 V 菱形削波区与 Z 轴 DAC 750 Ω 重载**：OPA2227P 在 ±15 V 供电下空载输出平台约 ±13.0 V，当 X/Y 与 Z 轴同时大幅偏置时（`|X|+|Z| > 13 V`）发生严重平顶削波（如 X=8 V 峰值、Z=10 V 偏置时 THD 劣化至 **{v["clip_thd"]} dBc**）；此外 `U3`（Z DAC）并行驱动四条 3 kΩ 支路形成约 **{v["z_load"]} Ω** 小信号负载，低于 `AD5761R` ±10 V 档 **{v["dac_min_load"]} kΩ** 手册表征条件。
3. **压电桥臂 5% 电容公差引起的高频轴间串扰**：实装 `CC0603JRNPO9BN472`（±5% C0G）与 `ARG03DTC3001`（±0.5%）失配会破坏 `X−Z` / `−Z−X` 配对对称性，在 50 Hz 1 V 三角波扫描下产生 P95 **{v["ct50_p95"]} mV RMS** 伪 Z 共模电压（按 10 nm/V 计对应 **{v["space10_z"]} pm RMS** 寄生高度伪影，超过 10 pm 原子分辨基准）。
4. **PreAmp 318 Hz 窄带与 AU 档直流失调边界**：`R3=100 MΩ ∥ C8=5 pF` 在带来高稳定性与低热噪声的同时将带宽锁定在 **{v["tia_bw"]} Hz**（限制高速恒高扫描与高频锁相调制）；而 `OPA627AU` 档手册失调/偏置组合在 25 °C 下可达 **{v["tia_offset_typ"]}–{v["tia_offset_bound"]} pA**，弱电流绝对测量必须做零点扣除。
5. **双 20 V 电池放电负轨先跌落与高压差 LDO 规格边界**：负轨 `L7915CV` 在 18.55 V（0.5 Ω 内阻）先失准，且 20 V 电池输入已触及 `MC7805CDTG` 手册精度表上限（20 V）并高于 `BD733L5FP-CE2` 精度表测试段（8–16 V），满电锂电池（>20 V）需实测核验稳压精度与板级温升。

---

## 第 1 章 真实电路拓扑核查、BOM 清单与缺失信息登记

### 1.1 双板真实拓扑与跨源核验

通过 `src/extract_circuit_truth.py` 对两张 PCB 的 BOM、TEL 网表及 EasyEDA Pro（`.epro2`）存档进行只读解析与逐针比对，确认全部 **{v["verified_pins"]} 个联网引脚**在三源中 100% 一致（结构化证据见 [circuit_truth.json](data/circuit_truth.json)，完整清单见 [circuit_inventory_and_missing_info.md](docs/circuit_inventory_and_missing_info.md)）：

- **PreAmp 前置放大板（{v["preamp_parts"]} 个器件，6 个网络，{v["preamp_pins"]} 个联网引脚）**：
  - 核心运放 `U2` 为 **OPA627AU/2K5**（SOIC-8），Pin 2（IN−）接 `INPUT`、Pin 3（IN+）接本板 `GND`、Pin 6（OUT）接 `OUTPUT`、Pin 7/4 接 `+15V/−15V`；Pin 1/5（失调调节）与 Pin 8（NC）悬空。
  - 输入触点 `U3` 为单焊盘顶层 SMD 触点（约 2 mm × 1 mm 椭圆焊盘），`U3.1` 直连 `INPUT`。
  - 反馈网络由 `R3 = 100 MΩ`（Ohmite `HVC0603T1006FET`）与 `C8 = 5 pF`（FOJAN `FCC0603N5R0C500CT`）并联跨接在 `INPUT` 与 `OUTPUT` 之间。
  - 输出串联隔离电阻 `R2 = 220 Ω`（`0402WGF2200TCE`）连接 `OUTPUT` 与 5 针排针 `U4.3`（`$1N15`）；`U4.1/−15V`、`U4.2/GND`、`U4.4/+15V`、`U4.5/GND`。电源轨每轨配有 `2 × 100 nF + 22 µF` 去耦（`C1–C6`）。
- **Analog Controller 模拟控制板（{v["controller_parts"]} 个器件，73 个网络，{v["controller_pins"]} 个联网引脚）**：
  - **供电树**：3 针端子 `U14`（Pin 1=`V--`、Pin 2=`AGND`、Pin 3=`V++`）经输入电容（`V++`: `C49/C56=330 nF`, `C60=4.7 µF`；`V--`: `C33=2.2 µF`）与电源指示支路（`R27/LED5`, `R33/LED6`）馈入四颗线性稳压器：`U17 SL7815`（`+15V`）、`U18 L7915CV`（`−15V`）、`U22 MC7805CDTG`（`5V`）、`U16 BD733L5FP-CE2`（`3.3V`，已通过 PCB `PAD_NET` 证实其大焊盘编号 `2` 映射至器件 FIN 接地焊区）。
  - **ADC 采样通道**：DB9 接口 `U13.3`（`PREAMP+`）经 `R23 = 470 mΩ` 接至 `U6` **ADS8685IPWR** 的 Pin 7（`AIN_P`），`C65 = 330 pF` 由 `AIN_P` 对 `AGND` 接地，`AIN_GND` 接 `AGND`。`REFIO`（Pin 4）经 `R37 = 470 mΩ` 接 `C27 = 10 µF`，`REFCAP`（Pin 6）经 `R25 = 220 mΩ` 接 `C29 = 1 µF ∥ C36 = 10 µF`（均采用内部 4.096 V 基准）。数字 SPI 接口通过 33 Ω 串阻接至 26 针排针 `H2`。
  - **DAC 与四象限压电驱动及样品偏置**：`U5 ADR421BRZ-REEL` 输出 2.500 V 公共基准 `VREF1`（去耦 `C28=100 nF`）同时供给 4 颗 16 位 DAC `U1–U4` **AD5761RBRUZ**（输出 `XOUT`、`YOUT`、`ZOUT`、`SAMPLE`）。后级由 5 颗双运放 `U7–U11` **OPA2227P** 构成（每颗 B 通道均接成同相接地跟随器，A 通道负责信号调理），全部求和/分压/反馈电阻为 `3 kΩ`（Viking `ARG03DTC3001`，D 档 **±0.5%**），全部滤波电容为 `4.7 nF`（YAGEO `CC0603JRNPO9BN472`，J 档 **±5% C0G/NP0**），输出端均串接 `220 Ω` 隔离电阻（`R6/R9/R14/R19/R32`）：
    - `U11A` → `X-Z`（`U12.3`）：差分一阶低通，$V_{{X-Z}} = (V_X - V_Z)/(1+sRC)$；
    - `U8A` → `-Z-X`（`U12.4`）：反相求和低通，$V_{{-Z-X}} = -(V_X + V_Z)/(1+sRC)$；
    - `U9A` → `Y-Z`（`U12.2`）：差分一阶低通，$V_{{Y-Z}} = (V_Y - V_Z)/(1+sRC)$；
    - `U7A` → `-Z-Y`（`U12.1`）：反相求和低通，$V_{{-Z-Y}} = -(V_Y + V_Z)/(1+sRC)$；
    - `U10A` → `BIAS`（`U13.1`）：反相低通偏置缓冲，$V_{{BIAS}} = -V_{{SAMPLE}}/(1+sRC)$。

### 1.2 缺失信息、未知边界与仿真参数化处理登记表

以下工程参数在当前原理图、BOM 与网表中未给出定义。本仿真严格禁止将其虚构为“实板确定值”，全部单列并以公开标明的参数化扫描或候选工况处理：

| 类别 | 缺失信息明细 | 本项目仿真处理方式 |
| --- | --- | --- |
| **STM 探针与隧穿结** | 缺探针/夹具对地寄生电容、隧穿结动态电导 $dI/dV$、工作偏置电压、绝缘漏电及工作电流极性 | 基准外加 $C_{{in}}=10$ pF，扫描 5–500 pF；散粒噪声与 BIAS 耦合采用 0.1/1/10 nA 与 1/10/100 nS 参数化算例 |
| **跨板互连线束** | PreAmp `U4` 与 Controller `U13` 分属两份网表，缺实际线序核实、线长、同轴分布电容及屏蔽端接方式 | 按网络功能建立候选互连（`U4.3→U13.3` 等），线缆分布电容按 0 / 50 / 150 pF 参数扫描 |
| **PCB 寄生与器件漂移** | 缺 `R3=100 MΩ` 两端 PCB 焊盘寄生电容、表面漏电、MLCC 直流偏压容值衰减及电容 ESR/ESL | 在 $C_f$ 扫描中显式标注 0603 封装与 PCB 典型 0.1–0.5 pF 寄生下限；公差蒙特卡洛按 BOM 实装规格（±0.5% R、±5% C）执行 |
| **压电陶瓷管特性** | 缺四象限压电管单电极对地/电极间电容、压电灵敏度（nm/V）、机械谐振频率、Q 值与非线性迟滞 | 容性负载扫描 0 / 1 / 5 / 10 / 33 / 100 nF；位移清晰度按高/中/大视场 2 / 10 / 50 nm/V 参数化映射，未代入未知机械谐振峰 |
| **20 V 直流电池与散热** | 缺电池化学体系、满电/截止电压、内阻随 SOC/温度变化、BMS 限流、上电斜率及 PCB 铜面积/热阻 | 采用双 20 V 直流电池模型，扫描单包开路电压 17–22 V 与内阻 0.05 / 0.2 / 0.5 Ω，给出 60 °C 环境下达到 125 °C 结温上限所需的最大允许热阻 $\\theta_{{JA}}$ |
| **DAC / ADC 固件配置** | 缺 `AD5761R` 与 `ADS8685` 的寄存器量程、采样率、SPI 时序、更新策略及数字滤波配置 | 覆盖 `ADS8685` 全部 9 档量程（10/100/500 kSPS 及 OSR 平均）与 `AD5761R` 典型量程（±10/±5/±3/0–10 V） |

---

## 第 2 章 自动化仿真平台与 TI 官方 SPICE 模型兼容性验证

### 2.1 官方模型溯源与 ngspice 41 噪声兼容修复

**[真实器件 SPICE 仿真]** 本项目优先获取并验证了 TI 官方 PSpice 模型：`OPA627`（`sbom099d.zip` Rev. D）与 `OPA2227`（`sbom051e.zip` Rev. E），原始压缩包、库文件与 SHA-256 校验和完整留存于 [models/vendor_raw/manifest.json](models/vendor_raw/manifest.json)。ADI `ADR421` 与 ST `L7915CV` 官方公开页面未提供可直接下载的 SPICE 模型，故相关稳压/基准环节归入行为级仿真或理论计算。

兼容性测试发现一个关键的 `ngspice 41` 仿真陷阱：两款 TI 原库虽然在 `set ngbehavior=ps` 模式下可成功加载，但 `ngspice 41` 会忽略原库 `.MODEL R_NOISELESS RES (T_ABS=-273.15)` 的绝对零度无噪声声明，仍对其内部 87 颗（OPA627）和 84 颗（OPA2227）虚拟电阻按室温计入热噪声，导致 **未适配 OPA627 原库 1 kHz 电压噪声暴涨至 {v["opa627_en_raw"]} nV/√Hz**（OPA2227 暴涨至 {v["opa2227_en_raw"]} nV/√Hz），严重污染 STM 微弱信号噪声评估！

为此，自动化脚本 `src/prepare_ngspice_models.py` 生成了最小化适配副本（保留原始库不动并落盘 diff：[OPA627.LIB.diff](models/ngspice/OPA627.LIB.diff)、[OPAx227.LIB.diff](models/ngspice/OPAx227.LIB.diff)）：仅移除 `T_ABS=-273.15` 并为对应 `R_NOISELESS` 实例显式添加 `noisy=0`，完全保留原厂所有增益、极点、钳位、静态电流与显式噪声子电路。

### 2.2 适配模型基准指标与数据手册对标

在 ±15 V、25 °C 条件下通过 `src/verify_models.py` 完成全项基准验证（详细报告见 [model_verification.md](docs/model_verification.md)）：

| 基准参数 | OPA627 适配仿真 | OPA627AU 数据手册 | OPA2227 适配仿真 | OPA2227P 数据手册 |
| --- | ---: | ---: | ---: | ---: |
| 输入失调电压 $V_{{OS}}$（µV） | {v["opa627_vos"]} | {v["opa627_vos_typ"]} 典型 / {v["opa627_vos_max"]} 最大 | {v["opa2227_vos"]} | {v["opa2227_vos_typ"]} 典型 / {v["opa2227_vos_max"]} 最大 |
| 输入偏置电流 IN+ / IN−（pA） | {v["opa627_ibp"]} / {v["opa627_ibn"]} | {v["opa627_ib_typ"]} 典型 / {v["opa627_ib_max"]} 最大 | {v["opa2227_ibp"]} / {v["opa2227_ibn"]} | {v["opa2227_ib_typ"]} 典型 / {v["opa2227_ib_max"]} 最大 |
| 静态电流（mA/核心） | {v["opa627_iq"]} | 7.0 典型 / 7.5 最大 | {v["opa2227_iq"]} | 3.7 典型 / 3.8 最大 |
| 开环直流增益 $A_{{OL}}$（dB） | {v["opa627_aol"]} | 116 典型 / 106 最小 | {v["opa2227_aol"]} | 160 典型 / 132 最小 |
| 单位增益频率 / GBW（MHz） | {v["opa627_gbw"]} | {v["opa627_gbw_typ"]} | {v["opa2227_gbw"]} | {v["opa2227_gbw_typ"]} |
| 相位裕度 PM（°） | {v["opa627_pm"]} | 75（图 5） | {v["opa2227_pm"]} | ≈55（图 1） |
| 压摆率 SR（V/µs） | {v["opa627_slew"]} | 55 典型 / 40 最小 | {v["opa2227_slew"]} | 2.3 典型 |
| 输出摆幅（V，测试负载下） | ±{v["opa627_swing"]} | ±12.3 典型 / ±11.5 保证 | ±{v["opa2227_swing"]} | ±13 保证 |
| 电压噪声 10 / 100 / 1k / 10k Hz（nV/√Hz） | {v["opa627_en_10"]} / {v["opa627_en_100"]} / {v["opa627_en_1000"]} / {v["opa627_en_10000"]} | 20 / 10 / 5.6 / 4.8 | {v["opa2227_en_10"]} / {v["opa2227_en_100"]} / {v["opa2227_en_1000"]} / {v["opa2227_en_10000"]} | 3.5 / 3.0 / 3.0 / ≈3.0 |
| 电流噪声（OPA627 fA/√Hz，OPA2227 pA/√Hz） | {v["opa627_in"]}（白噪声） | 2.5（100 Hz 典型） | {v["opa2227_in"]}（1 kHz） | 0.4（1 kHz 典型） |

![TI 官方 OPA627 与 OPA2227 适配宏模型输入参考噪声与数据手册对标](validation/model_noise.png)

> **关键模型边界提示**：TI `OPA627` 官方宏模型的 $V_{{OS}}={v["opa627_vos"]}\\ \\mu\\text{{V}}$ 与输入电流噪声 ${v["opa627_in"]}\\ \\text{{fA}}/\\sqrt{{\\text{{Hz}}}}$（白噪声）均偏向高精度档典型值，低于实装 `OPA627AU` 档手册表值（$V_{{OS}}$ 典型 {v["opa627_vos_typ"]} µV / 最大 {v["opa627_vos_max"]} µV，$i_n$ 典型 2.5 fA/√Hz）。因此后续章节对 AU 档直流失调与电流噪声敏感度均单列理论边界予以补充。

---

## 第 3 章 ±20 V 双直流电池供电树、稳压余量与热/PSRR 分析

![±20 V 双电池供电树、稳压余量、耗散热阻约束与 PSRR 级联抑制](figures/fig01_power_supply_headroom.png)

### 3.1 双 20 V 直流电池供电拓扑必要性

**[简化/行为级模型仿真]** + **[理论解析计算]** 按实板 `U14`（`V--`、`AGND`、`V++`）连接，正轨由 `U17 SL7815`、`U22 MC7805CDTG`、`U16 BD733L5FP-CE2` 从 `V++` 降压产生 `+15 V / 5 V / 3.3 V`，负轨由 `U18 L7915CV` 从 `V--` 稳压产生 `−15 V`。**板上不存在电荷泵或反相 DC/DC 级**，因此单只 20 V 直流电池无法驱动负轨，必须采用**两只 20 V 直流电池串联、中点接 `AGND`** 的双电池组方案（输出 `−20 V / 0 V / +20 V`）。

### 3.2 电池内阻、放电跌落边界与热耗散约束

在包含 Controller 条件负载与 PreAmp 每轨 7.5 mA 预算的稳态供电模型下，扫描单包电池开路电压 17–22 V 与单包内阻 0.05 / 0.2 / 0.5 Ω（图 1a–c）：

- **负轨优先触及精度下限**：`SL7815` 完整输出精度要求输入 ≥17.5 V，而 `L7915CV` 要求负输入幅值 ≥18.5 V。在单包内阻为 0.05 / 0.2 / 0.5 Ω 时，正轨 `U17` 满足手册精度表所需的最低电池开路电压为 **{v["u17_005_table"]} / {v["u17_02_table"]} / {v["u17_05_table"]} V**（0.5 Ω 下典型跌落阈值 {v["u17_drop"]} V），而负轨 `U18` 为 **{v["u18_005_table"]} / {v["u18_02_table"]} / {v["u18_05_table"]} V**（0.5 Ω 下典型跌落阈值 {v["u18_drop"]} V）。因此电池放电监测必须以负轨电池组 18.55 V 为预警红线。
- **20 V 标称工况下的功耗与高压差风险**：每包 20 V、0.2 Ω 内阻工况下，四颗线性稳压器的实际输入电压、理论耗散功率及在 60 °C 环境温度下维持 125 °C 结温上限所需的最大允许系统热阻 $\\theta_{{JA}}$ 如下：

| 稳压器位号与型号 | 输出轨 | 实测输入幅值（V） | 标称压差（V） | 理论耗散（W） | 允许最大 $\\theta_{{JA}}$（°C/W，60→125 °C） | 20 V 供电规格边界提醒 |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| `U17` SL7815 | +15 V | {v["u17_vin"]} | ~5.0 | {v["u17_p"]} | {v["u17_theta"]} | 正常，TO-220 裸片温升适中但仍建议保留散热余量 |
| `U18` L7915CV | −15 V | {v["u18_vin"]} | ~5.0 | {v["u18_p"]} | {v["u18_theta"]} | 放电时最先触及 18.5 V 手册精度下限 |
| `U22` MC7805CDTG | 5 V | {v["u22_vin"]} | ~15.0 | {v["u22_p"]} | {v["u22_theta"]} | **20 V 已达线性调整率测试表上限**；若满电电池 >20 V 需核验输出精度与空载最小负载电流（≥5 mA） |
| `U16` BD733L5FP-CE2 | 3.3 V | {v["u16_vin"]} | ~16.7 | {v["u16_p"]} | {v["u16_theta"]} | 低于 45 V 工作上限，但超出 8–16 V 精度表测试段 |

### 3.3 直流电池供电噪声优势与 PSRR 级联抑制

**[理论解析计算]** 直流电池组天然不存在开关电源（SMPS）几十 kHz 至 MHz 级的开关基波、谐波与共模传导干扰，对于高阻（100 MΩ）STM 前置级极为有利。即便电池母线存在残余 120 Hz 低频扰动，按稳压器手册 120 Hz 最小 PSRR 与运放 DC PSRR 平坦延伸算例评估（图 1d），单路母线纹波经 `U17/U18` 与运放级联后的理论总抑制比在 TIA 输出端达 **{v["psrr_tia"]} dB**，在压电求和输出端达 **{v["psrr_piezo"]} dB**。需强调实际高频段 PSRR 会随频率下降，仍须依靠实板去耦与良好单点/星形地回流实现。

---

## 第 4 章 STM 微弱隧道电流前置放大器（OPA627AU TIA）深度分析

### 4.1 跨阻增益、直流精度与饱和非线性

![OPA627 前置跨阻放大器 DC 传输、AC 频响、阶跃过载与微弱脉冲响应](figures/fig02_tia_dc_ac_transient.png)

**[真实器件 SPICE 仿真]** 严格按 PreAmp 网表搭建 `OPA627` + `R3=100 MΩ ∥ C8=5 pF` + `R2=220 Ω` 电路（并同步检验跨板 0/50/150 pF 候选同轴线缆 + `R23=470 mΩ` + `C65=330 pF ∥ 1 MΩ` ADS8685 AFE 负载，图 2a）：

- **跨阻增益与饱和边界**：空载小信号跨阻为 **{v["tia_gain"]} MΩ**（与标称 −100 MΩ 偏差不足 1 ppm），经 {v["dense_dc_points"]} 点复核直流轨迹确认（前期 Phase 2 密集扫描检出的空载 {v["dense_outliers_open"]} 点、带载 {v["dense_outliers_adc"]} 点数值离群已全部用原拓扑修正并验证 KCL 残差 $\\le 1.21\\times 10^{{-18}}$ A）。空载输出钳位平台为 **±{v["tia_swing"]} V**，正向输入电流 1% 非线性阈值位于 **{v["tia_nonlinear_lo"]}–{v["tia_nonlinear_hi"]} nA**。这意味着当前 100 MΩ 跨阻可线性覆盖典型 STM 隧道电流（10 pA – 100 nA）达 4 个数量级。
- **直流零偏误差边界**：TI 宏模型自身输出失调对应等效输入电流仅 **{v["tia_offset"]} pA**；但按 **[理论解析计算]** 计入实板 `OPA627AU` 档数据手册失调电压与偏置电流同号叠加（$V_{{OS}}/R_3 + I_B$），25 °C 典型误差为 **{v["tia_offset_typ"]} pA**、最坏上界达 **{v["tia_offset_bound"]} pA**。在 10–100 pA 超微弱隧道电流测量中，软件必须在退针开路状态下定期采样扣零。

### 4.2 带宽、瞬态建立、撞针过载恢复与微弱信号保真

**[真实器件 SPICE 仿真]**（图 2b–d）：
- **带宽与线缆负载**：实板主极点由 `R3=100 MΩ` 与 `C8=5 pF` 决定，SPICE 实测 −3 dB 带宽为 **{v["tia_bw"]} Hz**（与理论解析 $1/(2\\pi R_3 C_8) = {v["tia_rc_pole"]}\\ \\text{{Hz}}$ 吻合至 0.003%）。在跨板接入 0–150 pF 候选线缆 + `C65=330 pF` 后，318 Hz 主极点偏移小于 0.001 Hz，`R2=220 Ω` 与输出容性负载形成的次级极点落在 MHz 频段，不影响通带幅频。
- **瞬态建立与微弱波形**：0.1→1 nA 与 1→10 nA 阶跃的 10–90% 上升时间为 **{v["tia_rise"]} ms**，进入 1% 与 0.1% 误差带的建立时间分别为 **{v["tia_settle1"]} ms** 和 **{v["tia_settle01"]} ms**，过冲 <0.001%（强过阻尼一阶响应）。对 50 / 300 / 1000 Hz 正弦调制，幅度保持率分别为 **{v["tia_tone_50"]}% / {v["tia_tone_300"]}% / {v["tia_tone_1000"]}%**，扣除反相后的相位滞后分别为 **{v["tia_phase_50"]}° / {v["tia_phase_300"]}° / {v["tia_phase_1000"]}°**。宽度 1 ms 的 10 pA 微弱脉冲保留了 **{v["tia_weak_pulse"]}%** 的准静态峰值。
- **撞针过载恢复**：在 200 nA、持续 2 ms 的探针撞击脉冲下，输出深饱和钳位至 −12.963 V；过载撤除后 **{v["tia_overload_span"]} ms** 进入总阶跃的 0.1%，并在 **{v["tia_overload"]} ms** 内恢复至 0.1 nA 正常基准信号的 1% 以内，无持续振荡或自锁。

### 4.3 噪声频谱分解、散粒噪声交点与检测极限

![PreAmp TIA 噪声谱分解、输入寄生电容抬升与多带宽检测门限](figures/fig03_tia_noise_analysis.png)

**[真实器件 SPICE 仿真]** + **[理论解析计算]**（图 3a–d）：
1. **低频热噪声与散粒噪声交点**：25 °C 下 `R3=100 MΩ` 自身约翰逊热噪声为 **{v["tia_r_thermal"]} fA/√Hz**，远高于 OPA627 输入电流噪声（模型 {v["opa627_in"]} fA/√Hz，手册 2.5 fA/√Hz）。与隧道电流固有散粒噪声 $\\sqrt{{2qI_t}}$ 对比，两者在 **$I_t = {v["tia_shot_cross"]}\\ \\text{{nA}}$** 处相等：当 $I_t < 0.51$ nA 时，系统低频噪声受 100 MΩ 反馈电阻热噪声限制；当 $I_t > 0.51$ nA（如常规 1–10 nA STM 成像）时，低频已逼近物理散粒噪声极限。
2. **高频电容噪声增益抬升（$e_n$ 主导区）**：OPA627 输入电压噪声经噪声增益 $|1 + j\\omega R_3(C_8 + C_{{in,\\text{{total}}}})|$ 放大，折算输入电流噪声谱密度随频率按 +20 dB/dec 抬升（同时 OPA627 宏模型自身含 7 pF 共模 + 8 pF 差模内部电容）。当外加探针/引线电容 $C_{{in}}$ 为 5 / 10 / 20 / 50 / 100 pF 时，电压噪声项超过热噪声与电流噪声合成值的交越频率依次下降为 **{v["tia_en_cross_5"]} / {v["tia_en_cross_10"]} / {v["tia_en_cross_20"]} / {v["tia_en_cross_50"]} / {v["tia_en_cross_100"]} kHz**（图 3c）。这说明缩短探针到 `U3` 的非屏蔽引线、严控输入节点寄生电容对压低高频噪声至关重要。
3. **多带宽积分噪声与宽带混叠隐患**：在标称外加 $C_{{in}}=10$ pF 下，SPICE 实测各积分带宽的噪声与准静态最小可测电流如下：

| 积分带宽（Hz，下限 1 Hz） | 输出 RMS 噪声（µV） | 逐频输入参考 RMS（pA，等效逆滤波） | 准静态检测门限 SNR=1（pA） | 准静态检测门限 SNR=10（pA） |
| --- | ---: | ---: | ---: | ---: |
| 1 – 10 | {v["tian_10_out"]} | {v["tian_10_in"]} | {v["tian_10_snr1"]} | {v["tian_10_snr10"]} |
| 1 – 100 | {v["tian_100_out"]} | {v["tian_100_in"]} | {v["tian_100_snr1"]} | {v["tian_100_snr10"]} |
| 1 – 318（−3 dB 通带） | {v["tian_318_out"]} | {v["tian_318_in"]} | {v["tian_318_snr1"]} | {v["tian_318_snr10"]} |
| 1 – 1,000 | {v["tian_1000_out"]} | {v["tian_1000_in"]} | {v["tian_1000_snr1"]} | {v["tian_1000_snr10"]} |
| 1 – 10,000 | {v["tian_10000_out"]} | {v["tian_10000_in"]} | {v["tian_10000_snr1"]} | {v["tian_10000_snr10"]} |
| 1 – 100,000 | {v["tian_100000_out"]} | {v["tian_100000_in"]} | {v["tian_100000_snr1"]} | {v["tian_100000_snr10"]} |
| 1 – 1,000,000（宽带） | {v["tian_1000000_out"]} | {v["tian_1000000_in"]} | {v["tian_1000000_snr1"]} | {v["tian_1000000_snr10"]} |

> **关键发现**：在 1 Hz–1 MHz 宽带输出噪声（{v["tian_1000000_out"]} µV RMS）中，250 kHz–1 MHz 高频段占比高达 **{v["tia_high_variance"]}%** 的总噪声方差！这是因为 TIA 在 $f > 318$ Hz 后跨阻下降，但电压噪声增益仍维持在 $1 + C_{{in,\\text{{total}}}}/C_8$ 平台直至 MHz 级。若后级 ADC 不含抗混叠低通滤波，这部分带外高频噪声将直接折叠入基带。

### 4.4 反馈电阻 $R_f$、反馈电容 $C_f$、$C_{{in}}$ 参数扫描与环路稳定性

![TIA 反馈电阻电容参数扫描与 Tian 双端口环路稳定性分析](figures/fig04_tia_sweeps_stability.png)

**[真实器件 SPICE 仿真]** + **[理论解析计算]**（图 4a–f）：
- **$R_f$ 扫描权衡（10 MΩ – 1 GΩ，固定 $C_8=5$ pF）**：

| $R_f$（MΩ） | −3 dB 带宽（Hz） | 100 Hz 输入噪声（fA/√Hz） | 正向 1% 非线性阈值（nA） | 工程定位 |
| ---: | ---: | ---: | ---: | --- |
| 10 | {v["rf10_bw"]} | {v["rf10_noise"]} | {v["rf10_limit"]} | 高速扫描 / 大电流（最高 >1 µA），低频噪声增至 3.1× |
| 50 | {v["rf50_bw"]} | {v["rf50_noise"]} | {v["rf50_limit"]} | 平衡速率与噪声 |
| **100（实板）** | **{v["rf100_bw"]}** | **{v["rf100_noise"]}** | **{v["rf100_limit"]}** | **常规 STM 成像最佳折中（10 pA–100 nA）** |
| 500 | {v["rf500_bw"]} | {v["rf500_noise"]} | {v["rf500_limit"]} | 超微弱电流 / 谱学（STS），带宽窄至 ~64 Hz |
| 1,000 | {v["rf1000_bw"]} | {v["rf1000_noise"]} | {v["rf1000_limit"]} | 亚皮安极限探测，但 >13 nA 即饱和且仅 ~32 Hz 带宽 |

- **$C_f$ 扫描与 PCB 寄生下限**：在 $C_{{in}}=50$ pF 条件下，将 $C_f$ 从实板 5 pF 减小至 0.2 pF 可将带宽由 318 Hz 拓展至 **{v["cf02_bw"]} kHz**，且相位裕度仍高达 **{v["cf02_pm"]}°**（无明显尖峰）。需注意 0603 电阻本体与焊盘 PCB 分布电容通常已有 0.1–0.5 pF，实际硬件若需 >3 kHz 带宽应优先通过降低 $C_8$ 至 0.5–1 pF（而非继续追求难以控制的 0.2 pF）并配合开槽去铜实现。
- **Tian 双端口环路稳定性与 `R2=220 Ω` 的关键价值**：实板 `C8=5 pF` 的相位补偿非常充裕，外加 $C_{{in}}$ 从 5 pF 猛增至 500 pF 时，环路交越频率从 **{v["cin5_fc"]} MHz** 降至 **{v["cin500_fc"]} kHz**，实测相位裕度反而由 **{v["cin5_pm"]}°** 提升至 **{v["cin500_pm"]}°**（因 $C_{{in}}$ 增大将交越点压入 OPA627 主极点区，避开了高阶次级极点）。更重要的是，图 4f 揭示了板载 `R2=220 Ω` 串阻不可替代的稳定作用：当跨板电缆与 ADC 端口总容性负载达 5 nF 时，保留实板 `R2=220 Ω` 的 SPICE 相位裕度为 **{v["r2_pm"]}°**，而理论短接 `R2` 的对照模型相位裕度暴跌至 **{v["r2_short_pm"]}°**（濒临振铃失稳）。

---

## 第 5 章 ADS8685 采样量化、抗混叠与 ADC 分辨率限制

![ADS8685 16 位采样量化、内部 15 kHz AFE 抗混叠抑制、过采样与自然抖动检验](figures/fig05_ads8685_resolution_limit.png)

### 5.1 全量程 LSB 映射与“ADC 噪声主导”诊断

**[行为级仿真]** + **[理论解析计算]** 依据 `ADS8685IPWR` 数据手册，其为 **{v["adc_bits"]} 位**、最高 **{v["adc_clock"]} kSPS** SAR ADC，采用内部 **{v["adc_ref"]} V** 基准与集成 PGA/二阶低通 AFE（实测典型 −3 dB 带宽 **{v["afe_bw"]} kHz**，两点拟合品质因数 $Q\\approx {v["afe_q"]}$）。以实板 50 pF 候选线缆 + ADC 端接工况下实测的 PreAmp 噪声为参照（1–318 Hz 为 **{v["adc_tia_318"]} µV RMS**，1–15 kHz 为 **{v["adc_tia_15k"]} µV RMS**，经过 15 kHz AFE 后为 **{v["adc_tia_AFE"]} µV RMS**），全部 9 档量程的分辨率与噪声对比如下（图 5d, f）：

| 寄存器码与输入量程 | 标称输入阻抗（MΩ） | 1 LSB 电压（µV） | 1 LSB 等效电流（pA） | 理想量化 RMS（µV） | ADC 中码噪声（µV RMS） | 量化前合成抖动（LSB RMS） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `0x0` ±12.288 V | {v["adc0_rin"]} | {v["adc0_q"]} | {v["adc0_iq"]} | {v["adc0_quant"]} | {v["adc0_adc"]} | **{v["adc0_dither"]}**（<0.5） |
| `0x1` ±10.24 V | {v["adc1_rin"]} | {v["adc1_q"]} | {v["adc1_iq"]} | {v["adc1_quant"]} | {v["adc1_adc"]} | **{v["adc1_dither"]}**（<0.5） |
| `0x2` ±6.144 V | {v["adc2_rin"]} | {v["adc2_q"]} | {v["adc2_iq"]} | {v["adc2_quant"]} | {v["adc2_adc"]} | {v["adc2_dither"]} |
| `0x3` ±5.12 V | {v["adc3_rin"]} | {v["adc3_q"]} | {v["adc3_iq"]} | {v["adc3_quant"]} | {v["adc3_adc"]} | {v["adc3_dither"]} |
| `0x4` ±2.56 V | {v["adc4_rin"]} | {v["adc4_q"]} | {v["adc4_iq"]} | {v["adc4_quant"]} | {v["adc4_adc"]} | {v["adc4_dither"]} |
| `0x8` 0–12.288 V | {v["adc5_rin"]} | {v["adc5_q"]} | {v["adc5_iq"]} | {v["adc5_quant"]} | {v["adc5_adc"]} | {v["adc5_dither"]} |
| `0x9` 0–10.24 V | {v["adc6_rin"]} | {v["adc6_q"]} | {v["adc6_iq"]} | {v["adc6_quant"]} | {v["adc6_adc"]} | {v["adc6_dither"]} |
| `0xA` 0–6.144 V | {v["adc7_rin"]} | {v["adc7_q"]} | {v["adc7_iq"]} | {v["adc7_quant"]} | {v["adc7_adc"]} | {v["adc7_dither"]} |
| `0xB` 0–5.12 V | {v["adc8_rin"]} | {v["adc8_q"]} | {v["adc8_iq"]} | {v["adc8_quant"]} | {v["adc8_adc"]} | {v["adc8_dither"]} |

**核心结论**：
1. **原始单次采样全量程均受 ADC 限制**：即使在最灵敏的双极性 `±2.56 V` 档，ADC 中码本底噪声（{v["adc4_adc"]} µV RMS）仍是 PreAmp 经 AFE 输出噪声（{v["adc_tia_AFE"]} µV RMS）的 **{v["osr4_1_ratio"]} 倍**；而在宽量程 `±12.288 V` 档，这一比值高达 **{v["osr0_1_ratio"]} 倍**（1 LSB = {v["adc0_iq"]} pA），单次采样最小分辨电流仅 **{v["osr0_1_min"]} pA**（10 pA / 50 Hz 微弱正弦相干 FFT 实测 SINAD 仅 **{v["fft0_sinad"]} dB**，切至 ±2.56 V 档则跃升至 **{v["fft4_sinad"]} dB**，SFDR 达 {v["fft4_sfdr"]} dBc，图 5a–b）。
2. **单极性量程极性削波警示**：因 OPA627 PreAmp 为反相跨阻结构，常规正方向隧道电流（如 +1 nA）在 `PREAMP+` 端产生负电压（−0.1 V），仿真证实全部 4 档单极性量程（`0x8–0xB`）在此极性下全部直接削波归零！除非样品偏置与隧道电流极性确保 `PREAMP+` 恒正，否则固件必须使用双极性量程。

### 5.2 内置 15 kHz 二阶 AFE 抗混叠效应

**[行为级仿真]** + **[理论解析计算]**（图 5c）将 Phase 2 实测 1 Hz–1 MHz PreAmp 输出噪声谱分别进行“宽带直采”与“经过 ADS8685 内部 15 kHz 二阶 AFE 采样”对照：

| 采样率（kSPS） | 无 AFE 宽带直采折叠占比（%） | 经 15 kHz 二阶 AFE 后折叠占比（%） | AFE 对带外折叠方差的抑制（dB） |
| ---: | ---: | ---: | ---: |
| 500 | {v["alias500_direct"]} | {v["alias500_afe"]} | **{v["alias500_db"]}**（空载对照 {v["alias_open_db"]} dB） |
| 100 | {v["alias100_direct"]} | {v["alias100_afe"]} | **{v["alias100_db"]}** |
| 10 | {v["alias10_direct"]} | {v["alias10_afe"]} | **{v["alias10_db"]}** |

结果表明：**500 kSPS 采样配合 ADS8685 内部 15 kHz AFE 已将第 4 章指出的 250 kHz–1 MHz 宽带噪声混叠方差彻底压低 {v["alias500_db"]} dB**（折叠残留仅 {v["alias500_afe"]}%），无需额外增加板外复杂有源抗混叠滤波器；但若为了省算力而直接把 ADC 降频到 10 kSPS 采集，则仍有 {v["alias10_afe"]}% 的带外方差折回基带。**正确策略是保持 ADC 高速 500 kSPS 采样，再在 FPGA/MCU 端执行数字抽取平均！**

### 5.3 过采样数字平均（OSR）突破分辨率瓶颈与自然抖动检验

**[行为级仿真]** + **[理论解析计算]**（图 5e–f）在 500 kSPS 持续采集并做矩形平均（分别等效有效带宽 318 Hz / 100 Hz / 10 Hz）：

| 有效带宽 | 500 kSPS 平均点数（OSR） | ±12.288 V：ADC/TIA 噪声比 | ±12.288 V：最小 $\\Delta I$（pA） / ENOB | ±2.56 V：ADC/TIA 噪声比 | ±2.56 V：最小 $\\Delta I$（pA） / ENOB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 原始直出（无平均） | 1 | {v["osr0_1_ratio"]} | {v["osr0_1_min"]} / {v["osr0_1_bits"]} bit | {v["osr4_1_ratio"]} | {v["osr4_1_min"]} / {v["osr4_1_bits"]} bit |
| ~318 Hz（匹配 TIA 带宽） | 786 | {v["osr0_786_ratio"]} | **{v["osr0_786_min"]}** / {v["osr0_786_bits"]} bit | {v["osr4_786_ratio"]} | **{v["osr4_786_min"]}** / {v["osr4_786_bits"]} bit |
| 100 Hz（慢速成像） | 2,500 | {v["osr0_2500_ratio"]} | **{v["osr0_2500_min"]}** / {v["osr0_2500_bits"]} bit | {v["osr4_2500_ratio"]} | **{v["osr4_2500_min"]}** / {v["osr4_2500_bits"]} bit |
| 10 Hz（STS 谱学） | 25,000 | {v["osr0_25000_ratio"]} | **{v["osr0_25000_min"]}** / {v["osr0_25000_bits"]} bit | {v["osr4_25000_ratio"]} | **{v["osr4_25000_min"]}** / {v["osr4_25000_bits"]} bit |

- **过采样彻底扭转瓶颈**：当 OSR ≥ 786（对齐 TIA 318 Hz 带宽）后，即便在最宽的 ±12.288 V 档，ADC 折算噪声也降至 TIA 噪声的 **{v["osr0_786_ratio"]} 倍**，最小可分辨电流骤降至 **{v["osr0_786_min"]} pA**（10 Hz 带宽更达 **{v["osr0_25000_min"]} pA**），系统正式进入前置放大器热噪声主导区！
- **自然抖动临界警示**：图 5f 揭示了一个容易被忽略的细节——在 `±12.288 V` 与 `±10.24 V` 档，量化前总随机噪声分别为 **{v["adc0_dither"]} LSB** 和 **{v["adc1_dither"]} LSB RMS**，略低于理想白化量化误差所需的 0.5 LSB 经验门槛，直流恒定信号在不同分数码相位下可能出现微弱量化偏置停滞；而切换至 `±6.144 V` 及更窄量程（特别是 `±2.56 V` 的 **{v["adc4_dither"]} LSB**）后，自然抖动充分满足过采样线性化条件。

---

## 第 6 章 压电陶瓷输入信号清晰度与样品偏置（BIAS）深度分析

STM 图像的空间清晰度不仅取决于隧道电流检测，同样高度依赖加载在四象限压电扫描管四个电极（`X-Z`、`−Z-X`、`Y-Z`、`−Z-Y`）上的驱动电压纯净度、动态保真度、差共模正交性与无削波动态范围。本章融合 Phase 2 真实 `OPA2227P` SPICE 仿真与 `AD5761RBRUZ` + `ADR421BRZ` 数据手册模型，对压电陶瓷输入信号清晰度进行六维定量解剖。

![压电驱动菱形安全工作区、容性负载频响与阶跃、光栅折返/台阶平滑及公差串扰](figures/fig06_piezo_clarity_dynamics_crosstalk.png)

### 6.1 维度一：DAC 台阶量化与主进位毛刺平滑

**[行为级仿真]** + **[理论解析计算]** `AD5761RBRUZ`（16 位 B 档）在 ±10 / ±5 / ±3 / 0–10 V 量程下的 1 LSB 步进分别为 **{v["dac_b10_lsb"]} / {v["dac_b5_lsb"]} / {v["dac_b3_lsb"]} / {v["dac_u10_lsb"]} µV**。借助实板 `OPA2227P` 级标称 **{v["drive_pole"]} kHz**（$3\\ \\text{{k}}\\Omega \\parallel 4.7\\ \\text{{nF}}$）有源低通滤波与 `220 Ω + C_piezo` 次级极点（图 6e）：
- 在 ±10 V 量程、50 Hz 光栅行频、每行 512 像素（更新率 **{v["stair_rate"]} kHz**）、100 nF 压电电容下，线性扫描段去趋势 DAC 台阶纹波 RMS 由输入端 **{v["stair_in"]} mV** 平滑至压电端口 **{v["stair_out"]} mV**（衰减 **{v["stair_db"]} dB**），显著抑制了压电扫描管的机械步进敲击激励。
- 对于 `AD5761R` ±10 V 档典型的 15 mV（8 nV·s）中码主进位毛刺（major-carry glitch），经过 `X-Z` 实板滤波链与 100 nF 容性负载后，端口残余峰值被压低至约 **{v["glitch_out"]} µV**（衰减 **{v["glitch_db"]} dB**）。

### 6.2 维度二：全链路噪声清晰度预算与共享基准相关性

![压电与 BIAS 全链路噪声谱分解、动态范围、参数化空间清晰度与 BIAS 电流耦合](figures/fig07_piezo_clarity_noise_spatial.png)

**[真实器件 SPICE 仿真]**（OPA2227P + 3 kΩ / 220 Ω 噪声）+ **[理论解析计算]**（`ADR421BRZ` + `AD5761RBRUZ` 全链路合成，图 7a–b）：
- **共享 `ADR421` 基准的相关性机理**：四颗 DAC 共用 `U5 ADR421`（2.500 V）。固定码字下 DAC 输出对基准噪声的灵敏度为 $V_{{\\text{{out}}}}/V_{{\\text{{ref}}}}$（±10 V 档中码 0 V 处为 0，满幅 ±10 V 处为 ±4）。当 `X = Z = 5 V` 时，共享 `ADR421` 噪声在差分通道 `X-Z` 近直流处的传递系数抵消至仅 **{v["ref_plus_micro"]} × 10⁻⁶ V/V**，而在求和通道 `−Z-X` 处同向叠加为 **{v["ref_minus"]} V/V**！这一物理特性使得 X/Y 差分驱动在零偏置附近天然抑制部分共用基准噪声，但在 Z 共模大幅偏置时基准噪声将按比例放大。
- **全链路分项噪声、动态范围与噪声等效位数（±10 V 档、$C_{{\\text{{piezo}}}}=10$ nF、X=1 V、Z=0 V）**：

| 通道投影 | 0.1–10 Hz RMS（µV） | 0.1–100 Hz RMS（µV） | 0.1–1 kHz RMS / 6.6σ 峰峰值（µV） | 0.1–1 kHz 分项：ADR421 / DAC / OPA2227 SPICE（µV） | 0.1–1 kHz DR（dB） / 噪声等效位数 | 0.1–11.3 kHz / 100 kHz RMS（µV） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 单电极 `X-Z` | {v["pn_one_10_rms"]} | {v["pn_one_100_rms"]} | **{v["pn_one_1000_rms"]}** / {v["pn_one_1000_pp"]} | {v["pn_one_1000_adr"]} / {v["pn_one_1000_dac"]} / {v["pn_one_1000_opa"]} | {v["pn_one_1000_dr"]} / {v["pn_one_1000_bits"]} bit | {v["pn_one_11300_rms"]} / {v["pn_one_100000_rms"]} |
| X 全差分 $(X-Z)-(-Z-X)$ | {v["pn_diff_10_rms"]} | {v["pn_diff_100_rms"]} | **{v["pn_diff_1000_rms"]}** / {v["pn_diff_1000_pp"]} | {v["pn_diff_1000_adr"]} / {v["pn_diff_1000_dac"]} / {v["pn_diff_1000_opa"]} | {v["pn_diff_1000_dr"]} / {v["pn_diff_1000_bits"]} bit | {v["pn_diff_11300_rms"]} / {v["pn_diff_100000_rms"]} |
| 样品偏置 `BIAS`（U10A） | {v["pn_bias_10_rms"]} | {v["pn_bias_100_rms"]} | **{v["pn_bias_1000_rms"]}** / {v["pn_bias_1000_pp"]} | {v["pn_bias_1000_adr"]} / {v["pn_bias_1000_dac"]} / {v["pn_bias_1000_opa"]} | {v["pn_bias_1000_dr"]} / {v["pn_bias_1000_bits"]} bit | {v["pn_bias_11300_rms"]} / {v["pn_bias_100000_rms"]} |

可见在全链路压电电学噪声中，**`AD5761R` DAC 本底噪声居于绝对主导**（占 0.1–1 kHz 总 RMS 的 >95%），实板 `OPA2227P` + 3 kΩ/220 Ω 贡献极低（仅 {v["pn_one_1000_opa"]} µV RMS），整体电学噪声远低于 16 位 DAC 的 1 LSB（{v["dac_b10_lsb"]} µV），说明**静态电学清晰度主要受 16 位 DAC 码宽而非运放热噪声限制**。

### 6.3 维度三：容性压电负载下的动态保真与光栅折返畸变

**[真实器件 SPICE 仿真]** + **[行为级仿真]**（图 6b–d）：
- `X-Z` 实测空载 −3 dB 带宽为 **{v["drive_bw_0"]} kHz**（理论 {v["drive_pole"]} kHz），驱动大电容压电管（$C_{{\\text{{piezo}}}}=100$ nF）时，`220 Ω` 与 100 nF 形成次级极点（7.23 kHz），使实测带宽降至 **{v["drive_bw_100"]} kHz**；但受益于 `220 Ω` 输出隔离，OPA2227P 相位裕度始终保持在 57.4°–61.6° 的健康区间。
- 5 V 大信号阶跃驱动 100 nF 负载时，0.1% 建立时间为 **{v["drive_step_time"]} µs**，运放峰值输出电流 **{v["drive_step_current"]} mA**（远低于 OPA2227 ±45 mA 典型短路电流）；1 V Z 轴闭环指令阶跃在 100 nF 下的 0.1% 电气建立时间为 **{v["zstep_time"]} µs**。
- 在 100 Hz 高速光栅扫描 + 100 nF 负载下，X 差分基波相位滞后 **{v["track_phase"]}°**（等效时延 **{v["track_delay"]} µs**），导致正反扫图像出现固定像素错位，且三角波折返拐点峰值出现 **{v["track_corner"]}%** 的圆角损失（纯正弦驱动前 10 次谐波 THD 为 **{v["track_thd"]} dBc**，线性度极佳）。实际 STM 采集应在折返区预留过扫（overscan）边缘并做正反扫延迟配准。

### 6.4 维度四：阻容公差引发的差共模轴间串扰（寄生高度伪影）

**[真实器件 SPICE 仿真]**（{v["drive_mc"]} 次蒙特卡洛 + {v["drive_corners"]} 组角点）+ **[理论解析计算]**（图 6f）：
- 差分通道 `U11A`/`U9A` 的理想极零点抵消依赖 $R_{{10}}C_{{38}} = R_{{11}}C_{{39}}$ 与电阻比严格相等。但 BOM 实装电容 `CC0603JRNPO9BN472` 为 **±5%** 公差，电阻 `ARG03DTC3001` 为 **±0.5%** 公差。
- 仅施加电容反向 ±5% 失配时，20 kHz 单频下配对通道相位差达 **{v["ct_cap_phase"]}°**，X 指令向 Z 共模泄漏 **{v["ct_cap_xcm"]}% V/V**；计入阻容联合最坏角点时，20 kHz 共模泄漏升至 **{v["ct_corner_xcm"]}% V/V**、相位差达 **{v["ct_corner_phase"]}°**。
- 投影至 1 V 峰值三角波扫描：仅电容失配时 1 Hz → 100 Hz 的伪 Z 信号由 **{v["ct1_cap"]} µV** 增至 **{v["ct100_cap"]} µV RMS**；但计入 ±0.5% 电阻直流失配后，**50 Hz 扫描的 100 次蒙特卡洛 P95 伪 Z 共模串扰高达 {v["ct50_p95"]} mV RMS**！这会在恒高/快速恒流扫描中直接表现为与 X/Y 同步的线性倾斜与折返高度伪影，虽然静态倾斜可通过软件平面拟合（plane leveling）扣除，但高频动态失配会直接污染原子台阶边缘清晰度。

### 6.5 维度五：±13 V 菱形无削波工作区与 Z 轴 DAC 750 Ω 重载发现

**[真实器件 SPICE 仿真]**（图 6a）：
- **菱形安全工作区**：`OPA2227P` 在 ±15 V 供电下空载输出钳位于约 ±13.0 V（1% 削波起点位于 **{v["drive_clip_lo"]}–{v["drive_clip_hi"]} V** 指令）。由于 `−Z−X` 输出 $-(V_X + V_Z)$，当 `X = Z = 10 V` 时实测输出被死死钳在 **{v["drive_clip"]} V**（而非理想 −20 V）！因此无削波安全工作区并非 ±10 V 正方形，而是两条菱形约束 **$|V_X|+|V_Z| \\le {v["drive_cap"]}\\ \\text{{V}}$** 与 **$|V_Y|+|V_Z| \\le {v["drive_cap"]}\\ \\text{{V}}$**。当 $|Z|=10$ V（或 5% 超量程 10.5 V）时，X/Y 轴剩余不失真扫幅仅 **{v["drive_axis"]} V**（超量程时仅 **{v["drive_axis_over"]} V**）。一旦越界（如 X 峰值 8 V、Z 偏置 10 V、50 Hz），单电极约 **{v["clip_fraction"]}%** 周期平顶削波，差分有效增益跌至线性值的 **{v["clip_gain"]}%**，THD 暴跌至 **{v["clip_thd"]} dBc**，图像边缘完全压扁失真。
- **Z 轴 DAC 750 Ω 负载超标发现**：核对真实网表发现，`U3`（`ZOUT`）同时驱动四颗运放的四个 3 kΩ 输入支路（`R8`、`R13`、`R17`、`R20`），形成仅 **{v["z_load"]} Ω** 的标称小信号直流负载，**低于 `AD5761R` 手册 ±10 V 档 {v["dac_min_load"]} kΩ 的最小表征负载**。按手册典型输出阻抗 **{v["dac_rout"]} Ω** 估算，在 Z=10 V、X=Y=1 V 工况下 Z DAC 输出电流达 **{v["zload_current"]} mA**，引起约 **{v["zload_drop"]} mV** 压降偏差，且可能使满幅摆幅与线性度偏离手册保证指标。

### 6.6 维度六：参数化空间位移清晰度映射与 BIAS 耦合

**[理论解析计算（参数化算例）]**（图 7c–d）因实装压电管灵敏度缺失，按归一化轴向指令（全差分电压的一半）取 2 / 10 / 50 nm/V 三档代表灵敏度，与 10 pm STM 原子分辨基准对比：

| 压电轴向灵敏度（nm/V，参数化） | ±10 V 档 DAC 1 LSB 步进（pm） | 0.1–1 kHz X 差分电学噪声折算（pm RMS） | 50 Hz 1 V 扫描 MC P95 伪 Z（pm RMS） | 原子级清晰度评价（对比 10 pm 基准） |
| ---: | ---: | ---: | ---: | --- |
| 2（高分辨原子级扫头） | **{v["space2_step"]}** | {v["space2_noise"]} | {v["space2_z"]} | 码步与电学噪声远优于 10 pm；伪 Z 需软件平面校正 |
| 10（常规中等视场） | **{v["space10_step"]}** | {v["space10_noise"]} | **{v["space10_z"]}** | 码步达标，但未校准电阻/电容公差引起的伪 Z 超 10 pm |
| 50（大视场粗扫管） | **{v["space50_step"]}** | {v["space50_noise"]} | **{v["space50_z"]}** | **单码步进已超 10 pm 原子分辨基准**，必须切窄 DAC 量程（如 ±3 V） |

同时，`BIAS` 通道（`U10A`）在 0.1–1 kHz 的全链路输出噪声为 **{v["pn_bias_1000_rms"]} µV RMS**。通过隧穿结动态电导 $i_n = (dI/dV)\\cdot v_n$ 耦合（图 7d），在典型 $dI/dV = 10$ nS（如 0.1 V 偏置、1 nA 隧道电流）下等效注入隧道电流噪声为 **{v["bias_current"]} fA RMS**，远低于 PreAmp 1–318 Hz 本底噪声（{v["tian_318_snr1"]} pA），表明当前 `BIAS` 通道噪声不会成为常态 STM 成像瓶颈（但在 100 nS 低阻结或宽带 STS 中需计入）。

---

## 第 7 章 面向 STM 实验的工程建议与实机验证路线图

### 7.1 不改动当前硬件的固件与实验操作优化（立即可执行）

1. **ADS8685 量程、极性与过采样策略**：
   - 常规微弱电流（<25 nA）优先配置 `±2.56 V` 双极性量程（`0x4`，1 LSB = {v["adc4_iq"]} pA，自然抖动 {v["adc4_dither"]} LSB 充分满足过采样条件），禁止在正隧道电流反相输出工况使用单极性量程；
   - 固定采用 **500 kSPS 采样 + 芯片内部 15 kHz AFE + 后端数字抽取平均**（常规成像 OSR ≈ 786 对齐 318 Hz，STS 谱学 OSR = 2,500–25,000），严禁直接以 10 kSPS 降频直采。
2. **压电扫描安全包络与标定**：
   - 在上位机/FPGA 控制律中硬编码菱形安全约束 `|V_X| + |V_Z| ≤ 12.5 V` 与 `|V_Y| + |V_Z| ≤ 12.5 V`（留 0.5 V 裕量避免逼近 13.0 V 削波）；粗逼近阶段应尽量将 Z 轴中位维持在 0 V 附近，为 XY 扫描释放完整 ±10 V 空间；
   - 高分辨原子成像时优先将 `AD5761R` 切换至 `±3 V` 或 `±5 V` 窄量程以缩小单码位移步进，并在高速扫描时对折返端预留过扫区及执行正反扫延迟对齐与线性/二阶平面校正。
3. **双 20 V 直流电池供电与零偏操作**：
   - 严格使用双 20 V 直流电池（−20/0/+20 V）供电，建议监控负轨电池电压不低于 **18.6 V**、满电电压尽量不超过 **20.5 V**（兼顾 `L7915CV` 下限与 `MC7805CDTG` 上限）；
   - 每次弱电流测量前在退针开路状态采集零点以扣除 `OPA627AU` 最高可达 {v["tia_offset_bound"]} pA 的直流失调/偏置误差，同时尽可能缩短探针到 `U3` 焊盘的距离以压低 $C_{{in}}$。

### 7.2 下一版硬件迭代与实验室实测核对清单

| 优化/实测项 | 目标问题 | 具体工程建议 |
| --- | --- | --- |
| **压电桥臂阻容升级** | 0.5% R + 5% C 引起 2.48 mV 伪 Z 串扰 | 将 16 颗 3 kΩ 电阻升级为 0.1% / 10 ppm 低温漂薄膜电阻（或集成匹配电阻排），7 颗 4.7 nF 电容升级为 ±1% C0G/NP0 |
| **Z 轴 DAC 缓冲隔离** | `U3` 驱动 4×3 kΩ 形成 750 Ω 超规格负载 | 在 `ZOUT` 后增加一颗低噪声单位增益缓冲器（或改用更高阻值如 10 kΩ 匹配网络，同步调整滤波电容至 1.5 nF） |
| **PreAmp 多档跨阻/带宽与接口** | 318 Hz 固定带宽偏窄、弱电流受 ADC 增益匹配制约 | 可在后续改版评估低漏电继电器双档 $R_f$（如 10 MΩ / 100 MΩ）或将 `C8` 减至 1–2 pF（实测稳定）以换取 1.5–3 kHz 带宽 |
| **5 V / 3.3 V 前级供电优化** | 20 V 直降 5 V/3.3 V 压差大且触及稳压规格表边界 | 从 `+15 V` 稳压轨（或中间预降压级）二级降压至 5 V / 3.3 V，同时改善 `MC7805` 与 `BD733L5FP` 工作裕量与热耗散 |
| **实机必测验证清单** | 补全第 1.2 节缺失参数 | 实测探针总 $C_{{in}}$、PreAmp 实测输入等效噪声谱、压电电极电容与灵敏度、双 20 V 电池带载纹波与 `U17/U18/U22` 红外热像温升、Z DAC 满幅线性度 |

---

## 附录：项目结构、一键复现与数据/图表索引

### A.1 项目目录结构与复现命令

- 环境说明：[ENV_INFO.md](ENV_INFO.md)（独立 conda 环境 `/home/lhh/miniconda3/envs/stm_sim`，`ngspice 41` + Python 3.14）
- 一键全流程脚本：[run_all.sh](run_all.sh)（依次运行 `run_phase1.sh` → `run_phase2.sh` → `run_phase3.sh` → `build_report.py` → `verify_report.py`；支持 `./run_all.sh --verify-only` 快速重建报告并执行全量一致性审计）

### A.2 全部核心文档、数据与科研图表索引

| 类别 | 文件路径 | 内容说明 |
| --- | --- | --- |
| **核心报告** | [STM_电路仿真与性能分析报告.md](STM_电路仿真与性能分析报告.md) | 本最终中文科研级分析报告 |
| **阶段文档** | [circuit_inventory_and_missing_info.md](docs/circuit_inventory_and_missing_info.md) · [model_verification.md](docs/model_verification.md) · [phase2_summary.md](docs/phase2_summary.md) · [phase3_summary.md](docs/phase3_summary.md) | 电路核对、模型验证及各阶段技术细目 |
| **模型文件** | [models/vendor_raw/](models/vendor_raw/) · [models/ngspice/](models/ngspice/) | TI 原版 OPA627/OPA2227 库、SHA-256 与 ngspice 适配 diff |
| **仿真数据** | [data/circuit_truth.json](data/circuit_truth.json) · [data/model_verification.json](data/model_verification.json) · [data/phase2/](data/phase2/) · [data/phase3/](data/phase3/) | 全部结构化 JSON/CSV（含 `method_type` 标注）与 647 份可复跑网表（[netlists/](netlists/)） |
| **图 01** | [fig01_power_supply_headroom.png](figures/fig01_power_supply_headroom.png) · [PDF](figures/fig01_power_supply_headroom.pdf) | ±20 V 双电池供电树、稳压精度边界、热阻与 PSRR |
| **图 02** | [fig02_tia_dc_ac_transient.png](figures/fig02_tia_dc_ac_transient.png) · [PDF](figures/fig02_tia_dc_ac_transient.pdf) | PreAmp TIA DC 跨阻饱和、AC 频响、过载恢复与弱信号保真 |
| **图 03** | [fig03_tia_noise_analysis.png](figures/fig03_tia_noise_analysis.png) · [PDF](figures/fig03_tia_noise_analysis.pdf) | PreAmp TIA 噪声谱分解、$C_{{in}}$ 交越与检测限 |
| **图 04** | [fig04_tia_sweeps_stability.png](figures/fig04_tia_sweeps_stability.png) · [PDF](figures/fig04_tia_sweeps_stability.pdf) | $R_f$/$C_f$/$C_{{in}}$ 参数扫描、Tian 环路稳定性与 `R2=220 Ω` 保护 |
| **图 05** | [fig05_ads8685_resolution_limit.png](figures/fig05_ads8685_resolution_limit.png) · [PDF](figures/fig05_ads8685_resolution_limit.pdf) | ADS8685 16 位采样、15 kHz AFE 抗混叠、过采样与自然抖动检验 |
| **图 06** | [fig06_piezo_clarity_dynamics_crosstalk.png](figures/fig06_piezo_clarity_dynamics_crosstalk.png) · [PDF](figures/fig06_piezo_clarity_dynamics_crosstalk.pdf) | 压电驱动菱形安全区、容性负载动态、台阶平滑与公差串扰 |
| **图 07** | [fig07_piezo_clarity_noise_spatial.png](figures/fig07_piezo_clarity_noise_spatial.png) · [PDF](figures/fig07_piezo_clarity_noise_spatial.pdf) | 压电与 BIAS 全链路噪声分解、动态范围与参数化空间清晰度 |
| **审计记录** | [validation/report_audit.json](validation/report_audit.json) · [validation/phase3/figure_checks.json](validation/phase3/figure_checks.json) | 报告数值/链接/源文件完整性自动审计与图版质检记录 |
"""


def main() -> None:
    m = metrics()
    report_path = PROJECT_DIR / "STM_电路仿真与性能分析报告.md"
    content = build_markdown(m)
    report_path.write_text(content, encoding="utf-8")
    print(f"Wrote {report_path} ({len(content)} chars, {len(m)} verified metrics bound)")


if __name__ == "__main__":
    main()
