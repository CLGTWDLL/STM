"""Small unipolar IV controls on the same idle H2. No position commands.
Use firmware IV sweeps, which restore original bias on completion or STOP.
No above-baseline voltage or reversal. This is not a contact/height test.
"""
import struct,time,datetime,csv,json,hashlib,serial,argparse
from serial.tools import list_ports
from stationary import (Cmd,Evt,build_frame,FrameDecoder,PongInfo,TelemetrySample,HardwareConverter,
                        DAC,SERIAL,STEPPER,HERE,APP,payload_stream,payload_stream_off)
from core.protocol import payload_iv

def sweeps(name):
    if name=='pilot': return [(32440,32600),(32600,32440)]
    if name=='response':return [(32440,32768),(32768,32440)]*4
    raise ValueError('unsupported profile')
def collect(name):
    profile=sweeps(name)
    ports=[p for p in list_ports.comports() if (p.vid,p.pid)==(0x0483,0x5740)]
    cfg=json.loads((APP/'config.json').read_text('utf-8'))['settings']
    if (cfg['preamp_mohm'],cfg['use_h2_cal'],cfg['current_offset_na'])!=(100.0,True,0.0): raise RuntimeError('conversion settings changed')
    if len(ports)!=1 or ports[0].serial_number!=SERIAL:raise RuntimeError('board mismatch')
    board=ports[0]
    cv=HardwareConverter(100.0,True,0.0)
    folder=HERE/'runs'/datetime.datetime.now().strftime('bias_%Y%m%d_%H%M%S_%f')
    folder.mkdir(parents=True,exist_ok=False)
    print(folder,flush=True)
    info=dict(start=datetime.datetime.now().astimezone().isoformat(),serial=SERIAL,port=board.device,
              fixed_xyz=DAC[:3],original_bias=DAC[3],stepper=STEPPER,range_index=3,preamp_MOhm=100,h2_cal=True,offset_nA=0,
              tx=[],profile=name,result='incomplete',sweeps=profile,groups=20,step_codes=8)
    def save(): (folder/'session.json').write_text(json.dumps(info,indent=2),encoding='utf-8')
    save()
    decoder=FrameDecoder()
    start=last=time.monotonic()
    inflight=False;sent=set();accepted=set()
    results=[]
    ops={10:(Cmd.PING,b''),11:(Cmd.SET_STREAM,payload_stream(True,97)),12:(Cmd.STOP,b''),13:(Cmd.SET_STREAM,payload_stream_off())}
    for i,(a,b) in enumerate(profile):
        if min(a,b)!=32440 or max(a,b)>32768:raise ValueError('bias envelope')
        ops[21+i]=(Cmd.IV_START,payload_iv(a,b,8,20))
    def elapsed():return round(time.monotonic()-start,6)
    def current(code):
        val=cv.adc_code_to_current_na(code,3)
        if not 0<code<65535 or abs(val)>=2:raise RuntimeError(f'unexpected current {val} nA')
        return val
    try:
        with serial.Serial(board.device,115200,timeout=.02,write_timeout=.25) as port,(folder/'rx.bin').open('wb') as wire,(folder/'iv.csv').open('w',newline='') as file,(folder/'monitor.csv').open('w',newline='') as m:
            writer=csv.writer(file);mon=csv.writer(m)
            writer.writerow(['sweep','index','bias_code','sample_mV','adc','nA','chunk_end_s'])
            mon.writerow(['host_s','ms','x','y','z','bias','stepper','state','flags','raw','raw_nA','mean_nA'])
            def send(seq):
                if seq in sent:raise RuntimeError('command repeated')
                op,payload=ops[seq]
                if op==Cmd.IV_START and (11 not in accepted or time.monotonic()-last>.05 or idle<32):raise RuntimeError('idle verification')
                if op==Cmd.STOP and not inflight:raise RuntimeError('no local IV in progress')
                pkt=build_frame(op,seq,payload)
                sent.add(seq);info['tx'].append((elapsed(),op.name,pkt.hex()))
                if port.write(pkt)!=len(pkt):raise IOError('short write')
            def read():
                data=port.read(max(1,min(port.in_waiting,4096)))
                if data:wire.write(data)
                packets=decoder.feed(data)
                if decoder.crc_errors: raise IOError('CRC error')
                return packets
            def ack(seq,pay):
                if seq not in sent or seq in accepted or pay!=bytes([ops[seq][0],0]):raise RuntimeError(f'ACK {seq} {pay.hex()}')
                accepted.add(seq)
            time.sleep(.12)
            if port.in_waiting:raise RuntimeError('unsolicited traffic')
            send(10)
            while 'fw' not in info:
                if elapsed()>1.8:raise TimeoutError('no PONG')
                for op,seq,p in read():
                    if op!=Evt.PONG or seq!=10:raise IOError('unexpected packet')
                    pong=PongInfo.parse(p)
                    if (pong.major,pong.minor,pong.pinout)!=(1,9,2):raise RuntimeError('firmware mismatch')
                    info.update(fw=pong.version_text,uptime_ms=pong.uptime_ms)
            i=idle=0;last=time.monotonic()
            try:
                send(11)
                while i<len(profile) or idle<48:
                    if elapsed()>4+2.2*len(profile) or time.monotonic()-last>.35: raise TimeoutError('IV or monitor timeout')
                    for op,seq,p in read():
                        if op==Evt.ACK:ack(seq,p)
                        elif op==Evt.TELEMETRY:
                            t=TelemetrySample.parse(p);last=time.monotonic()
                            if not t.valid or t.q16 is None or t.wave_mode or t.range_idx!=3 or t.dac[:3]!=DAC[:3] or t.stepper_pos!=STEPPER:
                                raise RuntimeError('invalid telemetry or position mismatch')
                            if inflight:
                                if t.state not in (0,6) or t.dac[3] not in codes: raise RuntimeError('unexpected state during IV')
                            else:
                                if t.state or t.dac!=DAC:raise RuntimeError('not idle or bias not restored')
                                idle+=1
                            mon.writerow([elapsed(),t.ms,*t.dac,t.stepper_pos,t.state,t.flags,t.raw,current(t.raw),current(t.measured_code)])
                        elif op==Evt.IV_CHUNK and inflight and 21+i in accepted:
                            offset,k=struct.unpack_from('<HB',p)
                            if offset!=idx or len(p)!=3+4*k or k!=min(32,len(codes)-idx):raise RuntimeError('IV chunk size or offset')
                            for j in range(k):
                                code,raw=struct.unpack_from('<HH',p,3+4*j)
                                if code!=codes[idx]:raise RuntimeError('wrong bias code')
                                value=current(raw)
                                writer.writerow([i,idx,code,cv.dac_code_to_sample_bias_mv(code),raw,value,elapsed()])
                                results.append(value);idx+=1
                            if k==0:
                                i+=1;inflight=False;idle=0
                        else:raise RuntimeError(f'unexpected event {op} {seq} {p.hex()}')
                    if i<len(profile) and not inflight and idle>=(97 if i==0 else 32):
                        a,b=profile[i]
                        codes=list(range(a,b,8 if b>a else -8))+[b]
                        idx=0;inflight=True;send(21+i);idle=0
            finally:
                if inflight:send(12)
                send(13)
                deadline=time.monotonic()+.6
                while 13 not in accepted and time.monotonic()<deadline:
                    for op,seq,p in read():
                        if op==Evt.ACK:ack(seq,p)
                        elif op==Evt.TELEMETRY:
                            t=TelemetrySample.parse(p)
                            if not t.valid or t.state or t.dac!=DAC or t.stepper_pos!=STEPPER:raise RuntimeError('bad final telemetry')
                info['acks']=sorted(accepted)
            if 13 not in accepted:raise RuntimeError('no stream off ack')
            info.update(result='recorded',postflight=idle,range_nA=[min(results),max(results)])
    except BaseException as ex:
        info['error']=repr(ex);raise
    finally:
        info.update(end=datetime.datetime.now().astimezone().isoformat(),points=len(results),crc=decoder.crc_errors)
        info['hashes']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir() if p.name!='session.json'}
        save();print(json.dumps(info),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('profile',choices=['pilot','response'])
    collect(p.parse_args().profile)
