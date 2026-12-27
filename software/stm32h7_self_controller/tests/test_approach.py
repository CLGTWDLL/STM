"""Compile the actual H2 engine, USB parser and stepper driver against in-memory peripherals."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest


class ApproachTests(unittest.TestCase):
    def test_unified_firmware(self):
        cases = (
            "calibration default-feed "
            "xyz xyz-queue bounds offset noisy bimodal strong-noise search-noise isolated burst "
            "tail tail-recover tail-trip base-trip base-target single fine spike confirm-noise "
            "flip stable adc budget budget-fault negative positive stop usb hold-trip pid-trips "
            "scan lost monitor pixel iv-clean pixel-bad pid-clean pid-impulse "
            "cfg-validation cfg-relaxed-offset cfg-relaxed-run cfg-relaxed-flip cfg-relaxed-range "
            "cfg-relaxed-adc cfg-relaxed-trip cfg-relaxed-pid cfg-relaxed-rails "
            "z-neg-approach z-neg-pid dac-alert"
        )
        root = Path(__file__).resolve().parent
        core = root.parent / "Core"
        mock = root / "approach"
        sources = [
            "crosstalk", "drv_ad5761", "drv_adc", "drv_ads8685", "drv_stepper",
            "pa4_saw", "proto_usb", "stm_engine",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "approach_test.exe"
            subprocess.run(
                [
                    os.environ.get("CC", "cc"), "-std=c11", "-O2", "-DXTALK_TEST", "-DPA4_TEST",
                    "-I", mock, "-I", core / "Inc", "-I", core / "Src",
                    mock / "approach_test.c", *(core / "Src" / (s + ".c") for s in sources),
                    "-lm", "-o", binary,
                ],
                check=True,
                timeout=60,
            )
            for case in cases.split():
                with self.subTest(case=case):
                    subprocess.run([binary, case], check=True, timeout=10)
                    print(case, "OK", flush=True)


if __name__ == "__main__":
    unittest.main()
