#!/usr/bin/env python3
"""Automated consistency, link, figure, and source-file immutability auditor."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sys

SRC_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SRC_DIR.parent
ROOT_DIR = PROJECT_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from report_metrics import load, metrics  # noqa: E402


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def audit() -> dict:
    report_path = PROJECT_DIR / "STM_电路仿真与性能分析报告.md"
    if not report_path.is_file():
        raise FileNotFoundError(f"Missing final report: {report_path}")
    text = report_path.read_text(encoding="utf-8")

    out_path = PROJECT_DIR / "validation" / "report_audit.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # 1. Markdown links & images
    link_pattern = re.compile(r"(!?)\[[^\]]+\]\(([^)]+)\)")
    checked_links = []
    missing_links = []
    image_links = []
    for is_img, target in link_pattern.findall(text):
        if target.startswith(("http://", "https://", "#")):
            continue
        clean = target.split("#", 1)[0]
        resolved = (report_path.parent / clean).resolve()
        exists = resolved.exists() or resolved == out_path.resolve()
        entry = {"target": target, "is_image": bool(is_img), "exists": exists}
        checked_links.append(entry)
        if is_img:
            image_links.append(entry)
        if not exists:
            missing_links.append(entry)

    # 2. All 7 figure PNG + PDF pairs exist and non-empty
    expected_figs = [
        "fig01_power_supply_headroom",
        "fig02_tia_dc_ac_transient",
        "fig03_tia_noise_analysis",
        "fig04_tia_sweeps_stability",
        "fig05_ads8685_resolution_limit",
        "fig06_piezo_clarity_dynamics_crosstalk",
        "fig07_piezo_clarity_noise_spatial",
    ]
    fig_checks = []
    for stem in expected_figs:
        png = PROJECT_DIR / "figures" / f"{stem}.png"
        pdf = PROJECT_DIR / "figures" / f"{stem}.pdf"
        fig_checks.append({
            "stem": stem,
            "png_ok": png.is_file() and png.stat().st_size > 50_000,
            "pdf_ok": pdf.is_file() and pdf.stat().st_size > 10_000,
            "png_bytes": png.stat().st_size if png.is_file() else 0,
            "pdf_bytes": pdf.stat().st_size if pdf.is_file() else 0,
        })

    # 3. Verify key metrics from report_metrics.py appear verbatim in report
    m = metrics()
    missing_metrics = []
    verified_metrics = 0
    for key, item in m.items():
        if item.display in text:
            verified_metrics += 1
        else:
            missing_metrics.append({"key": key, "display": item.display, "source": item.source})

    # 4. Verify method separation markers & required chapters exist
    required_markers = [
        "[真实器件 SPICE 仿真]",
        "[简化/行为级模型仿真]",
        "[理论解析计算]",
        "第 1 章",
        "第 2 章",
        "第 3 章",
        "第 4 章",
        "第 5 章",
        "第 6 章",
        "第 7 章",
        "缺失信息",
        "压电陶瓷输入信号清晰度",
        "ADS8685",
        "20 V",
    ]
    missing_markers = [mk for mk in required_markers if mk not in text]

    # 5. Verify original root source files unchanged vs circuit_truth.json SHA-256
    truth = load("circuit_truth.json")
    source_integrity = []
    for rel, expected in truth.get("source_sha256", {}).items():
        fpath = (ROOT_DIR / rel).resolve()
        actual = sha256_file(fpath) if fpath.is_file() else None
        source_integrity.append({
            "file": rel,
            "expected_sha256": expected,
            "actual_sha256": actual,
            "match": actual == expected,
        })

    # 6. Check all phase scripts exist
    scripts = ["setup_env.sh", "run_phase1.sh", "run_phase2.sh", "run_phase3.sh", "run_all.sh"]
    script_checks = {s: (PROJECT_DIR / s).is_file() for s in scripts}

    passed = (
        len(missing_links) == 0
        and all(f["png_ok"] and f["pdf_ok"] for f in fig_checks)
        and len(missing_markers) == 0
        and verified_metrics >= int(0.95 * len(m))
        and len(source_integrity) > 0
        and all(item["match"] for item in source_integrity)
        and all(script_checks.values())
    )

    result = {
        "passed": passed,
        "report_path": str(report_path),
        "report_chars": len(text),
        "total_links_checked": len(checked_links),
        "image_links_checked": len(image_links),
        "missing_links": missing_links,
        "figures": fig_checks,
        "metrics_total": len(m),
        "metrics_present_in_report": verified_metrics,
        "metrics_not_directly_printed": len(missing_metrics),
        "missing_markers": missing_markers,
        "source_integrity_checked": len(source_integrity),
        "source_integrity_all_match": all(item["match"] for item in source_integrity),
        "scripts": script_checks,
    }
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main() -> None:
    res = audit()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if not res["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
