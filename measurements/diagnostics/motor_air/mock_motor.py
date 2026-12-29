"""Offline only. Build the unchanged H2 firmware with the memory-only host fixture."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
FW = HERE.parents[1] / "stm32h7_self_controller"
CORE = FW / "Core"
MOCK = FW / "tests" / "approach"
SOURCES = "crosstalk drv_ad5761 drv_adc drv_ads8685 drv_stepper pa4_saw proto_usb stm_engine".split()
CASES = ("round-trip", "busy-reverse", "stop", "tx-stall",
         "usb-before-dispatch", "dtr-before-dispatch",
         "usb-before-ack", "dtr-before-ack", "usb-after-ack", "dtr-after-ack")


def run():
    c_files = [CORE / "Src" / (name + ".c") for name in SOURCES]
    inputs = c_files + [MOCK / name for name in ("approach_test.c", "stm32h7xx_hal.h", "usbd_cdc_if.h")]
    inputs += [HERE / "mock_motor.c", Path(__file__).resolve()]
    hashes = {p.relative_to(FW.parent).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in inputs}
    tests = []
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "mock_motor.exe"
        subprocess.run(["gcc", "-std=c11", "-O2", "-DXTALK_TEST", "-DPA4_TEST",
                        "-I", MOCK, "-I", CORE / "Inc", "-I", CORE / "Src",
                        HERE / "mock_motor.c", *c_files, "-lm", "-o", exe],
                       check=True, timeout=40, cwd=tmp)
        for name in CASES:
            for direction in (1, -1):
                result = subprocess.run([exe, name, f"{direction:+d}"], cwd=tmp,
                                        capture_output=True, text=True, timeout=8)
                if result.returncode:
                    raise RuntimeError((name, direction, result.returncode, result.stdout, result.stderr))
                row = json.loads(result.stdout)
                if (row["case"], row["direction"]) != (name, direction):
                    raise RuntimeError("fixture output mismatch")
                row["uninterrupted_holds_us"] = [v or None for v in row["uninterrupted_holds_us"]]
                tests.append(row)
    output = dict(simulation_only=True, passed=len(tests), hold_request_us=15000,
                  telemetry_hz=97, source_sha256=hashes, tests=tests, notes=[
        "In-memory mock ADC, GPIO, clock and USB. No hardware operations or physical motion measured.",
        "Counts are signed half-steps from a fresh mock start. Final state 0 is idle.",
        "USB link loss and DTR close are injected between engine polls. Final telemetry is freshly requested after reconnect.",
        "Hold times use mock polling timestamps. Null means interrupted or never commanded.",
        "busy-reverse checks that the early inverse command is rejected before a later explicit return.",
        "tx-stall blocks simulated USB transmission, then resumes it after the full half-step."
    ])
    (HERE / "mock_motor.json").write_text(json.dumps(output, indent=2)+"\n", encoding="utf-8")
    return output


if __name__ == "__main__":
    report = run()
    print("Passed", report["passed"], "in-memory cases")
    for case in report["tests"]:
        print(case["case"], case["direction"], case["uninterrupted_holds_us"],
              "count", case["final_count"], "state", case["final_state"])
