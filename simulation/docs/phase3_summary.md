# STM Phase 3 仿真与图表汇总

run_phase3.sh 完成 ADC、压电和图表三项工作，输出 70 份 CSV 和 7 对 PNG/PDF。真实器件 SPICE、行为级仿真、理论解析分别以 real_spice、behavioral_sim、analytical 标记。采样、DAC 码、压电等效负载和机械灵敏度均按工况列明。

## TIA 直流数据复核

绘图复核在 Phase 2 密集直流表中检出空载 20 个、ADC 线性负载 12 个偏离物理解的点。对两个原拓扑重新进行 ±125 nA、0.25 nA 步进的 ngspice 实验。每组 1,001 点均通过输入工作点、R3 电流平衡及增益连续性检查，最大 KCL 残差 1.21e-18 A。图 2 采用复核轨迹及独立过载平台。ADC 分析继续使用 Phase 2 小信号复数频响、噪声谱和独立 DC 请求点。[复核记录](../data/phase3/tia_dc_publication_check.json) · [偏差审计表](../data/phase3/tia_dc_phase2_outlier_audit.csv)

## ADS8685 采样、混叠和分辨率

ADS8685IPWR 为 16 位、最大 500 kSPS，PW 封装内部基准为 4.096 V。数据手册给出二阶 AFE 的 15 kHz（−3 dB）与 2.5 kHz（−0.1 dB），通过两点拟合得到 Q≈0.495。有四档量程的标称输入阻抗为 1.2 MΩ，其余为 1.0 MΩ。动态表列 SNR/SINAD 典型为 90–92 dB，ADS8685 的 THD/SFDR 典型分别为 −112/114 dB。INL/DNL 典型 ±0.5/±0.4 LSB，最大 ±1.2/±0.7 LSB。失调典型幅值 0.2 mV，双极性最大 1 mV、单极性最大 2 mV。中码直方图报的是量化后的码方差，行为仿真按码均值和方差反推量化前噪声，独立保留 SNR 换算值，避免重复计入量化噪声。[ADS8685 参数 JSON](../data/phase3/ads8685_datasheet.json) · [TI 手册](https://www.ti.com/lit/ds/symlink/ads8685.pdf)

| 量程（V） | 1 LSB（µV / pA） | 中码噪声（µV RMS） | 量化前合成抖动（LSB RMS） |
| --- | ---: | ---: | ---: |
| ±12.288 | 375.00 / 3.751 | 213.8 | 0.498 |
| ±10.24 | 312.50 / 3.126 | 175.0 | 0.489 |
| ±6.144 | 187.50 / 1.875 | 116.2 | 0.571 |
| ±5.12 | 156.25 / 1.563 | 96.9 | 0.581 |
| ±2.56 | 78.12 / 0.781 | 58.6 | 0.785 |
| 0–12.288 | 187.50 / 1.875 | 112.5 | 0.547 |
| 0–10.24 | 156.25 / 1.563 | 96.9 | 0.576 |
| 0–6.144 | 93.75 / 0.938 | 71.2 | 0.768 |
| 0–5.12 | 78.12 / 0.781 | 60.9 | 0.813 |

50 pF 候选线缆与实板 ADC 端接工况下，TIA 输出积分噪声在 1–318 Hz、1–15 kHz、1–1 MHz 分别为 20.39、28.93、41.19 µV RMS。经过 AFE 的总幅值为 28.89 µV RMS。九档原始码均由 ADC 中码噪声主导。318 Hz 以下的 TIA 分项预算以 100 MΩ 热噪声为主，约 0.514 nA 时散粒噪声达到电阻热噪声量级，偏置大于该值仍需把散粒噪声加回实验预算。
正 1 nA 偏置经反相 TIA 后令四档单极性量程削波。反向偏置工况另行运行，量程寄存器和实际电流极性仍需实机确认。

| 采样率（kSPS） | 直采折叠占比（%） | AFE 后折叠占比（%） | 折叠方差抑制（dB） |
| ---: | ---: | ---: | ---: |
| 500 | 36.945 | 0.00071 | 50.22 |
| 100 | 48.246 | 0.07732 | 31.03 |
| 10 | 52.578 | 3.92987 | 14.35 |

Phase 2 空载 PSD 在 500 kSPS 时的 38.87% 带外方差，用同一 AFE 模型复算后，折叠方差抑制 50.46 dB。以上积分只使用已仿真的 1 Hz–1 MHz PSD。
50 Hz、10 pA 峰值的相干 FFT 中，±12.288 V 和 ±2.56 V 的弱信号 SINAD 为 10.20/20.53 dB，SFDR 为 46.95/47.40 dBc。表列的满幅折算等效位数和弱信号等效位数均单列。合成 INL/DNL 扰动用于敏感度试算。

| 有效带宽 | 500 kSPS 平均样本数 | ±12.288 V ADC/TIA RMS | ±12.288 V 最小 ΔI | ±2.56 V 最小 ΔI |
| ---: | ---: | ---: | ---: | ---: |
| 318 Hz | 786 | 0.397 | 0.2065 pA | 0.1930 pA |
| 100 Hz | 2,500 | 0.351 | 0.1293 pA | 0.1225 pA |
| 10 Hz | 25,000 | 0.350 | 0.0409 pA | 0.0388 pA |

白码噪声与有色 TIA 谱经矩形平均的理论预算显示，三档有效带宽下九档 ADC 随机噪声均低于 TIA。±12.288 V 与 ±10.24 V 在典型直方图拟合下分别为 0.498/0.489 LSB，低于 0.5 LSB 经验判据。其余七档达到该量级。行为仿真记录了三种分数码相位的均值偏差和组间波动。平均收益取决于样本相关性和自然抖动，静态失调、增益漂移和 INL 仍需校准。[行为模型](../data/phase3/ads8685_analysis.json) · [理论预算](../data/phase3/ads8685_analytical.json) · [抽取试算](../data/phase3/adc_OSR_trials.csv)

## 压电四路和 BIAS 的六维清晰度

AD5761RBRUZ 为 16 位 B 档。±10、±5、±3、0–10 V 的 1 LSB 分别为 305.18、152.59、91.55、152.59 µV。INL 最大 ±2 LSB，16/20 V 单极性档为 ±4 LSB，DNL 最大 ±1 LSB。20/10 V 阶跃至 1 LSB 的典型建立分别为 9/7.5 µs，512 LSB 阶跃为 5 µs。±10 V 主进位毛刺为典型 8 nV·s、15 mV；同档 10 kHz 噪声密度为 80 nV/√Hz，100 kHz 积分 35 µV RMS，均为外部基准测试。DAC 典型直流输出阻抗为 0.5 Ω，±10 V 档输出温度系数最大幅值 3 ppm FSR/°C。ADR421BRZ 的 2.500 V 基准初值 ±1 mV，温漂典型/最大 1/3 ppm/°C。0.1–10 Hz 噪声为 1.75 µVpp，1 kHz 为 80 nV/√Hz。最大负载调整率 70 ppm/mA 对应静态输出阻抗等效上界约 0.175 Ω，宽带阻抗随频率变化。[参数与手册溯源](../data/phase3/piezo_datasheet_parameters.json) · [ADI AD5761R](https://www.analog.com/media/en/technical-documentation/data-sheets/AD5761R_5721R.pdf) · [ADI ADR421](https://www.analog.com/en/products/adr421.html)

1. **台阶和毛刺。** ±10 V、50 Hz、512 像素、25.6 kHz 更新、100 nF 场景下，线性段去趋势台阶 RMS 从 2.260 mV 降到 0.206 mV（-20.8 dB）。保留手册面积和峰值的孤立等效毛刺，在 X−Z 只剩 164 µV 峰值（-39.2 dB）。毛刺原形和极性待测。
2. **噪声与共用基准。** 由传递式 Vout=Vref·(mD/65536−c)，固定码时基准灵敏度为 Vout/Vref。±10 V 档全跨度系数为 8，单码输出相对零点的灵敏度为 −4 至 +4，中码为 0。X=Z=5 V 时，X−Z 与 −Z−X 的近 DC 共享基准系数分别约为 3.4e-07 和 -4.00。各路复数系数按同一 ADR421 随机源先相加再平方。±10 V、X=1 V、Z=0 V、10 nF、0.1–1 kHz 下，单电极与 X 差分总噪声为 5.82/8.35 µV RMS，DR 为 121.7/124.6 dB，噪声等效位数 19.92/20.40。DAC 噪声代理来自外部基准的综合规格，实验室基准分量无法拆除，板上共享基准单列叠加属于预算算例。
3. **动态保真。** 100 Hz、100 nF 的归一 X 差分相位滞后为 1.301°，相当于 36.1 µs，三角波拐点峰值损失 0.770%。1 V Z 指令阶跃的 0.1% 电气建立时间为 174.0 µs。三角波跟踪、相位和正弦 THD 扫描覆盖 1/10/50/100 Hz 与 1/10/100 nF。Z 阶跃使用闭环系统的指令边界，未代入未知的 STM 控制器。
4. **差共模串扰。** ±0.5% R、±5% C 的 100 次结果投影到 1 V 峰值三角扫描，50 Hz 时 P95 电气伪 Z 为 2.483 mV RMS。仅电容反向失配时，1→100 Hz 的伪 Z 从 0.141 µV 增至 8.01 µV RMS。在 20 kHz 单频处同一电容工况的泄漏约 0.754% V/V。机械高度须用实装灵敏度换算。
5. **无削波工作区。** 两轴按各自 |轴向指令|+|Z|≤约 13 V 的条件规划。50 Hz、X 峰值 8 V、Z=10 V、10 nF 时，每电极约 37.7% 周期被钳位，完整差分基波降至线性值的 73.3%，THD 为 -20.7 dBc。另以 DAC 标称 0.5 Ω 做 DC 负载敏感度，Z 驱动四个输入支路，名义小信号负载约 750 Ω，低于 DAC 手册 ±10 V 档的 1 kΩ 表征负载；Z=10 V、X=Y=1 V 工况估计下降 6.50 mV。
6. **位移与偏置。** 按归一化轴向指令（全差分的一半）取 2/10/50 nm/V，±10 V 档的 1 LSB 对应 0.610/3.052/15.259 pm，0.1–1 kHz 的归一 X 噪声折算为 0.0084/0.0418/0.2088 pm RMS。50 nm/V 场景的码步超过 10 pm 比较基准。同一 50 Hz 光栅在 10 nm/V 假设下，未校准的示例 P95 伪 Z 对应 24.8 pm RMS。BIAS 同带宽全链路预算 4.06 µV RMS，dI/dV=10 nS 时等效 40.6 fA RMS。

[压电行为仿真](../data/phase3/piezo_clarity.json) · [端到端理论预算](../data/phase3/piezo_analytical.json) · [分项噪声表](../data/phase3/piezo_noise_budget.csv) · [参数化位移表](../data/phase3/piezo_spatial_mapping.csv)

## 科研图版

每张图同时输出 300 DPI PNG 与单页矢量 PDF。PDF 嵌入 Noto Sans CJK SC Regular/Bold TrueType，中文和子图编号可提取，图页面没有嵌入位图。自动通过字体、边界与标题重叠检查，PDF 单页预览保存在 validation/phase3/pdf_previews/。

- 双电池供电余量  [PNG](../figures/fig01_power_supply_headroom.png) · [矢量 PDF](../figures/fig01_power_supply_headroom.pdf)
- TIA 基本性能  [PNG](../figures/fig02_tia_dc_ac_transient.png) · [矢量 PDF](../figures/fig02_tia_dc_ac_transient.pdf)
- TIA 噪声与检测限  [PNG](../figures/fig03_tia_noise_analysis.png) · [矢量 PDF](../figures/fig03_tia_noise_analysis.pdf)
- TIA 扫参与环路稳定性  [PNG](../figures/fig04_tia_sweeps_stability.png) · [矢量 PDF](../figures/fig04_tia_sweeps_stability.pdf)
- ADC 混叠与分辨率  [PNG](../figures/fig05_ads8685_resolution_limit.png) · [矢量 PDF](../figures/fig05_ads8685_resolution_limit.pdf)
- 压电动态、削波与串扰  [PNG](../figures/fig06_piezo_clarity_dynamics_crosstalk.png) · [矢量 PDF](../figures/fig06_piezo_clarity_dynamics_crosstalk.pdf)
- 压电、BIAS 与位移清晰度  [PNG](../figures/fig07_piezo_clarity_noise_spatial.png) · [矢量 PDF](../figures/fig07_piezo_clarity_noise_spatial.pdf)
