"""One unloaded motor counter round trip, explicitly tied to a single, cleared bench.
No PID, jog, approach, motor zero, bias or piezo commands. No command retries.
An ACK is not motion feedback. Counts do not imply physical displacement.
"""
from datetime import datetime
import json,time,struct,csv,hashlib,sys
import serial
from serial.tools import list_ports
from baseline import ROOT,observe
from core.protocol import (Cmd,Evt,PongInfo,TelemetrySample,FrameDecoder,build_frame,
    payload_stream,payload_stream_off,payload_motor_move)
from core.converter import HardwareConverter

SERIAL='334634513333'
REF=ROOT/'runs'/'fixed_20261228_233002_000124'/'session.json'
OUT=ROOT/'runs'/'pair_20261228'
DAC=(30768,30773,40000,32440)
N=24817
DELAY=15000
RATE=97
THRESHOLD=2.0
CV=HardwareConverter(100.,True,0.)
PLAN={
    61:(Cmd.PING,b''),62:(Cmd.SET_STREAM,payload_stream(True,RATE)),
    63:(Cmd.MOTOR_MOVE,payload_motor_move(1,DELAY)),
    64:(Cmd.MOTOR_MOVE,payload_motor_move(-1,DELAY)),
    65:(Cmd.STOP,b''),66:(Cmd.SET_STREAM,payload_stream_off())
}
class Trial:
    def __init__(self,port):
        self.port=port;self.start=time.monotonic()
        self.decoder=FrameDecoder();self.rx=bytearray()
        self.rows=[];self.sent=[];self.ack=[];self.pending=None
        self.confirmed=None;self.last=None;self.evt=None;self.issued=False
        self.last_time=0;self.off=False;self.moves=[]
    def clock(self):return round(time.monotonic()-self.start,6)
    def send(self,k):
        op,p=PLAN[k]
        history=[r[1] for r in self.sent]
        if k in history:raise ValueError('no retries')
        if k in (61,62,63,64) and (history!=list(range(61,k)) or self.pending):raise ValueError('sequence')
        if k==65 and not self.issued:raise ValueError('no owned motor action')
        if k==66 and 62 not in history:raise ValueError('no owned stream')
        if k in (63,64):
            sign=1 if k==63 else -1
            prior=N if k==63 else N+1
            if op!=Cmd.MOTOR_MOVE or int(op)!=32 or p!=struct.pack('<iH',sign,15000):raise ValueError('not one half step')
            if self.confirmed!=prior or self.clock()-self.last_time>.035 or self.last is None or self.last.stepper_pos!=prior or self.last.state!=0:raise RuntimeError('no recent idle confirmation')
            self.issued=True;self.confirmed=None
        packet=build_frame(op,k,p)
        self.sent.append([self.clock(),k,op.name,packet.hex()]);self.pending=k
        if self.port.write(packet)!=len(packet):raise IOError('incomplete write')
    def read(self):
        data=self.port.read(max(1,min(2048,self.port.in_waiting)))
        self.rx.extend(data)
        out=self.decoder.feed(data)
        if self.decoder.crc_errors:raise IOError('CRC')
        return out
    def status(self,op,seq,pay):
        if op!=Evt.ACK or seq!=self.pending or pay!=bytes([PLAN[seq][0],0]):raise IOError(f'bad ACK {seq} {pay.hex()}')
        self.pending=None
        self.ack.append([self.clock(),seq,PLAN[seq][0].name])
        if seq==66:self.off=True
    def sample(self,seq,pay,phase):
        t=TelemetrySample.parse(pay)
        r=CV.adc_code_to_current_na(t.raw,t.range_idx)
        m=CV.adc_code_to_current_na(t.measured_code,t.range_idx)
        now=self.clock()
        self.rows.append([now,t.ms,seq,phase,int(self.pending is None),*t.dac,t.stepper_pos,t.state,t.flags,t.raw,t.measured_code,r,m])
        if self.evt is not None and seq!=(self.evt+1)%256:raise RuntimeError('sequence gap')
        if self.last and not 0<t.ms-self.last.ms<=35:raise RuntimeError('stale telemetry')
        if not t.valid or t.flags!=25 or t.q16 is None or t.dac!=DAC or t.state not in (0,1) or t.wave_mode:raise RuntimeError('ADC, output, or state changed')
        if not max(abs(r),abs(m))<THRESHOLD:raise RuntimeError('2 nA monitor stop')
        self.last=t;self.last_time=now;self.evt=seq
        return t
    def wait_for_idle(self,phase,previous,target,count):
        start=self.clock();stable=0;reached=False;first_ms=None;idle_ms=None;motor_frames=0
        while stable<count:
            now=self.clock()
            if now-start>count/RATE+1. or now>17 or (self.last is not None and now-self.last_time>.12):raise TimeoutError(phase)
            if phase!='before' and idle_ms is None and now-start>.15:raise TimeoutError('missing completion')
            for op,seq,p in self.read():
                if op==Evt.ACK:self.status(op,seq,p);continue
                if op!=Evt.TELEMETRY:raise IOError('unexpected event')
                t=self.sample(seq,p,phase)
                if self.pending:
                    if t.stepper_pos!=previous or t.state:raise ValueError('motion before ACK')
                    continue
                if t.stepper_pos==target:
                    reached=True
                    if first_ms is None:first_ms=t.ms
                elif t.stepper_pos!=previous or reached or self.clock()-start>.055:
                    raise ValueError('unexpected step count')
                if phase=='before' and t.state!=0:raise RuntimeError('not idle before test')
                if t.state==1:
                    if idle_ms is not None or phase=='before':raise RuntimeError('unexpected motor motion')
                    motor_frames+=1
                if reached and t.state==0:
                    if idle_ms is None:idle_ms=t.ms
                    stable+=1
        if not reached or self.pending is not None or self.last.stepper_pos!=target or self.last.state!=0:raise RuntimeError('idle not verified')
        if max(abs(v[14]) for v in self.rows[-count:])>=.5:raise RuntimeError('at-rest excursion; halt')
        self.confirmed=target
        self.moves.append(dict(phase=phase,count=target,first_ms=first_ms,idle_ms=idle_ms,active_frames=motor_frames,idle_frames=stable))
    def run(self,ref_ms):
        time.sleep(.12)
        if self.port.in_waiting:raise RuntimeError('active communication')
        self.send(61)
        while self.pending:
            if self.clock()>1.3:raise TimeoutError('ping')
            for op,s,pay in self.read():
                if op!=Evt.PONG or s!=61:raise IOError('unexpected ping response')
                pong=PongInfo.parse(pay)
                if (pong.major,pong.minor,pong.pinout)!=(1,9,2) or not ref_ms<pong.uptime_ms<ref_ms+600000:raise RuntimeError('wrong firmware or boot session')
                self.pending=None;self.ack.append([self.clock(),61,'PONG',pong.version_text,pong.uptime_ms])
        self.send(62)
        self.wait_for_idle('before',N,N,291)
        self.send(63)
        self.wait_for_idle('plus',N,N+1,291)
        self.send(64)
        self.wait_for_idle('return',N+1,N,291)
    def close_stream(self,failed):
        if not any(h[1]==62 for h in self.sent) or not self.port.is_open:return
        # STOP only cancels ongoing drive; never automatically issue a relative
        # movement after an ambiguous ACK, fault, lost link or interruption.
        if failed and self.issued:
            try:self.send(65)
            finally:self.send(66)
        else:self.send(66)
        deadline=self.clock()+.45
        while not self.off and self.clock()<deadline:
            for op,seq,p in self.read():
                if failed and op==Evt.ACK and seq!=66:continue
                if op==Evt.ACK:self.status(op,seq,p)
                elif op==Evt.TELEMETRY and not failed:
                    t=self.sample(seq,p,'closing')
                    if t.stepper_pos!=N or t.state:raise RuntimeError('unexpected final state')
                elif not failed:raise IOError('unexpected final packet')
        if not self.off:raise TimeoutError('stream off')
    def save(self,meta):
        (OUT/'rx.bin').write_bytes(self.rx)
        with (OUT/'telemetry.csv').open('w',newline='') as f:
            w=csv.writer(f);w.writerow('host_s ms seq phase acked x y z bias counter state flags raw measured_code raw_nA filtered_nA'.split())
            w.writerows(self.rows)
        meta.update(end=datetime.now().astimezone().isoformat(),tx=self.sent,ack=self.ack,
            phases=self.moves,frames=len(self.rows),crc_errors=self.decoder.crc_errors,
            stream_off=self.off,first=self.rows[:1],last=self.rows[-1:],
            hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [OUT/'rx.bin',OUT/'telemetry.csv']})
        (OUT/'session.json').write_text(json.dumps(meta,indent=2),'utf8')
        print(meta['result'],self.moves,self.rows[-1:],self.off,flush=True)

def main():
    prev=json.loads(REF.read_text('utf8'))
    age=(datetime.now().astimezone()-datetime.fromisoformat(prev['end'])).total_seconds()
    if not 0<age<600 or prev['serial']!=SERIAL or prev['result']!='recorded' or not prev['off_ack']:raise RuntimeError('bench session expired')
    ports=[p for p in list_ports.comports() if (p.vid,p.pid)==(0x0483,0x5740)]
    if len(ports)!=1 or (ports[0].device,ports[0].serial_number)!=('COM4',SERIAL):raise RuntimeError('wrong controller')
    cfg=json.loads((observe.APP/'config.json').read_text('utf8'))['settings']
    if (cfg['preamp_mohm'],cfg['use_h2_cal'],cfg['current_offset_na'])!=(100.,True,0.):raise ValueError('conversion settings changed')
    OUT.mkdir(parents=True,exist_ok=False)
    m=dict(start=datetime.now().astimezone().isoformat(),result='incomplete',port='COM4',serial=SERIAL,
           delay_us=DELAY,rate=RATE,limit_na=THRESHOLD,confirmed_setup='sample removed, clearance on both sides',
           limitation='motor command count only; no physical encoder or travel-switch telemetry')
    (OUT/'session.json').write_text(json.dumps(m,indent=2),'utf8')
    with serial.Serial('COM4',115200,timeout=.007,write_timeout=.12) as port:
        job=Trial(port);failed=True
        try:
            try:
                job.run(prev['last'][1]);failed=False
            finally:job.close_stream(failed)
            if not job.off or job.confirmed!=N:raise RuntimeError('incomplete')
            m['result']='counter_restored'
        except BaseException as ex:
            m['error']=repr(ex);raise
        finally:job.save(m)

if __name__=='__main__':
    if sys.argv[1:]==['--cleared-once']:main()
    else:print('Inactive. One-off unloaded bench fixture, not an approach script.')
