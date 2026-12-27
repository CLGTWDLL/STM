"""Unit and headless PySide6 integration tests for OpenSTM-H7 (Dimsmary 3-tier layout)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from core.converter import DAC_MID, HardwareConverter
from core.protocol import (
    Cmd,
    DacChannel,
    FrameDecoder,
    PongInfo,
    TelemetrySample,
    build_frame,
    payload_approach,
    payload_iv,
    payload_pid,
    payload_scan,
)
from main import MainWindow


def _pump(ms: int = 120) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class TestConverterAndProtocol(unittest.TestCase):
    def test_dac_and_bias_inversion(self) -> None:
        self.assertEqual(HardwareConverter.dac_volts_to_code(0.0), DAC_MID)
        self.assertAlmostEqual(HardwareConverter.dac_code_to_volts(DAC_MID), 0.0, places=6)
        bias_code = HardwareConverter.sample_bias_mv_to_dac_code(100.0)
        self.assertLess(bias_code, DAC_MID)
        self.assertAlmostEqual(HardwareConverter.dac_code_to_sample_bias_mv(bias_code), 100.0, delta=0.2)

    def test_rail_check(self) -> None:
        HardwareConverter.check_rails(32768, 32768, 32768)
        HardwareConverter.check_rails(40000, 40000, 40000)
        with self.assertRaises(ValueError):
            HardwareConverter.check_rails(65535, 32768, 65535)

    def test_frame_roundtrip_and_crc_reject(self) -> None:
        raw = build_frame(Cmd.PING, 7, b"")
        dec = FrameDecoder()
        self.assertEqual(dec.feed(b"\x00\xff" + raw[:4]), [])
        self.assertEqual(dec.feed(raw[4:]), [(Cmd.PING, 7, b"")])
        bad = bytearray(raw)
        bad[-1] ^= 0x01
        self.assertEqual(dec.feed(bytes(bad)), [])
        self.assertEqual(dec.crc_errors, 1)

    def test_payload_lengths_match_h7_firmware(self) -> None:
        self.assertEqual(len(payload_approach(33408, 1, 16, 10.0, 50.0, 0.0, 1, 15, 3000)), 25)
        self.assertEqual(len(payload_pid(10.0, 50.0, 0.0, 33408, True, 3000)), 17)
        self.assertEqual(len(payload_pid(0.0, 0.0, 0.0, 0, False)), 15)
        self.assertEqual(len(payload_scan(30000, 34000, 32, 30000, 34000, 32, 4)), 14)
        self.assertEqual(len(payload_iv(31000, 34000, 64, 4)), 8)

    def test_pong_lab_detection(self) -> None:
        self.assertFalse(PongInfo(1, 7, 2, 1000).is_lab)
        self.assertEqual(PongInfo(1, 7, 2, 1000).z_limits, (10000, 50000))
        self.assertTrue(PongInfo(1, 8, 2, 1000).is_lab)
        self.assertEqual(PongInfo(1, 8, 2, 1000).z_limits, (0, 65535))


class TestDimsmaryWorkflowGui(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_full_mock_workflow_and_theme_switch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            win = MainWindow(config_path=Path(td) / "config.json")
            try:
                # 1. Connect mock & verify auto-sync in ManualPanel
                win._toggle_mock()
                _pump(150)
                self.assertTrue(win.device.is_connected)
                self.assertIsInstance(win.device.last_sample, TelemetrySample)
                self.assertTrue(win.manual_panel._synced_once)

                # 2. Quick ADC self-test
                win._quick_adc_test()
                _pump(100)
                self.assertTrue(win.device.adc_tested_ok)

                # 3. Apply sample bias & verify coalesced instant DAC write
                win.approach_dock._apply_bias()
                _pump(80)
                self.assertLess(win.device.last_sample.dac[3], DAC_MID)
                win.manual_panel._rows[DacChannel.Z].chk_instant.setChecked(True)
                for z in (33000, 33500, 34000, 34500):
                    win.manual_panel._rows[DacChannel.Z].slider.setValue(z)
                _pump(120)
                self.assertEqual(win.device.last_sample.dac[2], 34500)

                # 4. Native I-V scan (with bipolar toggle)
                win.curve_panel.spin_iv_end.setValue(250.0)
                win.curve_panel.chk_iv_bipolar.setChecked(True)
                self.assertAlmostEqual(win.curve_panel.spin_iv_start.value(), -250.0)
                win.curve_panel.spin_iv_step.setValue(256)
                win.curve_panel._start_iv()
                _pump(150)
                self.assertGreater(len(win.curve_panel._iv_bias_mv), 4)

                # 5. Z-confirmed I-Z scan
                win.curve_panel.spin_iz_start.setValue(30000)
                win.curve_panel.spin_iz_end.setValue(34000)
                win.curve_panel.spin_iz_step.setValue(1000)
                win.curve_panel.spin_iz_dwell.setValue(25)
                win.curve_panel._toggle_iz()
                _pump(500)
                self.assertFalse(win.curve_panel._iz_running)
                self.assertGreaterEqual(len(win.curve_panel._iz_z), 4)

                # 6. Dedicated Line Scan (dual Z + Current)
                win.line_panel.spin_pts.setValue(16)
                win.line_panel._start_line()
                _pump(220)
                self.assertEqual(len(win.line_panel._line_i), 16)
                self.assertEqual(len(win.line_panel._line_z), 16)

                # 7. Progressive 2D Image Scan (8x8)
                updates = []
                win.device.scan_updated.connect(lambda tx: updates.append(len(tx.adc)))
                win.scan_panel.spin_nx.setValue(8)
                win.scan_panel.spin_ny.setValue(8)
                win.scan_panel._start_2d_scan()
                _pump(250)
                self.assertGreaterEqual(len(updates), 1)
                self.assertEqual(win.scan_panel._z_mat.shape, (8, 8))

                # 8. Approach dock -> PID lock -> Emergency STOP
                win.approach_dock._toggle_approach()
                _pump(700)
                self.assertEqual(win.device.last_sample.state, 4)
                self.assertTrue(win.approach_dock._is_pid_on)
                win.device.emergency_stop()
                _pump(120)
                self.assertEqual(win.device.last_sample.state, 0)

                # 9. Theme toggle & config save
                win._toggle_theme()
                self.assertTrue(win.dark_mode)
                win.close()
                self.assertTrue((Path(td) / "config.json").exists())
            finally:
                win.device.disconnect_device()


if __name__ == "__main__":
    unittest.main()
