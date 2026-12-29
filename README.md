# STM 扫描隧道显微镜

这是我参考机械小熊猫与 Dimsmary OpenSTM 工程自主重新设计的大气扫描隧道显微镜（STM），包含控制板与前置放大板 PCB、屏蔽盒 CAD、隔震结构与全套结项汇报文档、STM32H723 固件、PySide6 桌面控制上位机以及完整的真机隧穿与闭环控制实测数据。

## 仓库目录总览

| 内容 | 路径 / 入口 |
| --- | --- |
| **STM 结项汇报全套定稿**（总报告、电路、软件、结构 PDF/DOCX、隔震架子报告） | [STM结项汇报/](STM结项汇报/) |
| **结项总报告 / 电路报告 / 软硬件报告 / CCC 论文 LaTeX 源码** | [docs/STM项目结项总报告/](docs/STM项目结项总报告/) · [docs/STM电路设计报告/](docs/STM电路设计报告/) · [docs/STM软硬件设计与测试报告/](docs/STM软硬件设计与测试报告/) · [docs/CCC2027_Paper/](docs/CCC2027_Paper/) |
| **隔震与热漂移分析及弹簧减振参考** | [docs/STM隔振与热漂移分析与弹簧减振方案.md](docs/STM隔振与热漂移分析与弹簧减振方案.md) · [docs/reference/damping_system/](docs/reference/damping_system/) |
| **控制板 `Analog` 与前放板 `PreAmp` PCB 工程**（嘉立创 EDA 专业版） | [pcb/STM_2026-12-11.epro2](pcb/STM_2026-12-11.epro2) · [pcb/STM_2026-12-08.epro2](pcb/STM_2026-12-08.epro2) |
| **屏蔽盒及盒盖 3D 模型**（SolidWorks 源文件及 STL、STEP） | [shield_box/](shield_box/) |
| **电路 SPICE 仿真、TI 宏模型与实测对照** | [simulation/](simulation/) |
| **电源母线功耗核算** | [docs/STM_功耗与母线电流核算.md](docs/STM_功耗与母线电流核算.md) |
| **15 组精选真机实测数据、300 DPI 论文汇总图与实物照片** | [measurements/](measurements/) · [精选实验索引](measurements/diagnostics/auto_image/runs/README.md) · [CCC 论文实验汇总](measurements/diagnostics/auto_image/paper_figures/CCC_论文实验汇总.md) |
| **OpenSTM-H7 桌面上位机**（PySide6 + pyqtgraph，一键启动） | [software/OpenSTM-H7/](software/OpenSTM-H7/) |
| **STM32H723 自研控制板固件**（CMake + HAL + USB CDC，含 `±3 V` 精细 X/Y 命令 `0x09`） | [software/stm32h7_self_controller/](software/stm32h7_self_controller/) |

## 真机实测核心指标（截至 2026-12-29）

- **低噪声模拟前端**：自制板 `H2` 裸板 E 档（±5.12 V）接地去均值底噪 **96.77 µV（0.97 pA 等效）**，电池供电下 50 Hz 工频干扰低至 **2.95–3.0 pA**；12 kS/s 四路 DAC→ADC 同步串扰未检出（0.31–2.27 µV RMS）；耦合 100 MΩ 前放斜率与示波器误差 < 0.7%。
- **HOPG 真实量子隧穿验证**：实测指数型 $I(Z)$ 隧穿曲线（$2\kappa = 0.1575\text{ /code}$），单极性 $I\text{–}V$ 线性度 $r = 0.9954$，$-120\text{–}+120\text{ mV}$ 对称双极性 $I\text{–}V$ 线性度 $r = 0.9823$（结阻 $R \approx 133\text{ M}\Omega$）。
- **1 kHz Log-PID 闭环与多尺度扫描**：4 档增益对比基准中 `Optimal CC` 达 **299.2 pA RMS / 100% 锁定**（设定点 0.8 nA、实测均值 0.7985 nA），完成设定点阶跃、偏置扰动抑制、扫描器弧形重复性验证（$r = 0.693$ / xcorr $0.711$）及 `64×64` / `96×96` 恒流与恒高成像。
- **精细 X/Y 量程固件升级**：新增 `CMD_SET_XY_RANGE (0x09)` 动态切换 `AD5761R` ±10 V / ±3 V 量程，使 X/Y DAC 步进分辨率提升 **3.33×**（91.6 µV/LSB），并通过 5 档多尺度真机扫描验证（`ccc_20261229_193327`）。

## 快速启动上位机

拉取本仓库后，只需本机已安装 **Python 3.10+**：

- **Windows**：直接双击运行 [`software/OpenSTM-H7/launch.bat`](software/OpenSTM-H7/launch.bat)（首次运行自动创建 `.venv` 并安装依赖）。
- **macOS / Linux**：
  ```bash
  cd software/OpenSTM-H7
  chmod +x launch.sh && ./launch.sh
  ```
- **无硬件离线试用**：打开上位机后点击左下角「**模拟**」按钮，即可离线体验实时隧穿曲线、手动 DAC、I–Z / I–V 谱线扫描、二维成像与自动逼近/PID 全流程。

详细说明见 [OpenSTM-H7 说明文档](software/OpenSTM-H7/README.md) 与 [STM32H723 固件说明](software/stm32h7_self_controller/README-Windows.md)。

## 参考来源

- [机械小熊猫（MechRedPanda）的 STM 工程](https://github.com/MechRedPanda/red-panda-stm)（硬件与原始控制方案参考）
- [Dimsmary 的 OpenSTM 工程](https://github.com/Dimsmary/OpenSTM)（上位机三段式交互与模块化架构参考）
- [Dan Berard 的自制 STM](https://dberard.com/home-built-stm/)
