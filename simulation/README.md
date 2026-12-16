# STM 扫描隧道显微镜电路仿真代码与分析

本目录独立存放 STM 控制板（Analog Controller）与隧穿电流前置放大板（PreAmp）的自动化 `ngspice 41` / Python 电路仿真代码、TI 官方 SPICE 宏模型、分析报告与专题实验对照（与仓库中的 `pcb/`、`shield_box/`、`docs/` 分离存放）。

## 主要内容导航

- **完整电路仿真与性能分析报告**：[STM_电路仿真与性能分析报告.md](STM_电路仿真与性能分析报告.md)
- **分阶段文档**：
  - [电路拓扑核查与缺失信息](docs/circuit_inventory_and_missing_info.md)
  - [TI 官方 OPA627 / OPA2227 模型验证](docs/model_verification.md)
  - [Phase 2 仿真细目（TIA / 压电驱动 / 供电树）](docs/phase2_summary.md)
  - [Phase 3 仿真细目（ADS8685 量化混叠 / 压电六维清晰度）](docs/phase3_summary.md)
- **专项实验与实测对照**：
  - [SPI 串阻 33 Ω vs 22 Ω 信号完整性分析](docs/r33_to_r22_analysis.md)（脚本：[study_r33_to_r22.py](src/study_r33_to_r22.py)）
  - [5 Hz 锯齿波（200 MΩ 串联，C8 = 15 pF vs 5 pF）仿真](src/study_sawtooth_15pf.py)
  - [拆除 C8 后仿真与 RIGOL 示波器实测差异分析](docs/sawtooth_no_c8_scope_diff.md)（脚本：[study_sawtooth_no_c8.py](src/study_sawtooth_no_c8.py)）
  - [拆除 C8 后含完整板级/杜邦线/工频寄生参数的真实 ngspice 模型](docs/sawtooth_no_c8_realistic_model.md)（脚本：[study_sawtooth_no_c8_realistic.py](src/study_sawtooth_no_c8_realistic.py)）
- **图表输出**：[figures/](figures/)（`fig01`–`fig11`）

## 目录结构

```text
simulation/
├── README.md                          # 说明文档（本文件）
├── STM_电路仿真与性能分析报告.md       # 主仿真与性能分析报告
├── ENV_INFO.md                        # Conda / Python / ngspice 环境记录
├── setup_env.sh                       # 创建或检查 stm_sim 环境
├── run_phase1.sh / run_phase2.sh / run_phase3.sh / run_all.sh
├── src/                               # 全部建模、ngspice 仿真、绘图与报告生成脚本
├── models/
│   ├── vendor_raw/                    # TI 原版宏模型与 SHA-256 清单
│   ├── ngspice/                       # ngspice 41 适配库（noisy=0 修复）与 diff
│   └── scenarios/                     # 供电场景网表
├── docs/                              # 分阶段与专项分析文档
├── data/                              # 结构化汇总 JSON（原始大容量 CSV/NPZ 向量不入库，可重新运行生成）
├── figures/                           # 300 DPI 高清仿真结果图（PNG）
└── validation/                        # 报告引用的模型噪声对标图（运行日志与缓存不入库）
```

## 运行与复现

```bash
cd simulation

# 1. 配置独立 conda 环境（Python + ngspice 41）
bash setup_env.sh

# 2. 运行全流程仿真与报告生成
bash run_all.sh

# 3. 单独运行专项锯齿波实测对照仿真
python src/study_sawtooth_15pf.py
python src/study_sawtooth_no_c8.py
python src/study_sawtooth_no_c8_realistic.py
```

*(注：为了保持仓库轻量化，脚本自动生成的海量临时网表 `netlists/`、大容量原始 CSV 扫描数据与 `.npz`/`.dat` 向量缓存已通过 `.gitignore` 忽略，运行对应脚本即可重新生成。)*
