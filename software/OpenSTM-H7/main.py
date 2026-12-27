"""OpenSTM-H7 — Dimsmary-faithful 3-tier PySide6 + pyqtgraph host for STM32H723 STM."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from controllers.approach_panel import ApproachDock
from controllers.curve_scan_panel import CurveScanPanel
from controllers.image_scan_panel import ImageScanPanel
from controllers.line_scan_panel import LineScanPanel
from controllers.log_panel import LogPanel
from controllers.manual_panel import ManualPanel
from controllers.monitor_panel import MonitorBand
from controllers.settings_panel import SettingsPanel
from core.converter import ADC_RANGES
from core.protocol import TelemetrySample
from core.transport import H7Device, enumerate_ports

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"

LIGHT_QSS = """
QMainWindow, QWidget {
    background-color: #f3f5f9;
    color: #1e293b;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 12.5px;
}
QGroupBox {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    margin-top: 9px;
    padding-top: 6px;
    font-weight: 600;
    color: #0f172a;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QTabWidget::pane {
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    background-color: #f8fafc;
}
QTabBar::tab {
    background-color: #e2e8f0;
    color: #475569;
    padding: 6px 14px;
    border: 1px solid #cbd5e1;
    border-bottom: none;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    margin-right: 3px;
}
QTabBar::tab:selected {
    background-color: #ffffff;
    color: #0f172a;
    font-weight: 700;
    border-top: 2px solid #2563eb;
}
QLabel#currentValue {
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 14px;
    font-weight: 700;
    color: #c2410c;
}
QLabel#monoValue {
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-weight: 600;
    color: #0f172a;
}
QLabel#stateBadge {
    font-weight: 700;
    color: #1d4ed8;
}
QLabel#stageLabel {
    font-weight: 700;
    color: #0f172a;
}
QLabel#mutedLabel {
    color: #64748b;
    font-size: 11.5px;
}
QPushButton {
    background-color: #ffffff;
    color: #1e293b;
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    padding: 4px 10px;
}
QPushButton:hover {
    background-color: #f1f5f9;
    border-color: #94a3b8;
}
QPushButton:checked {
    background-color: #2563eb;
    color: #ffffff;
    border-color: #1d4ed8;
}
QPushButton#primaryButton {
    background-color: #2563eb;
    border-color: #1d4ed8;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#primaryButton:hover {
    background-color: #1d4ed8;
}
QPushButton#dangerButton {
    background-color: #dc2626;
    border-color: #b91c1c;
    color: #ffffff;
    font-weight: 700;
}
QPushButton#dangerButton:hover {
    background-color: #b91c1c;
}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QTextBrowser {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    padding: 2px 5px;
}
QProgressBar {
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    background-color: #e2e8f0;
    text-align: center;
    height: 17px;
}
QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 3px;
}
"""

DARK_QSS = """
QMainWindow, QWidget {
    background-color: #0f131a;
    color: #e2e8f0;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 12.5px;
}
QGroupBox {
    background-color: #161b24;
    border: 1px solid #2d3646;
    border-radius: 6px;
    margin-top: 9px;
    padding-top: 6px;
    font-weight: 600;
    color: #cbd5e1;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QTabWidget::pane {
    border: 1px solid #2d3646;
    border-radius: 4px;
    background-color: #131820;
}
QTabBar::tab {
    background-color: #1a202c;
    color: #94a3b8;
    padding: 6px 14px;
    border: 1px solid #2d3646;
    border-bottom: none;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    margin-right: 3px;
}
QTabBar::tab:selected {
    background-color: #222b3a;
    color: #ffffff;
    font-weight: 700;
    border-top: 2px solid #3b82f6;
}
QLabel#currentValue {
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 14px;
    font-weight: 700;
    color: #fb923c;
}
QLabel#monoValue {
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-weight: 600;
    color: #f8fafc;
}
QLabel#stateBadge {
    font-weight: 700;
    color: #60a5fa;
}
QLabel#stageLabel {
    font-weight: 700;
    color: #f8fafc;
}
QLabel#mutedLabel {
    color: #94a3b8;
    font-size: 11.5px;
}
QPushButton {
    background-color: #1f2735;
    color: #e2e8f0;
    border: 1px solid #374151;
    border-radius: 4px;
    padding: 4px 10px;
}
QPushButton:hover {
    background-color: #2b3548;
}
QPushButton:checked {
    background-color: #2563eb;
    color: #ffffff;
    border-color: #3b82f6;
}
QPushButton#primaryButton {
    background-color: #2563eb;
    border-color: #3b82f6;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#dangerButton {
    background-color: #dc2626;
    border-color: #ef4444;
    color: #ffffff;
    font-weight: 700;
}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QTextBrowser {
    background-color: #11161f;
    color: #f1f5f9;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 2px 5px;
}
QProgressBar {
    border: 1px solid #334155;
    border-radius: 4px;
    background-color: #11161f;
    text-align: center;
    height: 17px;
}
QProgressBar::chunk {
    background-color: #3b82f6;
    border-radius: 3px;
}
"""


class MainWindow(QMainWindow):
    def __init__(self, config_path: Path | None = None) -> None:
        super().__init__()
        self.config_path = config_path or CONFIG_PATH
        self.dark_mode = False
        self.setWindowTitle("OpenSTM-H7 · 扫描隧道显微镜控制台")
        self.resize(1340, 880)
        self.setMinimumSize(1100, 760)

        self.device = H7Device(self)
        self._frozen_raw: int | None = None
        self._frozen_count = 0
        self._banner_state: tuple[str, str] = ("", "")  # (level, text) cache to avoid 50Hz setStyleSheet freeze!
        self._last_fw_text = ""
        self._last_stop_reason = ""

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(8, 6, 8, 6)
        outer.setSpacing(6)

        # Prominent persistent Hardware / Power Fault Banner with 1-click unlock button
        self.fault_bar = QWidget()
        self.fault_bar.setVisible(False)
        fblay = QHBoxLayout(self.fault_bar)
        fblay.setContentsMargins(10, 5, 10, 5)
        fblay.setSpacing(8)
        self.fault_banner = QLabel("")
        self.fault_banner.setWordWrap(True)
        self.btn_fault_unlock = QPushButton("ADC 自检解锁")
        self.btn_fault_unlock.setStyleSheet(
            "background-color: #ffffff; color: #b91c1c; font-weight: 700; border: none; padding: 3px 10px;"
        )
        fblay.addWidget(self.fault_banner, 1)
        fblay.addWidget(self.btn_fault_unlock)
        outer.addWidget(self.fault_bar)

        # ================= MIDDLE BAND (created first so Settings can bind to it) =================
        self.monitor_band = MonitorBand(self.device)

        # ================= TOP TIER: 5 Dimsmary Workspace Tabs =================
        self.tabs = QTabWidget()
        self.curve_panel = CurveScanPanel(self.device)
        self.line_panel = LineScanPanel(self.device)
        self.scan_panel = ImageScanPanel(self.device)
        self.manual_panel = ManualPanel(self.device)
        self.settings_panel = SettingsPanel(self.device, self.monitor_band)

        self.tabs.addTab(self.curve_panel, "Curve Test (I–Z / I–V)")
        self.tabs.addTab(self.line_panel, "Line Scan (单线扫描)")
        self.tabs.addTab(self.scan_panel, "Image Scan (二维成像)")
        self.tabs.addTab(self.manual_panel, "Manual Control (手动控制)")
        self.tabs.addTab(self.settings_panel, "Settings (参数与自检)")
        self.tabs.setCurrentIndex(3)  # Start on Manual Control or Image Scan cleanly

        # Corner theme toggle button
        self.btn_theme = QPushButton("切换深色")
        self.tabs.setCornerWidget(self.btn_theme, Qt.Corner.TopRightCorner)

        # ================= BOTTOM TIER: Dimsmary 3-column Persistent Dock =================
        bottom_row = QWidget()
        blay = QHBoxLayout(bottom_row)
        blay.setContentsMargins(0, 0, 0, 0)
        blay.setSpacing(8)

        # Bottom-Left: H7 Connect Box (Dimsmary groupBox_2)
        conn_box = QGroupBox("H7 串口连接 (Connect)")
        cg = QGridLayout(conn_box)
        cg.setContentsMargins(8, 10, 8, 8)
        cg.setVerticalSpacing(5)

        cg.addWidget(QLabel("串口:"), 0, 0)
        self.combo_port = QComboBox()
        self.combo_port.setMinimumWidth(160)
        cg.addWidget(self.combo_port, 0, 1, 1, 2)

        cg.addWidget(QLabel("量程:"), 1, 0)
        self.combo_range = QComboBox()
        for spec in ADC_RANGES:
            self.combo_range.addItem(spec.label, spec.index)
        self.combo_range.setCurrentIndex(3)
        cg.addWidget(self.combo_range, 1, 1, 1, 2)

        self.btn_refresh = QPushButton("刷新")
        self.btn_connect = QPushButton("连接")
        self.btn_connect.setObjectName("primaryButton")
        self.btn_mock = QPushButton("模拟")
        cg.addWidget(self.btn_refresh, 2, 0)
        cg.addWidget(self.btn_connect, 2, 1)
        cg.addWidget(self.btn_mock, 2, 2)

        self.btn_adc_test = QPushButton("快速 ADC 自检")
        cg.addWidget(self.btn_adc_test, 3, 0, 1, 3)

        self.lbl_fw = QLabel("未连接")
        self.lbl_fw.setObjectName("mutedLabel")
        cg.addWidget(self.lbl_fw, 4, 0, 1, 3)

        # Bottom-Center: Approach & PID Dock (Dimsmary groupBox_4)
        self.approach_dock = ApproachDock(self.device, self.settings_panel.approach_params)

        # Bottom-Right: Debug Information Dock (Dimsmary groupBox_3)
        self.log_panel = LogPanel()

        blay.addWidget(conn_box, 2)
        blay.addWidget(self.approach_dock, 3)
        blay.addWidget(self.log_panel, 4)

        # Vertical splitter for crisp proportioning (Dimsmary top tabs / middle monitor / bottom docks)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.tabs)
        splitter.addWidget(self.monitor_band)
        splitter.addWidget(bottom_row)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 2)
        splitter.setStretchFactor(2, 2)
        splitter.setSizes([430, 200, 210])
        outer.addWidget(splitter, 1)

        # Status bar for prominent error feedback
        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(self._clear_status_alert)
        self.statusBar().showMessage("就绪 · 按 Esc 可随时急停 (CMD_STOP)")

        # Global Esc emergency stop
        self._esc_shortcut = QShortcut(QKeySequence("Escape"), self)
        self._esc_shortcut.activated.connect(self.device.emergency_stop)

        # Bindings
        self.btn_theme.clicked.connect(self._toggle_theme)
        self.btn_refresh.clicked.connect(self.refresh_ports)
        self.btn_connect.clicked.connect(self._toggle_connect)
        self.btn_mock.clicked.connect(self._toggle_mock)
        self.btn_adc_test.clicked.connect(self._quick_adc_test)
        self.btn_fault_unlock.clicked.connect(self._quick_adc_test)
        self.combo_range.activated.connect(self._on_range_selected)

        self.device.connected_changed.connect(self._on_connected_changed)
        self.device.telemetry_received.connect(self._on_telemetry)
        self.device.approach_progress.connect(self._on_approach_progress)
        self.device.log_message.connect(self.log_panel.append)
        self.device.error_banner.connect(self._show_error_alert)

        self.refresh_ports()
        self._load_config()
        self.apply_theme(self.dark_mode)
        self.log_panel.append("System", "OpenSTM-H7 已启动（Dimsmary 三段常驻架构 · STM32H723 固件协议）")

    def apply_theme(self, dark: bool) -> None:
        self.dark_mode = dark
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(DARK_QSS if dark else LIGHT_QSS)
        self.btn_theme.setText("切换浅色" if dark else "切换深色")
        self.monitor_band.apply_theme(dark)
        self.curve_panel.apply_theme(dark)
        self.line_panel.apply_theme(dark)
        self.scan_panel.apply_theme(dark)
        self.log_panel.apply_theme(dark)

    def _toggle_theme(self) -> None:
        self.apply_theme(not self.dark_mode)

    def _show_error_alert(self, message: str) -> None:
        self.statusBar().setStyleSheet("background-color: #dc2626; color: #ffffff; font-weight: 600;")
        self.statusBar().showMessage(f"异常提示: {message}")
        self._status_timer.start(6000)

    def _clear_status_alert(self) -> None:
        self.statusBar().setStyleSheet("")
        self.statusBar().showMessage("就绪 · 按 Esc 可随时急停 (CMD_STOP)")

    def refresh_ports(self) -> None:
        prev = self.combo_port.currentData()
        self.combo_port.clear()
        items = enumerate_ports()
        for dev, label in items:
            self.combo_port.addItem(label, dev)
        if not items:
            self.combo_port.addItem("未发现串口", "")
        elif prev:
            idx = self.combo_port.findData(prev)
            if idx >= 0:
                self.combo_port.setCurrentIndex(idx)

    def _toggle_connect(self) -> None:
        if self.device.is_connected:
            self.device.disconnect_device()
            return
        port = self.combo_port.currentData()
        if not port:
            QMessageBox.warning(self, "无可用串口", "未检测到串口，请插入 H7 USB OTG 数据线后点击“刷新”。")
            return
        try:
            self.device.connect_serial(port)
        except Exception as exc:
            QMessageBox.critical(self, "串口打开失败", f"无法打开 {port}：\n{exc}")

    def _toggle_mock(self) -> None:
        if self.device.is_connected and self.device.demo_mode:
            self.device.disconnect_device()
        else:
            self.device.connect_mock()

    def _quick_adc_test(self) -> None:
        if not self.device.is_connected:
            QMessageBox.warning(self, "未连接", "请先连接设备。")
            return
        self.device.run_self_test(1)

    def _on_range_selected(self, idx: int) -> None:
        if self.device.is_connected:
            self.device.set_adc_range(int(self.combo_range.itemData(idx)))

    def _set_fault_banner(self, level: str, text: str) -> None:
        state = (level, text)
        if state == self._banner_state:
            return
        self._banner_state = state
        if not level:
            self.fault_bar.setVisible(False)
            return
        bg = "#dc2626" if level == "error" else "#d97706"
        self.fault_bar.setStyleSheet(
            f"background-color: {bg}; color: #ffffff; border-radius: 4px;"
        )
        self.fault_banner.setStyleSheet("background-color: transparent; color: #ffffff; font-weight: 700;")
        self.fault_banner.setText(text)
        self.btn_fault_unlock.setVisible(level == "error")
        self.fault_bar.setVisible(True)

    def _on_approach_progress(self, prog) -> None:
        if prog.reason_text:
            self._last_stop_reason = prog.reason_text

    def _on_connected_changed(self, connected: bool, info: str) -> None:
        self.btn_connect.setText("断开" if connected else "连接")
        self.btn_mock.setText("退出模拟" if (connected and self.device.demo_mode) else "模拟")
        self._frozen_raw = None
        self._frozen_count = 0
        self._last_stop_reason = ""
        self._last_fw_text = ""
        self._set_fault_banner("", "")
        if connected:
            self.settings_panel.apply_ctrl_cfg(interactive=False)
            pol_tag = "Z+" if self.device.z_polarity > 0 else "Z-"
            fw_text = f"{info} · {pol_tag}"
            self._last_fw_text = fw_text
            self.lbl_fw.setText(fw_text)
            self.lbl_fw.setStyleSheet("color: #16a34a; font-weight: 600;")
        else:
            self.lbl_fw.setText(info)
            self.lbl_fw.setStyleSheet("")
            self.monitor_band.stop_recording()

    def _on_telemetry(self, sample: TelemetrySample) -> None:
        if self.combo_range.currentIndex() != sample.range_idx:
            self.combo_range.blockSignals(True)
            self.combo_range.setCurrentIndex(sample.range_idx)
            self.combo_range.blockSignals(False)

        # Update Z polarity tag only when changed
        if self.device.is_connected and self.device.pong:
            mode_tag = " [模拟]" if self.device.demo_mode else ""
            pol_tag = "Z+" if self.device.z_polarity > 0 else "Z-"
            fw_text = f"{self.device.pong.version_text}{mode_tag} · {pol_tag}"
            if fw_text != self._last_fw_text:
                self._last_fw_text = fw_text
                self.lbl_fw.setText(fw_text)

        # Hardware / Power / Preamp anomaly detection (cached to avoid GUI repolish lag)
        if sample.raw == self._frozen_raw:
            self._frozen_count += 1
        else:
            self._frozen_raw = sample.raw
            self._frozen_count = 0

        if not sample.valid:
            reason_hint = f"（停止原因：{self._last_stop_reason}）" if self._last_stop_reason else ""
            self._set_fault_banner(
                "error",
                f"硬件/控制故障：{sample.fault_summary or '控制器故障'}{reason_hint} — "
                f"检查电源或针距后，点击右侧「ADC 自检解锁」恢复！",
            )
            return

        volts = self.device.converter.adc_code_to_volts(sample.measured_code, sample.range_idx)
        fs_v = sample.range_spec.fs_v
        if abs(volts) >= 0.95 * fs_v:
            self._set_fault_banner(
                "warn",
                f"前放输出接近满量程 ({volts:+.2f} V / {sample.range_spec.label})：疑似 ±15 V 掉电、前放饱和或探针短路，请检查电源！",
            )
        elif self._frozen_count >= 50:
            self._set_fault_banner(
                "warn",
                f"ADC 读数已连续卡死在 {sample.raw}（无本底噪声）：疑似模拟电源掉电或前放无输出，请检查 ±15 V 供电！",
            )
        else:
            self._set_fault_banner("", "")

    def _load_config(self) -> None:
        if not self.config_path.exists():
            return
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            return
        self.dark_mode = bool(data.get("dark_mode", False))
        self.settings_panel.load_config(data.get("settings", {}))
        self.approach_dock.load_config(data.get("approach", {}))
        self.manual_panel.load_config(data.get("manual", {}))
        self.curve_panel.load_config(data.get("curve", {}))
        self.line_panel.load_config(data.get("line_scan", {}))
        self.scan_panel.load_config(data.get("image_scan", {}))

    def _save_config(self) -> None:
        data = {
            "dark_mode": self.dark_mode,
            "settings": self.settings_panel.get_config(),
            "approach": self.approach_dock.get_config(),
            "manual": self.manual_panel.get_config(),
            "curve": self.curve_panel.get_config(),
            "line_scan": self.line_panel.get_config(),
            "image_scan": self.scan_panel.get_config(),
        }
        try:
            self.config_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def closeEvent(self, event) -> None:
        self._save_config()
        self.monitor_band.stop_recording()
        self.device.disconnect_device()
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
