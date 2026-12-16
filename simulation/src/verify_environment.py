"""Exercise the conda scientific stack, ngspice, and Chinese glyph rendering."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import warnings

from config import DATA, NGSPICE_BIN, PROJECT, VALIDATION, configure_matplotlib


def main():
    font = configure_matplotlib()
    import fontTools
    import matplotlib
    from matplotlib import font_manager, ft2font, pyplot as plt
    import numpy
    import pandas
    import scipy

    modules = (numpy, scipy, matplotlib, pandas, fontTools)
    packages = {module.__name__: {"version": module.__version__, "path": module.__file__}
                for module in modules}
    version = subprocess.check_output([NGSPICE_BIN, "--version"], text=True)
    ngspice = re.search(r"ngspice-[^\s]+", version).group(0)
    conda_bin = os.environ.get("STM_CONDA_BIN", "/home/lhh/miniconda3/condabin/conda")
    conda = subprocess.check_output([conda_bin, "--version"], text=True).strip()
    uv = subprocess.check_output(["/home/lhh/.local/bin/uv", "--version"], text=True).strip()

    texts = ["扫描隧道显微镜｜中文绘图验证", "频率（赫兹）", "输入参考噪声（纳伏）", "负号 − 电压 ±"]
    selected = font_manager.findfont(font["family"], fallback_to_default=False)
    face = ft2font.FT2Font(selected)
    missing = sorted({char for line in texts for char in line if not face.get_char_index(ord(char))})
    if missing:
        raise ValueError(f"Missing Chinese plot glyphs: {missing}")

    VALIDATION.mkdir(parents=True, exist_ok=True)
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message=r"Glyph .*missing.*")
        fig, ax = plt.subplots(figsize=(6.0, 3.3), layout="constrained")
        ax.plot([0, 1, 2], [-2, 1, 2], marker="o", label=texts[3], color="#116a68")
        ax.set(title=texts[0], xlabel=texts[1], ylabel=texts[2])
        ax.legend()
        fig.savefig(VALIDATION / "chinese_font_check.png")
        plt.close(fig)

    details = {"prefix": sys.prefix, "python": sys.version.split()[0], "python_bin": sys.executable,
               "conda": conda, "uv": uv, "ngspice": ngspice, "ngspice_bin": str(NGSPICE_BIN),
               "packages": packages, "font": font, "resolved_font": selected, "missing_glyphs": missing}
    DATA.mkdir(exist_ok=True)
    (DATA / "environment.json").write_text(json.dumps(details, indent=2, ensure_ascii=False) + "\n")
    lines = [
        "# Phase 1 仿真环境", "",
        f"- Conda 环境 `{sys.prefix}`，使用 conda-forge 安装，无需 sudo。",
        f"- Python {details['python']} · `{sys.executable}`",
        f"- {ngspice} · `{NGSPICE_BIN}`",
        f"- {conda} · `{conda_bin}`",
        f"- {uv} · 本阶段安装走 Conda。",
        "", "| Python 包 | 版本 | 导入路径 |", "| --- | --- | --- |",
        *(f"| {name} | {info['version']} | `{info['path']}` |" for name, info in packages.items()),
        "", "## 中文绘图", "",
        f"Matplotlib 使用 Agg 后端。系统字体 `{font['source']}` 的 face {font['face']} 是 "
        f"`{font['family']}`，从 TTC 单独注册简体中文字体，解析路径为 `{selected}`。",
        "检测标题、坐标轴、图例、Unicode 负号和 ± 的字形，并将渲染缺字警告设为错误。"
        "科研图样式保留 Unicode 负号、STIX 数学字体与 300 dpi 导出。",
        "", "[渲染验证图](validation/chinese_font_check.png) · [环境 JSON](data/environment.json)",
        "", "用 `bash setup_env.sh` 安装或复验，配置定义在 `src/config.py`。",
    ]
    (PROJECT / "ENV_INFO.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
