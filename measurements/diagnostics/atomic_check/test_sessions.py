"""Offline checks only. No serial objects are opened; inputs are saved real packets."""
import unittest
from dataclasses import replace
import struct,json
from pathlib import Path
from stationary import Raster,validate,allowed,PROFILES,Cmd,Evt,DAC,TelemetrySample
from bias_check import sweeps
from replay import decode,replay
from screen import DATA,check
HERE=Path(__file__).resolve().parent
RUNS=HERE/'runs'

class TestSession(unittest.TestCase):
    def setUp(self):
        self.rx=(RUNS/'stationary_20261228_230329_283266'/'rx.bin').read_bytes()
        self.packets=list(decode(self.rx,dict(rx_frames=0,crc_errors=0)))
    def test_no_motion_controls(self):
        for key in PROFILES:
            ops=allowed(key)
            self.assertEqual({op for op,p in ops.values()},{Cmd.PING,Cmd.SET_STREAM,Cmd.SCAN_START,Cmd.STOP})
            x0,x1,nx,y0,y1,ny,n=struct.unpack('<7H',ops[73][1])
            self.assertEqual((x0,x1,y0,y1),(DAC[0],DAC[0],DAC[1],DAC[1]))
            self.assertEqual((nx,ny,n),PROFILES[key])
        for k in ['pilot','response']:
            for a,b in sweeps(k):
                self.assertTrue(min(a,b)==32440 and max(a,b)<=32768)
        with self.assertRaises(ValueError):sweeps('unlisted')
    def test_fixed_order_and_z(self):
        packets=[p for op,seq,p in self.packets if op==Evt.SCAN_LINE]
        r=Raster(24,128)
        for p in packets:r.push(p)
        self.assertEqual(r.i,3072);self.assertTrue(r.done)
        for i in [1,-1,2]:
            with self.assertRaises(ValueError):Raster(24,128).push(packets[i])
        other=bytearray(packets[0]);other[6]^=1
        with self.assertRaises(RuntimeError):Raster(24,128).push(other)
    def test_refuse_changed_position_or_fault(self):
        t=next(TelemetrySample.parse(p) for op,seq,p in self.packets if op==Evt.TELEMETRY)
        validate(t)
        for k in ({'state':7},{'state':4},{'raw':0},{'raw':65535},{'q16':None},{'wave_mode':2},
                  {'stepper_pos':t.stepper_pos-1},{'flags':t.flags|128},{'dac':(*t.dac[:2],39999,t.dac[3])}):
            with self.assertRaises(RuntimeError):validate(replace(t,**k))
    def test_raw_truncation_and_crc(self):
        altered=bytearray(self.rx);altered[11]^=1
        for p in [altered,self.rx[:-1]]:
            with self.assertRaises(ValueError):list(decode(p,dict(rx_frames=0,crc_errors=0)))
    def test_controls_replay(self):
        for folder in sorted(RUNS.glob('*_20261228_*')):
            with self.subTest(run=folder.name):
                result=replay(folder)
                self.assertTrue(result['ok'],result['errors'])
    def test_negative_on_logged_controls(self):
        results=[check(DATA/('scan_20261228_'+k)) for k in ['222624','222732','224846','225225']]
        self.assertEqual([r['unique_pairs'] for r in results],[676,121,36,36])
        for r in results:
            for key in ('nominal_screen','dwell_model_removed_screen','row_median_removed_screen','z_command_screen'):
                self.assertFalse(r[key]['candidate'])
if __name__=='__main__':unittest.main()
