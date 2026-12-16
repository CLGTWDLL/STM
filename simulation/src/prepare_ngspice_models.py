"""Preserve the zero-thermal-noise intent of the TI resistor cards in ngspice."""
import difflib
import json
import re

from config import MODELS


def main():
    raw = MODELS / "vendor_raw"
    target = MODELS / "ngspice"
    target.mkdir(exist_ok=True)
    counts = {}
    for entry in json.loads((raw / "manifest.json").read_text()).values():
        name = entry["library"]
        text = (raw / name).read_text("ascii")
        adapted, count = re.subn(
            r"(?im)^(R\S+\s+\S+\s+\S+\s+R_NOISELESS\s+\S+)[ \t]*$",
            r"\1 noisy=0", text,
        )
        adapted, cards = re.subn(
            r"(?im)^\.MODEL R_NOISELESS RES \(T_ABS=-273\.15\)[ \t]*$",
            ".MODEL R_NOISELESS RES", adapted,
        )
        if not count or cards != 1:
            raise ValueError(f"Unexpected vendor resistor declarations in {name}")
        (target / name).write_text(adapted, encoding="ascii")
        diff = difflib.unified_diff(text.splitlines(keepends=True), adapted.splitlines(keepends=True),
                                    f"vendor_raw/{name}", f"ngspice/{name}")
        (target / f"{name}.diff").write_text("".join(diff))
        counts[name] = count
    (target / "adaptation.json").write_text(json.dumps(counts, indent=2) + "\n")


if __name__ == "__main__":
    main()
