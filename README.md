# STM 扫描隧道显微镜

这是我参考机械小熊猫的 STM 工程做的版本。这里放我重新设计的控制板、隧穿电流前置放大板、配套的屏蔽盒模型，以及 STM32H723 固件与桌面控制上位机。

| 内容 | 文件 |
| --- | --- |
| 控制板 `Analog` 和前放板 `PreAmp` 的原理图与 PCB | [嘉立创 EDA 专业版工程，2026-12-08](pcb/STM_2026-12-08.epro2) |
| 屏蔽盒和盖子的 SolidWorks 源文件及 STL、STEP 导出 | [shield_box](shield_box/) |
| 旧版控制板的电源母线功耗估算 | [2026-11-13 功耗核算](docs/STM_功耗与母线电流核算.md) |
| 电路 SPICE 仿真代码、TI 宏模型、实测对照与分析报告 | [simulation](simulation/) |
| STM 软件报告 | [STM软件报告.pdf](docs/STM软件报告.pdf) |
| **OpenSTM-H7 桌面上位机**（PySide6 + pyqtgraph，一键启动） | [software/OpenSTM-H7](software/OpenSTM-H7/) |
| **STM32H723 自研控制板固件**（CMake + HAL + USB CDC） | [software/stm32h7_self_controller](software/stm32h7_self_controller/) |

真机实测：零点偏移仅 0.8mV，本底噪声峰峰值 11.3pA，压电正弦回环 RMS误差<0.04%，通道串扰<0.2mV，全程 0错帧实时遥测。

PCB 工程可用嘉立创 EDA 专业版导入。控制板使用 ADS8685 采集前放信号，四颗 AD5761R 提供扫描和偏置输出。前放板使用 OPA627，把隧穿电流转换成电压。

## 快速启动上位机

拉取本仓库后，只需本机已安装 **Python 3.10+**：

- **Windows**：直接双击运行 [`software/OpenSTM-H7/launch.bat`](software/OpenSTM-H7/launch.bat)（首次运行会自动创建 `.venv` 虚拟环境并安装 `PySide6`、`pyqtgraph`、`pyserial`、`numpy`、`Pillow`，完成后自动打开上位机）。
- **macOS / Linux**：
  ```bash
  cd software/OpenSTM-H7
  chmod +x launch.sh && ./launch.sh
  ```
- **无硬件离线试用**：打开上位机后，点击左下角「**模拟**」按钮，即可离线体验实时隧穿曲线、手动 DAC、I–Z / I–V 谱线扫描、单线扫描、逐行实时二维成像与自动逼近/PID 全流程。

详细说明见 [OpenSTM-H7 说明文档](software/OpenSTM-H7/README.md) 与 [STM32H723 固件说明](software/stm32h7_self_controller/README-Windows.md)。

## 参考来源

本项目参考了以下开源 STM 工程，感谢各位作者分享设计资料：

- [机械小熊猫（MechRedPanda）的 STM 工程](https://github.com/MechRedPanda/red-panda-stm)（硬件与原始控制方案参考）
- [Dimsmary 的 OpenSTM 工程](https://github.com/Dimsmary/OpenSTM)（上位机三段式交互与模块化架构参考）
- [Dan Berard 的自制 STM](https://dberard.com/home-built-stm/)
