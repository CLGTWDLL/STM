# OpenSTM-H7

参考 [Dimsmary/OpenSTM](https://github.com/Dimsmary/OpenSTM) 三段式交互架构（顶部 5 功能页 + 中间常驻 3 曲线监控条 + 底部常驻连接/逼近/日志三栏）编写的 STM32H723 (`SELF / H2`) 扫描隧道显微镜上位机，基于 **PySide6 + pyqtgraph + pySerial**，直接对接同级目录的 `stm32h7_self_controller` 二进制固件。

## 快速启动（拉取仓库后一键运行）

需要本机已安装 **Python 3.10+**（Windows 安装时请勾选 `Add python.exe to PATH`）：

- **Windows**：直接双击 `launch.bat`（首次运行会自动创建 `.venv` 并安装全部依赖，随后自动启动界面）。
- **macOS / Linux**：
  ```bash
  chmod +x launch.sh && ./launch.sh
  ```
- **离线试用**：未接硬件时，点击左下角「**模拟**」即可离线体验完整功能（模拟握手、ADC 自检、实时隧穿曲线、I–Z / I–V 谱线、单线扫描、逐行实时二维成像、自动逼近与 PID 锁定、`Esc` 急停）。

## 模块结构

- **入口与主窗体**：[main.py](main.py)（浅色/深色主题切换、全局 `Esc` 急停、`config.json` 参数自动记忆）
- **核心通信层**
  - [core/converter.py](core/converter.py)：AD5761R / ADS8685 码值与电压/电流换算、U10 样品偏压反相、H2 四档接地零偏校正、±15 V 电源轨安全检查
  - [core/protocol.py](core/protocol.py)：STM32H723 `0xAA 0x55 + CRC16` 二进制帧编解码、指令构建器与事件解析器
  - [core/transport.py](core/transport.py)：`H7Device` 串口收发调度（含滑块同通道合并写入与逐片扫描推送）+ 内置离线模拟设备 `MockH7Link`
- **顶部 5 功能工作区**
  - `Curve Test` ([controllers/curve_scan_panel.py](controllers/curve_scan_panel.py))：I–Z（Z 确认后采样、防 PID 冲突、`ln|I|` 线性拟合 `R²`、过流自动退针）与硬件原生 I–V（支持双极性与 `dI/dV`）
  - `Line Scan` ([controllers/line_scan_panel.py](controllers/line_scan_panel.py))：独立单线扫描，实时双曲线显示电流与 Z 形貌
  - `Image Scan` ([controllers/image_scan_panel.py](controllers/image_scan_panel.py))：二维成像扫描，逐行实时刷新、Colorbar 标尺、悬停像素读数、4 起点角、展平/去倾斜、CSV+PNG 导出
  - `Manual Control` ([controllers/manual_panel.py](controllers/manual_panel.py))：首次连接自动同步 H7 当前 DAC、35 ms 防抖合并即时滑块写入、五路运放理论电压预览、步进电机手动/点动
  - `Settings` ([controllers/settings_panel.py](controllers/settings_panel.py))：遥测帧率/前放阻值/H2 零偏校正、PID & 逼近参数、压电测试波形与硬件自检
- **常驻监控与底部控制栏**
  - [controllers/monitor_panel.py](controllers/monitor_panel.py)：实时数字读数、三通道并排曲线与 CSV 录制
  - [controllers/approach_panel.py](controllers/approach_panel.py)：自动逼近、步进微调、PID 恒流开关与 `Esc` 急停
  - [controllers/log_panel.py](controllers/log_panel.py)：彩色时间戳分类日志与导出

## 运行离线自动化测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
