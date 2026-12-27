"""Always-visible bottom-right dock: Color-coded Debug Information (Dimsmary DebugGenerator)."""

from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path

from PySide6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)


class LogPanel(QGroupBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("调试日志 (Debug Information)", parent)
        self._dark = False
        root = QHBoxLayout(self)
        root.setContentsMargins(8, 10, 8, 8)
        root.setSpacing(6)

        self.viewer = QTextBrowser()
        self.viewer.setOpenExternalLinks(False)
        self.viewer.document().setMaximumBlockCount(3000)
        root.addWidget(self.viewer, 1)

        btns = QVBoxLayout()
        btns.setSpacing(6)
        self.btn_save = QPushButton("保存")
        self.btn_clear = QPushButton("清空")
        btns.addStretch()
        btns.addWidget(self.btn_save)
        btns.addWidget(self.btn_clear)
        root.addLayout(btns)

        self.btn_clear.clicked.connect(self.viewer.clear)
        self.btn_save.clicked.connect(self.save_log)

    def apply_theme(self, dark: bool) -> None:
        self._dark = dark

    def append(self, category: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        palette_light = {
            "Error": "#dc2626",
            "SelfTest": "#15803d",
            "System": "#1d4ed8",
            "Approach": "#b45309",
        }
        palette_dark = {
            "Error": "#f87171",
            "SelfTest": "#4ade80",
            "System": "#60a5fa",
            "Approach": "#fbbf24",
        }
        color = (palette_dark if self._dark else palette_light).get(category)
        line = f"[{ts}] [{category}] {message}"
        safe = escape(line)
        if color:
            self.viewer.append(f'<span style="color:{color};">{safe}</span>')
        else:
            self.viewer.append(safe)

    def save_log(self) -> None:
        default_dir = Path(__file__).resolve().parent.parent / "logs"
        default_dir.mkdir(exist_ok=True)
        default_name = default_dir / f"openstm_h7_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        path, _ = QFileDialog.getSaveFileName(self, "保存运行日志", str(default_name), "Log Files (*.log *.txt)")
        if not path:
            return
        Path(path).write_text(self.viewer.toPlainText(), encoding="utf-8")
        self.append("System", f"日志已保存到 {path}")
