"""One-session H2 bench commissioning with the sample physically removed.

No approach, motor, PID, amplitude or endpoint options. Only a one-count
Z offset from the known initial state, then origin. Limited to the recorded
unloaded session on Dec 28. No device actions on import or by default.
This is not an interlock. A host, power or USB failure can strand a DAC code.
"""
from pathlib import Path
from datetime import datetime
import argparse, time, struct, csv, json, hashlib
import serial
from serial.tools import list_ports
from idle import BASE,observe
from core.protocol import Cmd,Evt,DacChannel,FrameDecoder,build_frame,TelemetrySample,PongInfo,payload_dac_one,payload_stream,payload_stream_off
from core.converter import HardwareConverter
DEVICE='334634513333'
INIT=(30768,30773,40000,32440)
MOTOR=24817
Z0=INIT[2]
RATE=97
LIMIT_NA=2.0
REF=BASE/'runs'/'fixed_20261228_232404_849460'/'session.json'
STEPS={'first':(1,), 'paired':(-1,1,1,-1,1,-1,-1,1), 'abort_demo':(1,)}
class RequestedTestStop(Exception):
    """Software test event only, no alteration of ADC data."""
CV=HardwareConverter(100,True,0)
def code_payload(z):
    if z not in (Z0-1,Z0,Z0+1) or int(DacChannel.Z)!=2:raise ValueError('outside fixture')
    p=payload_dac_one(DacChannel.Z,z)
    if struct.unpack('<BH',p)!=(2,z):raise ValueError('payload mismatch')
    return p

def validate(t,z):
    if not t.valid or t.wave_mode or t.state!=0 or t.q16 is None or t.flags!=25:
        raise ValueError('invalid ADC, range, or state')
    if t.dac!=(INIT[0],INIT[1],z,INIT[3]) or t.stepper_pos!=MOTOR:
        raise ValueError(f'unexpected actuator state {t.dac}, {t.stepper_pos}')
    r,m=(CV.adc_code_to_current_na(code,3) for code in (t.raw,t.measured_code))
    if not max(abs(r),abs(m))<LIMIT_NA:raise ValueError(f'2 nA stop: {r} {m}')
    return r,m

class Recorder:
    def __init__(self,port,profile,origin_ms):
        self.port=port;self.origin_ms=origin_ms;self.dc=FrameDecoder()
        self.t0=time.monotonic()
        self.data=bytearray();self.logs=[];self.tx=[];self.ack=[];self.pulses=[]
        self.seq=30;self.last=None;self.control=False;self.stream=False
        self.pos=Z0;self.awaiting=None;self.owns_offset=False
        self.profile=profile;self.remaining=list(STEPS[profile]);self.last_event=None
        self.off=False;self.last_good=0;self.epoch_ok=True
    def clock(self):return round(time.monotonic()-self.t0,6)
    def tx_one(self,cmd,p=b''):
        if cmd==Cmd.DAC_SET_ONE:
            if p not in (code_payload(39999),code_payload(40000),code_payload(40001)):raise ValueError('Z scope')
            z=struct.unpack('<BH',p)[1]
            if z==Z0:
                if not self.owns_offset or not self.epoch_ok:raise ValueError('unexpected restore')
            else:
                if (not self.control or self.owns_offset or self.pos!=Z0 or not self.remaining or self.awaiting or
                    z!=Z0+self.remaining[0] or self.last is None or self.last.dac!=INIT or self.clock()-self.last_good>.035):
                    raise ValueError('not ready for an offset')
                validate(self.last,Z0)
                self.remaining.pop(0);self.owns_offset=True
        elif (cmd,p) not in [(Cmd.PING,b''),(Cmd.SET_STREAM,payload_stream(True,RATE)),(Cmd.SET_STREAM,payload_stream_off())]:
            raise ValueError('unsupported command')
        self.seq+=1
        frame=build_frame(cmd,self.seq,p)
        self.tx.append([self.clock(),self.seq,cmd.name,frame.hex()])
        self.awaiting=(cmd,self.seq,p)
        if self.port.write(frame)!=len(frame):raise IOError('short USB write')
    def read(self):
        b=self.port.read(max(1,min(2048,self.port.in_waiting)))
        self.data.extend(b);events=self.dc.feed(b)
        if self.dc.crc_errors:raise IOError('CRC')
        return events
    def process(self,phase):
        for op,seq,pay in self.read():
            if op==Evt.ACK:
                if not self.awaiting:raise IOError('unsolicited ACK')
                cmd,s,p=self.awaiting
                if seq!=s or pay!=bytes([cmd,0]):raise IOError(f'ACK error {seq}: {pay.hex()}')
                self.ack.append([self.clock(),s,cmd.name]);self.awaiting=None
                if cmd==Cmd.DAC_SET_ONE:self.pos=struct.unpack('<BH',p)[1]
                if cmd==Cmd.SET_STREAM and p==payload_stream_off():self.off=True
                continue
            if op!=Evt.TELEMETRY:raise IOError(f'event {op} {seq} {pay.hex()}')
            t=TelemetrySample.parse(pay)
            if self.last and t.ms<=self.last.ms:
                self.epoch_ok=False;raise ValueError('board timestamp reset')
            if t.dac[:2]!=INIT[:2] or t.dac[3]!=INIT[3] or t.stepper_pos!=MOTOR or t.state not in (0,7):
                self.epoch_ok=False;raise ValueError('other outputs or operation changed')
            if self.last and t.ms-self.last.ms>40:raise ValueError('telemetry time gap')
            if self.last_event is not None and seq!=(self.last_event+1)%256:raise IOError('telemetry sequence gap')
            self.last_event=seq
            r,m=validate(t,self.pos)
            self.last=t;self.last_event=seq;self.last_good=self.clock()
            self.logs.append([self.last_good,t.ms,seq,phase,int(self.awaiting is None),*t.dac,t.stepper_pos,t.state,t.flags,t.raw,t.measured_code,r,m])
    def hold(self,phase,n,timeout):
        deadline=self.clock()+timeout;count=0
        while count<n:
            if self.clock()>deadline:raise TimeoutError(phase)
            before=len(self.logs);self.process(phase)
            count+=sum(row[4] for row in self.logs[before:])
        if self.awaiting:raise IOError('missing ACK')
        if self.last is None or self.last.dac[2]!=self.pos:raise IOError('missing confirmation')
    def session(self):
        time.sleep(.10)
        if self.port.in_waiting:raise IOError('unsolicited traffic')
        self.tx_one(Cmd.PING);deadline=self.clock()+1.1
        while self.awaiting:
            if self.clock()>deadline:raise TimeoutError('PONG')
            for op,seq,p in self.read():
                if op!=Evt.PONG or seq!=self.seq:raise IOError('unexpected during PING')
                h=PongInfo.parse(p)
                if (h.major,h.minor,h.pinout)!=(1,9,2) or not self.origin_ms<h.uptime_ms<self.origin_ms+900000:
                    raise ValueError('version or boot epoch changed')
                self.ack.append([self.clock(),seq,'PONG',h.version_text,h.uptime_ms]);self.awaiting=None
        self.stream=True
        self.tx_one(Cmd.SET_STREAM,payload_stream(True,RATE))
        self.hold('idle',145,2.1)
        if max(abs(v[14]) for v in self.logs)>.5:raise RuntimeError('noisy idle control, cancel')
        self.control=True
        for k,offset in enumerate(STEPS[self.profile]):
            if self.clock()>12:raise TimeoutError('bench test budget')
            self.tx_one(Cmd.DAC_SET_ONE,code_payload(Z0+offset));at=self.tx[-1][0]
            if self.profile=='abort_demo':
                self.hold(f'trial_{k}',4,.16)
                raise RequestedTestStop('Bench validation: controlled early stop via exception handler')
            self.hold(f'trial_{k}',12,.24)
            elapsed=round(self.clock()-at,6)
            self.tx_one(Cmd.DAC_SET_ONE,code_payload(Z0))
            self.hold(f'origin_{k}',20,.35)
            self.owns_offset=False
            self.pulses.append(dict(index=k,offset=offset,host_dwell_s=elapsed,origin_ms=self.last.ms))
            if max(abs(v[14]) for v in self.logs[-32:])>.5:raise RuntimeError('unexpected excursion, no next trial')
        self.hold('post',97,1.5)
        self.control=False
    def finish(self):
        # A single best-effort restore only for an offset we own, and only on
        # this same open session. Never reopen the port or move after a reset.
        try:
            if self.owns_offset and self.epoch_ok and self.port.is_open:
                self.tx_one(Cmd.DAC_SET_ONE,code_payload(Z0))
                self.hold('recovery',12,.3);self.owns_offset=False
        finally:
            if self.stream and self.port.is_open:
                self.tx_one(Cmd.SET_STREAM,payload_stream_off())
                limit=self.clock()+.4
                while not self.off and self.clock()<limit:self.process('off')
                if not self.off:raise TimeoutError('missing stream-off ACK')
    def save(self,d,meta):
        (d/'rx.bin').write_bytes(self.data)
        with (d/'telemetry.csv').open('w',newline='') as f:
            w=csv.writer(f)
            w.writerow('host_s ms seq phase after_ack X Y Z bias motor state flags raw measured_code raw_nA filtered_nA'.split())
            w.writerows(self.logs)
        meta.update(end=datetime.now().astimezone().isoformat(),frames=len(self.logs),pulse_log=self.pulses,
            tx=self.tx,ack=self.ack,crc_errors=self.dc.crc_errors,stream_off=self.off,
            offset_unresolved=self.owns_offset,first=self.logs[:1],last=self.logs[-1:],
            hashes={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in [d/'rx.bin',d/'telemetry.csv']})
        (d/'session.json').write_text(json.dumps(meta,indent=2,ensure_ascii=False),'utf8')
        print(d,meta['result'],len(self.logs),self.pulses,'LAST',self.logs[-1:],'OFF',self.off,flush=True)

def run(profile):
    prev=json.loads(REF.read_text('utf8'))
    elapsed=(datetime.now().astimezone()-datetime.fromisoformat(prev['end'])).total_seconds()
    if not 0<elapsed<900 or prev['result']!='recorded' or prev['serial']!=DEVICE:raise RuntimeError('cleared bench session has expired')
    if list((BASE/'runs').glob('air_'+profile+'_*')):raise RuntimeError('one-time bench test already attempted')
    if profile in ('paired','abort_demo'):
        first=list((BASE/'runs').glob('air_first_*/session.json'))
        if len(first)!=1 or json.loads(first[0].read_text('utf8'))['result']!='verified_origin':raise RuntimeError('no completed pilot')
    if profile=='abort_demo':
        pair=list((BASE/'runs').glob('air_paired_*/session.json'))
        if len(pair)!=1 or json.loads(pair[0].read_text('utf8'))['result']!='verified_origin':raise RuntimeError('paired check incomplete')
    cfg=json.loads((observe.APP/'config.json').read_text('utf8'))['settings']
    if (cfg['preamp_mohm'],cfg['use_h2_cal'],cfg['current_offset_na'])!=(100.,True,0.):raise ValueError('calibration changed')
    ports=[p for p in list_ports.comports() if (p.vid,p.pid)==(0x0483,0x5740)]
    if len(ports)!=1 or ports[0].serial_number!=DEVICE or ports[0].device!='COM4':raise RuntimeError('controller mismatch')
    d=BASE/'runs'/datetime.now().strftime('air_'+profile+'_%Y%m%d_%H%M%S_%f')
    d.mkdir(parents=True,exist_ok=False)
    meta=dict(start=datetime.now().astimezone().isoformat(),port='COM4',serial=DEVICE,profile=profile,
        result='incomplete',reference=REF.parent.name,physical_setup='operator confirmed sample removed, no obstruction',
        limitation='command echo only; no physical position feedback',limit_nA=LIMIT_NA)
    (d/'session.json').write_text(json.dumps(meta,indent=2),'utf8')
    with serial.Serial('COM4',115200,timeout=.007,write_timeout=.12) as port:
        r=Recorder(port,profile,prev['last'][1])
        try:
            try:r.session()
            finally:r.finish()
            if not r.off or r.remaining or r.owns_offset or r.last.dac!=INIT:raise RuntimeError('completion checks')
            meta['result']='verified_origin'
        except RequestedTestStop as exc:
            if profile!='abort_demo' or not r.off or r.owns_offset or r.last.dac!=INIT or not r.epoch_ok:raise
            meta.update(result='verified_early_return',software_test_event=str(exc),actual_overcurrent=False)
        except BaseException as ex:
            meta['error']=repr(ex);raise
        finally:r.save(d,meta)

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--unloaded',choices=list(STEPS))
    args=ap.parse_args()
    if args.unloaded:run(args.unloaded)
    else:ap.print_help()
