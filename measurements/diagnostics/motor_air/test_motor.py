"""Exercises host logic with an in-memory transport exclusively."""
import unittest
from unittest.mock import patch
from motor_test import Trial,Cmd,Evt,N,struct,build_frame,PLAN

class Mock:
    is_open=True
    def __init__(self,problem=''):
        self.problem=problem;self.q=bytearray();self.count=N;self.evt=0;self.ms=6367000
        self.busy=0;self.steps=[];self.stopped=False;self.off=False
    def write(self,b):
        s=b[4];op,p=PLAN[s]
        if b!=build_frame(op,s,p):raise IOError('bad packet')
        if op==Cmd.PING:
            self.q.extend(build_frame(Evt.PONG,s,struct.pack('<BBBI',1,9,2,self.ms)))
        else:
            if op==Cmd.MOTOR_MOVE:
                move,delay=struct.unpack('<iH',p)
                if abs(move)!=1 or delay!=15000:raise ValueError('invalid step')
                self.steps.append(move)
                self.count+=move if self.problem!='extra' else 2*move
                self.busy=2
                if self.problem=='lost':return len(b)
            if op==Cmd.STOP:self.stopped=True;self.busy=0
            if s==66:self.off=True
            self.q.extend(build_frame(Evt.ACK,s,bytes([op,0])))
        return len(b)
    @property
    def in_waiting(self):return len(self.q)
    def read(self,n):
        if self.q:
            b=bytes(self.q);self.q.clear();return b
        self.ms+=10
        if self.steps and self.problem=='timing':self.ms+=50
        state=int(self.busy>0 or self.problem=='not_idle')
        if self.busy:self.busy-=1
        code=31000 if self.steps and self.problem=='over' else 32768
        if self.steps and self.problem=='rail':code=0
        z=40001 if self.steps and self.problem=='dac' else 40000
        pay=struct.pack('<I5HBiBBBI',self.ms,30768,30773,z,32440,code,25,self.count,state,0,0,code<<16)
        b=build_frame(Evt.TELEMETRY,self.evt,pay);self.evt=(self.evt+1)%256
        if self.steps and self.problem=='crc':b=b[:-1]+bytes([b[-1]^1])
        return b
class Check(unittest.TestCase):
    @patch('motor_test.time.sleep',return_value=None)
    def test_valid(self,_):
        m=Mock();r=Trial(m)
        r.run(6366298);r.close_stream(False)
        self.assertEqual(m.steps,[1,-1]);self.assertEqual(r.last.stepper_pos,N)
        self.assertTrue(r.off and m.off and not m.stopped)
        self.assertEqual([i['active_frames'] for i in r.moves],[0,2,2])
        self.assertRaises(ValueError,r.send,64)
    @patch('motor_test.time.sleep',return_value=None)
    def test_faults(self,_):
        for key in ('not_idle','lost','extra','over','rail','timing','dac','crc'):
            with self.subTest(key=key):
                m=Mock(key);r=Trial(m)
                with self.assertRaises((RuntimeError,ValueError,IOError)):
                    try:r.run(6366298)
                    finally:r.close_stream(True)
                self.assertEqual(m.steps,[] if key=='not_idle' else [1])
                self.assertEqual(m.stopped,key!='not_idle')
                self.assertTrue(m.off)
    def test_no_unverified_return(self):
        r=Trial(Mock())
        for key in (63,64,65,66):self.assertRaises(ValueError,r.send,key)

if __name__=='__main__':unittest.main()
