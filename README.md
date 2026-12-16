# STM 扫描隧道显微镜

这是我参考机械小熊猫的 STM 工程做的版本。这里放我重新设计的控制板、隧穿电流前置放大板，以及配套的屏蔽盒模型。

| 内容 | 文件 |
| --- | --- |
| 控制板 `Analog` 和前放板 `PreAmp` 的原理图与 PCB | [嘉立创 EDA 专业版工程，2026-12-08](pcb/STM_2026-12-08.epro2) |
| 屏蔽盒和盖子的 SolidWorks 源文件及 STL、STEP 导出 | [shield_box](shield_box/) |
| 旧版控制板的电源母线功耗估算 | [2026-11-13 功耗核算](docs/STM_功耗与母线电流核算.md) |
| 电路 SPICE 仿真代码、TI 宏模型、实测对照与分析报告 | [simulation](simulation/) |
| STM 软件报告 | [STM软件报告.pdf](docs/STM软件报告.pdf) |
真机实测：零点偏移仅 0.8mV，本底噪声峰峰值 11.3pA，压电正弦回环 RMS误差<0.04%，通道串扰<0.2mV，全程 0错帧实时遥测。
PCB 工程可用嘉立创 EDA 专业版导入。控制板使用 ADS8685 采集前放信号，四颗 AD5761R 提供扫描和偏置输出。前放板使用 OPA627，把隧穿电流转换成电压。

## 参考来源

本项目参考了机械小熊猫（MechRedPanda）公开的开源 STM 工程，感谢作者分享设计资料。原版的 CAD、PCB、固件和上位机程序可在上游仓库获取。 [机械小熊猫的 STM 工程](https://github.com/MechRedPanda/red-panda-stm)

机械小熊猫的项目也参考了 Dan Berard 的自制 STM。 [Dan Berard 的自制 STM](https://dberard.com/home-built-stm/)
