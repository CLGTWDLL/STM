"""Mock serial only. Test host control of this one unloaded commissioning session."""
import unittest,struct
from unittest.mock import patch
from air_test import *

class Fake:
    def __init__(self,issue=''):
        self.issue=issue;self.z=40000;self.ms=6015000;self.event=0;self.queue=bytearray()
        self.outputs=[];self.is_open=True;self.stopped=False
    def write(self,b):
        self.assert_frame(b)
        op,seq=b[3:5];p=b[5:-2]
        if op==Cmd.PING:
            self.queue.extend(build_frame(Evt.PONG,seq,struct.pack('<BBBI',1,9,2,self.ms)))
            return len(b)
        if op==Cmd.DAC_SET_ONE:
            ch,z=struct.unpack('<BH',p)
            if ch!=2 or not (39999<=z<=40001) or abs(z-self.z)>1:raise ValueError('bad target')
            self.z=z;self.outputs.append(z)
        if op==Cmd.SET_STREAM and p[0]==0:self.stopped=True
        if op==Cmd.DAC_SET_ONE and self.issue=='no-ack' and self.z!=40000:return len(b)
        self.queue.extend(build_frame(Evt.ACK,seq,bytes([op,0])))
        return len(b)
    @staticmethod
    def assert_frame(b):
        if b!=build_frame(b[3],b[4],b[5:-2]):raise ValueError('bad frame')
    @property
    def in_waiting(self):return len(self.queue)
    def read(self,n):
        if self.queue:
            b=bytes(self.queue);self.queue.clear();return b
        self.ms+=10; self.event=(self.event+1)%256
        hot=self.z!=40000 and self.issue=='trip'
        z=40000 if self.issue=='stale' else self.z
        code=31000 if hot else 32768
        p=struct.pack('<I5HBiBBBI',self.ms,30768,30773,z,32440,code,25,24817,0,0,0,code<<16)
        return build_frame(Evt.TELEMETRY,self.event,p)

class AirTests(unittest.TestCase):
    @patch('air_test.time.sleep',return_value=None)
    def test_profiles(self,_):
        for name in ('first','paired'):
            port=Fake();r=Recorder(port,name,6010000)
            try:r.session()
            finally:r.finish()
            self.assertTrue(r.off and port.stopped)
            self.assertEqual(port.outputs,[c for s in STEPS[name] for c in [Z0+s,Z0]])
            self.assertEqual(r.pos,Z0)
    @patch('air_test.time.sleep',return_value=None)
    def test_no_next_trial_after_fault(self,_):
        for mode in ('trip','stale','no-ack'):
            port=Fake(mode);r=Recorder(port,'paired',6010000)
            with self.assertRaises((ValueError,TimeoutError)):
                try:r.session()
                finally:r.finish()
            self.assertEqual(port.outputs,[39999,40000])
            self.assertEqual(port.z,40000)
            self.assertTrue(port.stopped)
    def test_restrictions(self):
        for z in (0,39998,40002,65535):
            with self.assertRaises(ValueError):code_payload(z)
        r=Recorder(Fake(),'first',6010000)
        for cmd,p in [(Cmd.MOTOR_MOVE,b'\x00'*6),(Cmd.RESET,b''),(Cmd.DAC_SET_ONE,code_payload(40001)),(Cmd.DAC_SET_ONE,b'\x00\x40\x9c')]:
            with self.assertRaises(ValueError):r.tx_one(cmd,p)
    @patch('air_test.time.sleep',return_value=None)
    def test_deliberate_stop(self,_):
        port=Fake();r=Recorder(port,'abort_demo',6010000)
        with self.assertRaises(RequestedTestStop):
            try:r.session()
            finally:r.finish()
        self.assertTrue(r.off and port.stopped and not r.owns_offset)
        self.assertEqual(port.outputs,[40001,40000])
        self.assertEqual(sum(row[3]=='recovery' for row in r.logs),12)
        self.assertEqual(r.last.dac,INIT)
if __name__=='__main__':unittest.main()
