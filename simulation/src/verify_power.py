"""Validate battery polarity and reproduce the analytic thermal examples."""
import json
import math
import os
import subprocess

import numpy as np

from config import DATA, MODELS, NGSPICE_BIN, VALIDATION


def main():
    folder = VALIDATION / "power"
    folder.mkdir(parents=True, exist_ok=True)
    model = MODELS / "scenarios/dual_20v_battery.cir"
    bench = folder / "dual_20v_op.cir"
    bench.write_text(
        f'Ideal battery operating assumption at Controller.U14\n.include "{os.path.relpath(model, folder)}"\n'
        "XU14 vminus 0 vplus DUAL_20V_BATTERY\n"
        ".control\nop\nset wr_singlescale\nset wr_vecnames\n"
        "wrdata dual_20v_op.dat v(vminus) v(vplus)\nquit\n.endc\n.end\n"
    )
    completed = subprocess.run([NGSPICE_BIN, "-b", "-n", bench.name], cwd=folder, check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30)
    (folder / "dual_20v_op.log").write_text(completed.stdout)
    _, vminus, vplus = np.loadtxt(folder / "dual_20v_op.dat", skiprows=1)
    if not np.allclose([vminus, vplus], [-20, 20]):
        raise ValueError("Controller.U14 battery polarity mismatch")

    examples = [
        ("U17 SL7815", 15, 91.941, 9.0),
        ("U18 L7915CV", -15, 77.333, 4.5),
        ("U22 MC7805CDTG", 5, 7.25, 7.5),
        ("U16 BD733L5FP-CE2", 3.3, 1.574, 0.015),
    ]
    theory = {}
    for part, vout, load_mA, ground_mA in examples:
        drop = 20 - abs(vout)
        theory[part] = {"nominal_Vout_V": vout, "drop_V": drop,
                        "conditional_Iout_mA": load_mA, "conditional_Ignd_mA": ground_mA,
                        "dissipation_W": (drop * load_mA + 20 * ground_mA) / 1000}
    summary = {
        "简化/行为级模型仿真": {
            "case": "双 20 V 电池工况，仅验证理想端口极性，无负载",
            "U14_pin_V_vs_AGND": {"1": vminus, "2": 0, "3": vplus},
            "unknown_battery_impedance_ohm": None,
        },
        "理论解析计算": {
            "case": "沿用历史功耗报告的条件性负载和地电流预算",
            "prior_load_source": "STM_功耗与母线电流核算.md，稳压器损耗示例",
            "regulators": theory,
            "sum_W": math.fsum(item["dissipation_W"] for item in theory.values()),
            "MC7805C_typical_3p2mA_example_W": (15 * 7.25 + 20 * 3.2) / 1000,
        },
    }
    DATA.mkdir(exist_ok=True)
    (DATA / "power_phase1.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
