"""Tab 3: Dedicated 2D Image Scan panel with progressive line-by-line heatmaps & colorbars."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PIL import Image
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.converter import HardwareConverter
from core.protocol import ScanTransfer
from core.transport import H7Device


def _process_image(mat: np.ndarray, mode: str) -> np.ndarray:
    arr = mat.astype(np.float64, copy=True)
    finite = np.isfinite(arr)
    if not np.any(finite):
        return np.zeros_like(arr)
    fill = float(np.nanmedian(arr))
    arr = np.where(finite, arr, fill)
    if mode == "逐行中位数展平" and arr.ndim == 2 and arr.shape[0] > 1:
        row_med = np.median(arr, axis=1, keepdims=True)
        arr = arr - row_med + np.median(arr)
    elif mode == "平面去倾斜" and arr.ndim == 2 and arr.size >= 4:
        h, w = arr.shape
        yy, xx = np.mgrid[0:h, 0:w]
        design = np.column_stack([xx.ravel(), yy.ravel(), np.ones(arr.size)])
        coef, *_ = np.linalg.lstsq(design, arr.ravel(), rcond=None)
        arr = arr - (design @ coef).reshape(h, w)
    elif mode == "1%–99% 对比度拉伸":
        lo, hi = np.percentile(arr, [1.0, 99.0])
        if hi > lo:
            arr = np.clip(arr, lo, hi)
    return arr


def _to_uint8(arr: np.ndarray) -> np.ndarray:
    lo = float(np.min(arr))
    hi = float(np.max(arr))
    if hi - lo < 1e-12:
        return np.zeros(arr.shape, dtype=np.uint8)
    return np.clip((arr - lo) / (hi - lo) * 255.0, 0, 255).astype(np.uint8)


class ImageScanPanel(QWidget):
    def __init__(self, device: H7Device, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.device = device
        self._listening = False
        self._z_mat: np.ndarray | None = None
        self._i_mat: np.ndarray | None = None
        self._adc_raw_mat: np.ndarray | None = None

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # Left: Dual Live 2D Heatmaps with Colorbars + Hover readout
        img_col = QVBoxLayout()
        img_col.setSpacing(4)
        maps_row = QHBoxLayout()
        self.view_z, self.plot_z, self.img_z, self.cb_z = self._make_heatmap("形貌图 Z (code)", "inferno")
        self.view_i, self.plot_i, self.img_i, self.cb_i = self._make_heatmap("电流图 I (nA)", "viridis")
        maps_row.addWidget(self.view_z, 1)
        maps_row.addWidget(self.view_i, 1)
        img_col.addLayout(maps_row, 1)

        self.lbl_hover = QLabel("悬停图像可查看像素坐标、Z 码值与电流")
        self.lbl_hover.setObjectName("mutedLabel")
        img_col.addWidget(self.lbl_hover)
        root.addLayout(img_col, 3)

        # Right: 2D Scan Parameters (Dimsmary Image Scan tab)
        right = QVBoxLayout()
        sbox = QGroupBox("二维成像扫描参数 (Image Scan)")
        g = QGridLayout(sbox)
        g.setVerticalSpacing(5)

        g.addWidget(QLabel("起点角 (Corner):"), 0, 0)
        self.combo_corner = QComboBox()
        self.combo_corner.addItems(["UpLeft", "UpRight", "DownLeft", "DownRight"])
        g.addWidget(self.combo_corner, 0, 1, 1, 3)

        g.addWidget(QLabel("原点 X (code):"), 1, 0)
        self.spin_ox = QSpinBox()
        self.spin_ox.setRange(0, 65535)
        self.spin_ox.setValue(30768)
        g.addWidget(self.spin_ox, 1, 1)

        g.addWidget(QLabel("原点 Y (code):"), 1, 2)
        self.spin_oy = QSpinBox()
        self.spin_oy.setRange(0, 65535)
        self.spin_oy.setValue(30768)
        g.addWidget(self.spin_oy, 1, 3)

        g.addWidget(QLabel("尺寸 X (code):"), 2, 0)
        self.spin_sx = QSpinBox()
        self.spin_sx.setRange(1, 32768)
        self.spin_sx.setValue(4000)
        g.addWidget(self.spin_sx, 2, 1)

        g.addWidget(QLabel("尺寸 Y (code):"), 2, 2)
        self.spin_sy = QSpinBox()
        self.spin_sy.setRange(1, 32768)
        self.spin_sy.setValue(4000)
        g.addWidget(self.spin_sy, 2, 3)

        g.addWidget(QLabel("分辨率 Nx:"), 3, 0)
        self.spin_nx = QSpinBox()
        self.spin_nx.setRange(2, 512)
        self.spin_nx.setValue(64)
        g.addWidget(self.spin_nx, 3, 1)

        g.addWidget(QLabel("分辨率 Ny:"), 3, 2)
        self.spin_ny = QSpinBox()
        self.spin_ny.setRange(2, 512)
        self.spin_ny.setValue(64)
        g.addWidget(self.spin_ny, 3, 3)

        g.addWidget(QLabel("每像素采样:"), 4, 0)
        self.spin_samples = QSpinBox()
        self.spin_samples.setRange(1, 128)
        self.spin_samples.setValue(4)
        g.addWidget(self.spin_samples, 4, 1)

        g.addWidget(QLabel("显示滤波:"), 4, 2)
        self.combo_filter = QComboBox()
        self.combo_filter.addItems(["原始图", "1%–99% 对比度拉伸", "逐行中位数展平", "平面去倾斜"])
        g.addWidget(self.combo_filter, 4, 3)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        g.addWidget(self.progress, 5, 0, 1, 4)

        btns = QHBoxLayout()
        self.btn_start = QPushButton("开始二维扫描")
        self.btn_start.setObjectName("primaryButton")
        self.btn_stop = QPushButton("中止")
        self.btn_stop.setObjectName("dangerButton")
        self.btn_save = QPushButton("保存 CSV+PNG")
        btns.addWidget(self.btn_start, 2)
        btns.addWidget(self.btn_stop, 1)
        btns.addWidget(self.btn_save, 1)
        g.addLayout(btns, 6, 0, 1, 4)

        hint = QLabel("提示：PID 开启为恒流 (CC) 扫描，关闭为恒高 (CH) 扫描；图像将逐行实时刷新。")
        hint.setObjectName("mutedLabel")
        hint.setWordWrap(True)
        g.addWidget(hint, 7, 0, 1, 4)

        right.addWidget(sbox)
        right.addStretch()
        root.addLayout(right, 2)

        # Hover tracking on both plots
        self.plot_z.scene().sigMouseMoved.connect(lambda pos: self._on_hover(self.plot_z, pos))
        self.plot_i.scene().sigMouseMoved.connect(lambda pos: self._on_hover(self.plot_i, pos))

        self.btn_start.clicked.connect(self._start_2d_scan)
        self.btn_stop.clicked.connect(self._stop_scan)
        self.btn_save.clicked.connect(self._save_2d)
        self.combo_filter.currentIndexChanged.connect(self._redraw_2d)

        self.device.scan_progress.connect(self._on_progress)
        self.device.scan_updated.connect(self._on_updated)
        self.device.scan_finished.connect(self._on_finished)
        self.apply_theme(dark=False)

    @staticmethod
    def _make_heatmap(title: str, cmap_name: str):
        glw = pg.GraphicsLayoutWidget()
        p = glw.addPlot(title=title)
        p.setAspectLocked(True)
        p.invertY(True)
        img = pg.ImageItem()
        p.addItem(img)
        cmap = pg.colormap.get(cmap_name)
        cb = None
        if cmap is not None:
            img.setColorMap(cmap)
            cb = pg.ColorBarItem(colorMap=cmap, interactive=False, width=12)
            cb.setImageItem(img)
            glw.addItem(cb)
        return glw, p, img, cb

    def apply_theme(self, dark: bool) -> None:
        bg = "#161b22" if dark else "#ffffff"
        fg = "#cbd5e1" if dark else "#334155"
        for glw, p in ((self.view_z, self.plot_z), (self.view_i, self.plot_i)):
            glw.setBackground(bg)
            p.getAxis("left").setTextPen(fg)
            p.getAxis("bottom").setTextPen(fg)
            p.titleLabel.setText(p.titleLabel.text, color=fg)

    def _on_hover(self, plot_item, scene_pos) -> None:
        if self._z_mat is None or self._i_mat is None:
            return
        if not plot_item.sceneBoundingRect().contains(scene_pos):
            return
        pt = plot_item.vb.mapSceneToView(scene_pos)
        r, c = int(pt.x()), int(pt.y())
        h, w = self._z_mat.shape
        if 0 <= r < h and 0 <= c < w and np.isfinite(self._z_mat[r, c]):
            self.lbl_hover.setText(
                f"像素 (row={r}, col={c})  |  Z = {self._z_mat[r, c]:.0f} code  |  I = {self._i_mat[r, c]:+.4f} nA"
            )

    def _start_2d_scan(self) -> None:
        if not self.device.is_connected:
            QMessageBox.warning(self, "未连接", "请先连接设备。")
            return
        ox, oy = self.spin_ox.value(), self.spin_oy.value()
        sx, sy = self.spin_sx.value(), self.spin_sy.value()
        corner = self.combo_corner.currentIndex()
        if corner == 0:
            x0, x1, y0, y1 = ox, ox + sx, oy, oy + sy
        elif corner == 1:
            x0, x1, y0, y1 = ox + sx, ox, oy, oy + sy
        elif corner == 2:
            x0, x1, y0, y1 = ox, ox + sx, oy + sy, oy
        else:
            x0, x1, y0, y1 = ox + sx, ox, oy + sy, oy

        for v in (x0, x1, y0, y1):
            if not 0 <= v <= 65535:
                QMessageBox.warning(self, "范围越界", "扫描区域超出 0..65535，请调整原点或尺寸。")
                return
        z_now = self.device.last_sample.dac[2] if self.device.last_sample else 32768
        try:
            for xv in (x0, x1):
                for yv in (y0, y1):
                    HardwareConverter.check_rails(xv, yv, z_now)
            nx, ny = self.spin_nx.value(), self.spin_ny.value()
            self._z_mat = np.full((nx, ny), np.nan, dtype=np.float64)
            self._i_mat = np.full((nx, ny), np.nan, dtype=np.float64)
            self._adc_raw_mat = np.zeros((nx, ny), dtype=np.uint16)
            self._listening = True
            self.progress.setValue(0)
            self.device.start_scan(x0, x1, nx, y0, y1, ny, self.spin_samples.value())
            self.device.log_message.emit("Scan", f"启动二维扫描 {nx}×{ny}: X[{x0}..{x1}] Y[{y0}..{y1}]")
        except Exception as exc:
            self._listening = False
            QMessageBox.warning(self, "二维扫描启动失败", str(exc))

    def _stop_scan(self) -> None:
        self._listening = False
        self.device.emergency_stop()

    def _fill_from_transfer(self, tx: ScanTransfer) -> None:
        n = min(len(tx.z), len(tx.adc), tx.total)
        if n == 0:
            return
        range_idx = self.device.last_sample.range_idx if self.device.last_sample else 3
        z_flat = np.full(tx.total, np.nan, dtype=np.float64)
        i_flat = np.full(tx.total, np.nan, dtype=np.float64)
        a_flat = np.zeros(tx.total, dtype=np.uint16)

        z_flat[:n] = tx.z[:n]
        a_flat[:n] = tx.adc[:n]
        i_flat[:n] = [
            self.device.converter.adc_code_to_current_na(a, range_idx, demo=self.device.demo_mode)
            for a in tx.adc[:n]
        ]
        self._z_mat = z_flat.reshape((tx.nx, tx.ny))
        self._i_mat = i_flat.reshape((tx.nx, tx.ny))
        self._adc_raw_mat = a_flat.reshape((tx.nx, tx.ny))
        self._redraw_2d()

    def _on_progress(self, done: int, total: int) -> None:
        if self._listening and total > 0:
            self.progress.setValue(min(100, int(done * 100 / total)))

    def _on_updated(self, tx: ScanTransfer) -> None:
        if self._listening and tx.nx > 1 and tx.ny > 1:
            self._fill_from_transfer(tx)

    def _on_finished(self, tx: ScanTransfer) -> None:
        if self._listening and tx.nx > 1 and tx.ny > 1:
            self._listening = False
            self.progress.setValue(100)
            self._fill_from_transfer(tx)
            self.device.log_message.emit("Scan", f"二维扫描完成 ({tx.nx}×{tx.ny})")

    def _redraw_2d(self) -> None:
        mode = self.combo_filter.currentText()
        if self._z_mat is not None and np.any(np.isfinite(self._z_mat)):
            zd = _process_image(self._z_mat, mode)
            lo, hi = float(np.min(zd)), float(np.max(zd))
            levels = (lo - 1.0, hi + 1.0) if hi - lo < 1e-9 else (lo, hi)
            self.img_z.setImage(zd, levels=levels)
            if self.cb_z is not None:
                self.cb_z.setLevels(levels)
        if self._i_mat is not None and np.any(np.isfinite(self._i_mat)):
            id_ = _process_image(self._i_mat, mode)
            lo, hi = float(np.min(id_)), float(np.max(id_))
            levels = (lo - 0.01, hi + 0.01) if hi - lo < 1e-12 else (lo, hi)
            self.img_i.setImage(id_, levels=levels)
            if self.cb_i is not None:
                self.cb_i.setLevels(levels)

    def _save_2d(self) -> None:
        if self._z_mat is None or self._i_mat is None or not np.any(np.isfinite(self._z_mat)):
            QMessageBox.information(self, "无数据", "尚无二维扫描图像。")
            return
        data_root = Path(__file__).resolve().parent.parent / "data"
        data_root.mkdir(exist_ok=True)
        chosen = QFileDialog.getExistingDirectory(self, "选择导出父目录", str(data_root))
        if not chosen:
            return
        out_dir = Path(chosen) / f"scan_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        out_dir.mkdir(parents=True, exist_ok=True)

        np.savetxt(out_dir / "Z.csv", np.nan_to_num(self._z_mat), delimiter=",", fmt="%.0f")
        np.savetxt(out_dir / "ADC.csv", self._adc_raw_mat, delimiter=",", fmt="%d")
        np.savetxt(out_dir / "Current_nA.csv", np.nan_to_num(self._i_mat), delimiter=",", fmt="%.6f")

        mode = self.combo_filter.currentText()
        Image.fromarray(_to_uint8(_process_image(self._z_mat, mode))).save(out_dir / "Z.png")
        Image.fromarray(_to_uint8(_process_image(self._i_mat, mode))).save(out_dir / "Current.png")
        self.device.log_message.emit("Scan", f"二维扫描已导出到: {out_dir}")

    def get_config(self) -> dict:
        return {
            "ox": self.spin_ox.value(),
            "oy": self.spin_oy.value(),
            "sx": self.spin_sx.value(),
            "sy": self.spin_sy.value(),
            "nx": self.spin_nx.value(),
            "ny": self.spin_ny.value(),
            "samples": self.spin_samples.value(),
            "corner": self.combo_corner.currentIndex(),
        }

    def load_config(self, cfg: dict) -> None:
        self.spin_ox.setValue(int(cfg.get("ox", 30768)))
        self.spin_oy.setValue(int(cfg.get("oy", 30768)))
        self.spin_sx.setValue(int(cfg.get("sx", 4000)))
        self.spin_sy.setValue(int(cfg.get("sy", 4000)))
        self.spin_nx.setValue(int(cfg.get("nx", 64)))
        self.spin_ny.setValue(int(cfg.get("ny", 64)))
        self.spin_samples.setValue(int(cfg.get("samples", 4)))
        self.combo_corner.setCurrentIndex(int(cfg.get("corner", 0)))
