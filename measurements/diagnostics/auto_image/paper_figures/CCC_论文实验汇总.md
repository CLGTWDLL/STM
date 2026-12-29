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

## 三、2026-12-29 新针尖全套实机突破与控制基准（已全部采集完成）

| 编号 | 图表文件 | 原始数据目录 | 核心定量结论 |
|---|---|---|---|
| **Fig. 6（四联总图）** | [fig6_newtip_tunneling_and_control.png](file:///e:/STM/STM_Soft/diagnostics/auto_image/paper_figures/fig6_newtip_tunneling_and_control.png) | `ccc_20261229_134645`, `154841`, `163121` | **新针尖量子隧穿与 1 kHz 离散稳定重整定总览**：(a) 指数 $I(Z)$ 曲线（$2\kappa=0.1575\text{ /code}$）；(b) 单极（$r=0.9954, 76\,\mathrm{M\Omega}$）与**对称双极 I–V（$-120..+120\text{ mV}, r=0.9823, 133\,\mathrm{M\Omega}$）**；(c) 极尖针尖 4 档 Log-PID 误差-稳定性 U 形曲线；(d) `span=1024` 正反扫压电弓形闭环复现（$r=0.693, \text{xcorr}=0.711$）。 |
| **Fig. 7** | [fig7_newtip_4level_pid_benchmark.png](file:///e:/STM/STM_Soft/diagnostics/auto_image/paper_figures/fig7_newtip_4level_pid_benchmark.png) | `ccc_20261229_163121/pid_sweep.csv` | **基于 $I(Z)$ 辨识的离散环路增益整定验证**：实测新针尖植物增益 $G_p = 50425 \times 0.1575 \approx 7942$；重整定后 4 档对比：`Ultra-Slow (522.9 pA, 100%)` → `Quasi-CH (404.3 pA, 100%)` → **`Optimal CC (299.2 pA, 100%, 稳态均值 0.7985 nA vs 0.800 nA)`** → `Aggressive (462.3 pA, 72%, 触发 4500 pA 硬件保护安全退针)`。 |
| **Fig. 8** | [fig8_newtip_scanner_bow_audit.png](file:///e:/STM/STM_Soft/diagnostics/auto_image/paper_figures/fig8_newtip_scanner_bow_audit.png) | `ccc_20261229_154841/cc_span_1024` | **压电扫描器弓形跟踪与真实性审计**：正扫/反扫逐行去斜后复现对称抛物线弓形（`30–40 codes`，`adj_row_r = +0.830`，`xcorr = +0.711`），证实 XY 扫描与 Z 闭环真实联动。 |
| **隔振与弹簧专项报告** | [STM隔振与热漂移分析与弹簧减振方案.md](file:///e:/STM/STM_Soft/diagnostics/auto_image/paper_figures/STM隔振与热漂移分析与弹簧减振方案.md) | `ccc_20261229_160435`（`span=0` vs `span=10`） | **极小窗口振动定量反演与两级弹簧隔振设计**：证实开路电底噪仅 `15.3 pA (50 Hz 3.0 pA)`，但 `span=0/10` 隧穿起伏 `ΔI/I ≈ 5.8–6.2%`（等效机械微振 `0.03–0.07 Å RMS`）+ 热漂移 `32–190 codes/s`，并给出两级拉簧悬挂（$f_1 \approx 1.2\text{ Hz}$ + 涡流磁阻尼）与金属/氟橡胶堆叠方案。 |

### 表 4：极尖新针尖 4 档 1 kHz Log-PID 动态对比实测（`+150 mV`, `sp = 0.800 nA`, `ccc_20261229_163121`）

| 档位 | $K_p$ | $K_i$ | 锁定率 (%) | 稳态电流均值 (nA) | 追踪误差 RMS (pA) | P95 误差 (pA) | Z 抖动 std (codes) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Ultra-Slow | `6.3e-5` | `6.0e-6` | 100.0% | 1.0929 | 522.9 | 1128.0 | 128.3 |
| Quasi-CH | `9.0e-5` | `1.2e-5` | 100.0% | 0.8424 | 404.3 | 870.8 | 134.0 |
| **Optimal CC** | **`1.8e-4`** | **`2.5e-5`** | **100.0%** | **0.7985** | **299.2** | **598.0** | **175.1** |
| Aggressive | `3.6e-4` | `5.5e-5` | 72.1% | 0.3878 | 462.3 | 705.4 | 2630.3 |
