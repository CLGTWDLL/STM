"""Zero-span ADC raster for one specific idle 2026-12-28 H2 setup.
Both endpoints fixed to the last verified coordinates. No knobs for changing
position, range, bias, feedback or motor. The scan engine re-latches identical
DAC codes. The abort checks do NOT implement a hardware current interlock.
"""
import json, csv, time, struct, hashlib, argparse
from datetime import datetime
import serial
from serial.tools import list_ports
from observe import HERE,APP,HardwareConverter,FrameDecoder,TelemetrySample,PongInfo,Cmd,Evt,build_frame,payload_stream,payload_stream_off
from core.protocol import payload_scan

DAC=(30768,30773,40000,32440)
STEPPER=24817
SERIAL='334634513333'
PROFILES={'short':(8,128,4),'normal':(24,128,4),'fast':(48,128,1),'double':(32,128,2),
          'long':(8,64,20),'mid':(12,128,8),'slow':(8,64,21)}
MAX_NA=2.0
def allowed(name):
    nx,ny,n=PROFILES[name]
    x,y,_,_=DAC
    return {71:(Cmd.PING,b''),72:(Cmd.SET_STREAM,payload_stream(True,97)),
            73:(Cmd.SCAN_START,payload_scan(x,x,nx,y,y,ny,n)),
            74:(Cmd.STOP,b''),75:(Cmd.SET_STREAM,payload_stream_off())}

class Raster:
    def __init__(self,nx,ny):
        self.nx,self.ny=nx,ny
        self.i=self.ch=0
        self.done=False
    def push(self,p):
        r,c,n,ch=struct.unpack_from('<HHBB',p)
        if self.done or len(p)!=6+2*n: raise ValueError('invalid chunk')
        if self.i==self.nx*self.ny:
            if (r,c,n,ch)!=(65535,0,0,0): raise ValueError('missing end')
            self.done=True
            return None
        rr,cc=divmod(self.i,self.ny)
        if (r,c,n,ch)!=(rr,cc,min(64,self.ny-cc),self.ch): raise ValueError('chunk ordering/length')
        vals=struct.unpack_from(f'<{n}H',p,6)
        self.ch=1-ch
        if ch==0:
            if set(vals)!={DAC[2]}: raise RuntimeError('Z changed')
            return None
        self.i+=n
        return r,c,vals

def validate(t):
    if not t.valid or t.q16 is None or t.wave_mode or t.range_idx!=3: raise RuntimeError('invalid ADC/wave/range '+t.fault_summary)
    if t.dac!=DAC or t.stepper_pos!=STEPPER: raise RuntimeError('output state changed')
    if t.state not in (0,5): raise RuntimeError('invalid controller state '+t.state_name)

def run(name):
    nx,ny,n=PROFILES[name]
    plan=allowed(name)
    ports=[p for p in list_ports.comports() if (p.vid,p.pid)==(0x0483,0x5740)]
    if len(ports)!=1 or ports[0].serial_number!=SERIAL: raise RuntimeError('unknown board')
    cfg=json.loads((APP/'config.json').read_text('utf-8'))['settings']
    if (cfg['preamp_mohm'],cfg['use_h2_cal'],cfg['current_offset_na'])!=(100.0,True,0.0): raise RuntimeError('conversion settings changed')
    converter=HardwareConverter(preamp_mohm=100.0,use_h2_cal=True,current_offset_na=0.0)
    def na(code):
        if not 0<code<65535: raise RuntimeError('ADC at rail')
        val=converter.adc_code_to_current_na(code,3)
        if not abs(val)<MAX_NA: raise RuntimeError(f'current threshold exceeded, {val:.4f} nA')
        return val
    board=ports[0]
    info=dict(start=datetime.now().astimezone().isoformat(),port=board.device,serial=SERIAL,profile=name,shape=[nx,ny],samples=n,
              fixed_codes=DAC,stepper=STEPPER,range_index=3,preamp_MOhm=100,h2_cal=True,offset_nA=0,
              result='incomplete',experiment='stationary time series, no spatial extent',tx=[])
    output=HERE/'runs'/datetime.now().strftime('stationary_%Y%m%d_%H%M%S_%f')
    output.mkdir(parents=True,exist_ok=False)
    print(output,flush=True)
    decoder=FrameDecoder()
    raster=Raster(nx,ny)
    def save(): (output/'session.json').write_text(json.dumps(info,indent=2,ensure_ascii=False),encoding='utf-8')
    save()
    last=ts=time.monotonic()
    sent=set();acks=set();currents=[]
    def elapsed():return round(time.monotonic()-ts,6)
    try:
        with serial.Serial(board.device,115200,timeout=.02,write_timeout=.25) as port, (output/'rx.bin').open('wb') as wire, (output/'current.csv').open('w',newline='') as adc, (output/'monitor.csv').open('w',newline='') as mon:
            wr=csv.writer(adc);mr=csv.writer(mon)
            wr.writerow(['chunk_end_s','row','col','Z_command','ADC','current_nA'])
            mr.writerow(['host_s','ms','x','y','z','bias','stepper','state','raw','raw_nA','mean_nA','flags'])
            def tx(key):
                if key in sent:raise RuntimeError('duplicate command')
                op,data=plan[key]
                if key==73 and (72 not in acks or pre<97 or time.monotonic()-last>.05): raise RuntimeError('no recent idle preflight')
                if key==74 and (73 not in sent or raster.done): raise RuntimeError('no owned acquisition')
                frame=build_frame(op,key,data)
                info['tx'].append([elapsed(),op.name,frame.hex()])
                sent.add(key)
                if port.write(frame)!=len(frame): raise IOError('short write')
            def rx():
                data=port.read(max(1,min(4096,port.in_waiting)))
                if data:wire.write(data)
                packets=decoder.feed(data)
                if decoder.crc_errors: raise IOError('CRC error')
                return packets
            def ack(seq,pay):
                if seq not in sent or seq in acks or pay!=bytes([plan[seq][0],0]): raise IOError(f'bad ACK {seq} {pay.hex()}')
                acks.add(seq)
            time.sleep(.12)
            if port.in_waiting:raise RuntimeError('unexpected traffic')
            tx(71)
            while 'fw' not in info:
                if elapsed()>1.8:raise TimeoutError('PONG')
                for op,seq,p in rx():
                    if op!=Evt.PONG or seq!=71:raise IOError('unexpected while identifying')
                    pong=PongInfo.parse(p);info.update(fw=pong.version_text,uptime_ms=pong.uptime_ms)
                    if (pong.major,pong.minor,pong.pinout)!=(1,9,2):raise RuntimeError('wrong board')
            pre=post=0;last=time.monotonic()
            try:
                tx(72)
                while post<40:
                    if elapsed()>6+nx*ny*n*.0016 or time.monotonic()-last>.35:raise TimeoutError('acquisition or stream timeout')
                    for op,seq,p in rx():
                        if op==Evt.ACK:ack(seq,p)
                        elif op==Evt.TELEMETRY:
                            t=TelemetrySample.parse(p);validate(t);last=time.monotonic()
                            mr.writerow([elapsed(),t.ms,*t.dac,t.stepper_pos,t.state,t.raw,na(t.raw),na(t.measured_code),t.flags])
                            if 73 not in sent:
                                if t.state!=0:raise RuntimeError('busy on entry')
                                pre+=1
                            elif raster.done:
                                if t.state!=0:raise RuntimeError('not idle on exit')
                                post+=1
                        elif op==Evt.SCAN_LINE and 73 in acks:
                            block=raster.push(p)
                            if block:
                                end=elapsed();r,c,vals=block
                                for j,code in enumerate(vals):
                                    current=na(code);currents.append(current)
                                    wr.writerow([end,r,c+j,DAC[2],code,current])
                            elif raster.done:info['end_marker_s']=elapsed()
                        else:raise RuntimeError(f'unexpected event {op} {seq} {p.hex()}')
                    if pre>=97 and 73 not in sent:tx(73)
            finally:
                if 73 in sent and not raster.done:tx(74)
                tx(75)
                deadline=time.monotonic()+.55
                while 75 not in acks and time.monotonic()<deadline:
                    for op,seq,p in rx():
                        if op==Evt.ACK:ack(seq,p)
                        elif op==Evt.TELEMETRY:validate(TelemetrySample.parse(p))
                info['acks']=sorted(acks)
            if 75 not in acks or not raster.done or len(currents)!=nx*ny: raise IOError('incomplete control')
            info.update(result='recorded',preflight=pre,postflight=post,extrema_nA=[min(currents),max(currents)])
    except BaseException as ex:
        info['error']=repr(ex);raise
    finally:
        info.update(end=datetime.now().astimezone().isoformat(),points=len(currents),crc=decoder.crc_errors)
        info['hashes']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in output.iterdir() if p.name!='session.json'}
        save();print(json.dumps(info,ensure_ascii=False),flush=True)
    return output

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('profile',choices=PROFILES)
    run(parser.parse_args().profile)
