"""Use official Noto CJK SC TrueType outlines for portable searchable PDFs."""
from hashlib import sha256
from urllib.request import urlopen

from config import VALIDATION

BASE = "https://raw.githubusercontent.com/notofonts/noto-cjk/Sans2.004/"
FONT_PATH = "Sans/Variable/TTF/NotoSansCJKsc-VF.ttf"
FONT_SHA256 = "990c807e79c25662a5a9ecf7f971baeb2bf2eab9a559e5ecf15cdfdb8561d21f"


def download(relative, dest):
    if not dest.is_file():
        with urlopen(BASE+relative,timeout=60) as response:
            payload = response.read()
        temporary = dest.with_suffix(".download")
        temporary.write_bytes(payload)
        temporary.replace(dest)


def register():
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont
    import matplotlib as mpl
    from matplotlib import font_manager

    cache = VALIDATION/"phase3"/"fonts"
    cache.mkdir(parents=True,exist_ok=True)
    variable = cache/"NotoSansCJKsc-VF.ttf"
    download(FONT_PATH,variable)
    download("LICENSE",cache/"OFL.txt")
    if sha256(variable.read_bytes()).hexdigest()!=FONT_SHA256:
        raise ValueError("Noto Sans CJK SC font checksum differs from the pinned Sans2.004 asset")
    paths = []
    for weight, label in ((400,"Regular"),(700,"Bold")):
        target = cache/f"NotoSansCJKsc-{label}.ttf"
        if not target.is_file():
            font = TTFont(variable)
            static = instantiateVariableFont(font,{"wght":weight},updateFontNames=True)
            temporary = target.with_suffix(".build")
            static.save(temporary)
            temporary.replace(target)
        paths.append(target)
    family = font_manager.FontProperties(fname=paths[0]).get_name()
    font_manager.fontManager.ttflist[:] = [f for f in font_manager.fontManager.ttflist if f.name!=family]
    for path in paths:
        font_manager.fontManager.addfont(path)
    mpl.rcParams.update({"font.family":[family,"DejaVu Sans"],"pdf.fonttype":42})
    for style,path in zip(("normal","bold"),paths):
        selected = font_manager.findfont(font_manager.FontProperties(family=family,weight=style))
        if selected!=str(path):
            raise RuntimeError(f"Expected portable Noto file for {style}, resolved to {selected}")
    return str(variable)
