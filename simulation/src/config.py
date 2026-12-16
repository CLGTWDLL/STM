"""Project paths and headless plotting defaults."""
import os
from pathlib import Path
import shutil
import sys

PROJECT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT.parent
DATA = PROJECT / "data"
DOCS = PROJECT / "docs"
MODELS = PROJECT / "models"
VALIDATION = PROJECT / "validation"
DEFAULT_ENV = Path("/home/lhh/miniconda3/envs/stm_sim")

NGSPICE_BIN = Path(os.environ["STM_NGSPICE_BIN"]) if "STM_NGSPICE_BIN" in os.environ else next(
    (path for path in (Path(sys.prefix) / "bin/ngspice", DEFAULT_ENV / "bin/ngspice") if path.is_file()),
    Path(shutil.which("ngspice") or "ngspice"),
)


def configure_matplotlib():
    """Register the Simplified Chinese face explicitly, including on TTC installs."""
    os.environ.setdefault("MPLCONFIGDIR", str(VALIDATION / "matplotlib_cache"))
    import matplotlib as mpl
    from matplotlib import font_manager
    from fontTools.ttLib import TTFont
    import subprocess

    mpl.use("Agg")
    match = subprocess.check_output(
        ["fc-match", "-f", "%{family}|%{file}|%{index}", "Noto Sans CJK SC"], text=True
    )
    family, source, face = match.split("|")
    font_path = Path(source)
    if font_path.suffix.lower() == ".ttc":
        target = Path(os.environ["MPLCONFIGDIR"]) / f"{font_path.stem}-{face}.otf"
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or target.stat().st_mtime < font_path.stat().st_mtime:
            with TTFont(font_path, fontNumber=int(face)) as selected:
                selected.save(target)
        font_path = target
    font_manager.fontManager.addfont(font_path)
    active_family = font_manager.FontProperties(fname=font_path).get_name()
    font_manager.fontManager.ttflist[:] = [
        entry for entry in font_manager.fontManager.ttflist
        if entry.name != active_family or Path(entry.fname) == font_path
    ]
    mpl.rcParams.update({
        "font.family": [active_family, "DejaVu Sans"],
        "mathtext.fontset": "stix",
        "axes.unicode_minus": True,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.axisbelow": True,
        "grid.alpha": 0.25,
        "font.size": 11,
        "figure.dpi": 125,
        "savefig.dpi": 300,
        "pdf.fonttype": 42,
        "svg.fonttype": "path",
    })
    return {"reported_family": family, "family": active_family, "source": source,
            "face": int(face), "registered_path": str(font_path)}
