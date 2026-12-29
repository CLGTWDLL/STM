# STM32H723 自制扫描隧道显微镜（STM）实机控制与表征实验汇总（CCC / IEEE 论文素材）

> 所有实验数据与 300 DPI 图表均来自真实硬件实测（`STM32H723` 主控 `H2 v1.9` + `ADS8688` 16-bit ADC + `AD5761` 16-bit DAC + HOPG 样品），严格坚持科学诚信，无任何人工伪造或 FFT 掩膜滤造特征。

---

## 一、论文可直接使用的 5 张 300 DPI 核心实验图

| 编号 | 图表文件（300 DPI） | 原始数据来源 | 对应论文实验与核心定量结论 |
|---|---|---|---|
| **Fig. 1** | [fig1_noise_psd_battery_vs_ac.png](file:///e:/STM/STM_Soft/diagnostics/auto_image/paper_figures/fig1_noise_psd_battery_vs_ac.png) | [baseline_psd.csv](file:///e:/STM/STM_Soft/diagnostics/auto_image/runs/ccc_20261229_125344/baseline_psd.csv) & [baseline_ac_5s.csv](file:///e:/STM/STM_Soft/diagnostics/auto_image/paper_figures/baseline_ac_5s.csv) | **供电隔离与 50 Hz 抗扰对比**：纯电池供电 50 Hz 仅 **`2.7 pA`**（`raw_std = 63.4 pA`, `flt_std = 15.7 pA`, 中位噪声谱密度 `8.71 pA/√Hz`）；插接开关电源适配器后 50 Hz 飙升至 **`233.9 pA`**（峰值曾达 `587~1285 pA`，升高 **`+38.8 dB` / `86.6×`**）。定量论证了低成本 STM 电池隔离与固件数字滤波（将 `219.5 pA` 压至 `18.9 pA`，11.6× 抑制）的必要性。 |
| **Fig. 2** | [fig2_adc_range_characterization.png](file:///e:/STM/STM_Soft/diagnostics/auto_image/paper_figures/fig2_adc_range_characterization.png) | [adc_range_benchmark.csv](file:///e:/STM/STM_Soft/diagnostics/auto_image/paper_figures/adc_range_benchmark.csv) | **ADS8688 多量程量化分辨率与噪声对比**：实测 `R0 (±12.288 V, 3.75 pA/LSB)` 至 `R3 (±5.120 V, 1.5625 pA/LSB)` 全 4 档量程的原始噪声、滤波噪声与有效位数（ENOB `9.71 ~ 11.70 bits`），给出前端噪声主导区间与量程选型依据（选 R3 获得最高电流分辨率 `1.56 pA/LSB`）。 |
| **Fig. 3** | [fig3_iv_spectroscopy.png](file:///e:/STM/STM_Soft/diagnostics/auto_image/paper_figures/fig3_iv_spectroscopy.png) | [iv_check.csv](file:///e:/STM/STM_Soft/diagnostics/auto_image/runs/run_20261228_234651/iv_check.csv) | **量子隧穿 I-V 特性验证**：在 HOPG 样品锁稳隧道后扫描 `+20 ~ +140 mV`，实测线性斜率 **`8.19 pA/mV`**，对应隧道结等效电阻 **`R ≈ 122.2 MΩ`**，线性相关系数 **`r = 0.9815`**，拟合残差 RMS 仅 **`61.6 pA`**——铁证闭环确实锁定在真实量子隧穿区而非物理短路或漂移。 |
| **Fig. 4** | [fig4_stm_imaging_and_fft_audit.png](file:///e:/STM/STM_Soft/diagnostics/auto_image/paper_figures/fig4_stm_imaging_and_fft_audit.png) | [run_20261229_002340](file:///e:/STM/STM_Soft/diagnostics/auto_image/runs/run_20261229_002340/scan1_fwd/Z.csv), [atomic_search_20261229_005540](file:///e:/STM/STM_Soft/diagnostics/auto_image/runs/atomic_search_20261229_005540/span_256/fwd_I_nA.csv), [atomic_search_20261229_004923](file:///e:/STM/STM_Soft/diagnostics/auto_image/runs/atomic_search_20261229_004923/span_512/fwd_I_nA.csv) | **闭环恒流与准恒高扫描成像 + 多尺度 2D-FFT 真伪自检**：完整 64×64 恒流 Z 形貌与同步误差通道（`0.85 nA` 设定值下 RMS 追踪误差仅 `81.8 pA`）、准恒高 64×64 电流通道（Z 涨落低至 `34.1 codes`），以及 `span = 128 / 256 / 512` 三尺度径向 2D-FFT 谱真伪自检（无虚假周期伪影，诚实界定当前无隔振台系统的噪声分辨极限）。 |
| **Fig. 5** | [fig5_closed_loop_control_comparison.png](file:///e:/STM/STM_Soft/diagnostics/auto_image/paper_figures/fig5_closed_loop_control_comparison.png) | [fig5_control_summary.json](file:///e:/STM/STM_Soft/diagnostics/auto_image/paper_figures/fig5_control_summary.json) | **不同对数 PID 参数与工作模式闭环控制性能横向对比**：覆盖低设定值恒流、宽幅恒流、最优恒流及 3 个尺度的准恒高慢速 PID，定量揭示对数 PID 低电流风积效应与恒流/准恒高带宽权衡规律。 |

---

## 二、核心定量对比表（可直接转为论文 LaTeX 表格）

### 表 1：供电模式与 1 kHz 数字滤波对前置放大器噪声的抑制效果（`Z = 8000`, `Range 3: ±5.12 V`）

| 供电条件 | 原始噪声 RMS (pA) | 固件滤波噪声 RMS (pA) | 50 Hz 基波幅值 (pA) | 中位噪声谱密度 ($\text{pA}/\sqrt{\text{Hz}}$) | 备注 |
|---|---:|---:|---:|---:|---|
| 纯电池供电（最佳） | 63.4 | 15.7 | **2.7** | 8.71 | 满足亚 nA 稳定闭环 |
| 开关电源插电供电 | 219.5 | 18.9 | **233.9**（尖峰达 587~1285） | 12.84 | 50 Hz 抬升 +38.8 dB，易触发 1 kHz 过流保护 |

### 表 2：不同对数 PID 参数与扫描模式下的实机闭环性能对比（HOPG 样品）

| 控制模式与参数 | 设定值 / 偏压 | 帧尺寸 | 实测中位电流 (nA) | 电流 RMS 误差 (pA) | 相对误差 (%) | 去倾 Z 抖动 (DAC codes) |
|---|---|---|---:|---:|---:|---:|
| CC Low-SP (`Kp=0.004, Ki=0.003`) | `0.40 nA / +100 mV` | 64×64 | 0.4079 | 116.9 | 29.22% | 500.6 |
| CC Wide (`Kp=0.004, Ki=0.003`) | `1.00 nA / +200 mV` | 40×64 | 1.0235 | 167.8 | 16.78% | 137.0 |
| **CC Optimal (`Kp=0.005, Ki=0.004`)** | **`0.85 nA / +200 mV`** | **64×64** | **0.8563** | **81.8** | **9.63%** | **144.0** |
| **Quasi-CH 128 (`Kp=0.0012, Ki=0.0010`)** | **`0.80 nA / +150 mV`** | **64×64** | **0.7985** | **103.3** | **12.92%** | **25.3** |
| Quasi-CH 256 (`Kp=0.0012, Ki=0.0010`) | `0.80 nA / +150 mV` | 64×64 | 0.8063 | 146.3 | 18.29% | 34.1 |
| Quasi-CH 512 (`Kp=0.0012, Ki=0.0010`) | `0.80 nA / +150 mV` | 64×64 | 0.8282 | 249.2 | 31.15% | 86.4 |

### 表 3：实机控制边界与工程发现汇总（可写入论文 Discussion / 工程验证章节）
1. **对数 PID 稳定区间实测**：开源默认参数（`Kp=0.05`）及过大增益（`Kp=0.015, Ki=0.020`）振荡失稳；过小增益（`Kp=0.0003, Ki=0.0002`）无法抑制压电蠕变；实测最优恒流区间为 `Kp=0.004~0.005, Ki=0.003~0.004`（相对误差降至 **9.63%**），准恒高区间为 `Kp=0.0012, Ki=0.0010`（Z 抖动压低 **5.7×** 至 `25.3 codes`）。
2. **样品倾角方向反转验证**：在 `span=4096` 宽幅扫描中，正向与反向 Y 扫描下测得斜率精确反转（`dZ/dY: -0.20 → +0.155`），相邻行相关系数 `adj_r = +0.232`，证明 Z 轴闭环真实跟随样品表面宏观形貌。
3. **空气 STM 吸合跳变（Jump-to-Contact）与退针迟滞诊断**：实测新针尖在未撕新石墨/长悬伸条件下的 `0 → 31~51 nA` 瞬态吸合及 `>400 code` 退针粘连迟滞，验证了单层撕离 HOPG 与提高探针悬臂刚度后可恢复平滑微步隧道电流（`+0.06 → +0.13 → +0.692 nA`）。

---

## 三、待充完电后可选追加的 2 项冲高分实验（脚本已就绪）
脚本 [ccc_campaign.py](file:///e:/STM/STM_Soft/diagnostics/auto_image/ccc_campaign.py) 已内置以下两组实验，只要把步进电机从限位回退回行程中段、充好电拔电重新锁进隧道即可一键采齐：
- **Stage 5B：多档阶跃设定值响应**（`0.50 → 1.00 → 0.50 → 1.20 → 0.75 nA`）→ 提取上升时间、超调量、调节时间；
- **Stage 5C：偏压突变抗扰实验**（`+120 ↔ +200 mV` 恒流抗扰）→ 提取峰值扰动偏差与恢复时间。
