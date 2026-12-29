"""Bounded stationary H2 telemetry captures. Standalone, no Qt imports.
Only PING and SET_STREAM. Requires the already idle controller and no other host.
Does not implement a safety interlock. A CDC close can stop motion on H2.
"""
from __future__ import annotations
from pathlib import Path
from datetime import datetime
import argparse, sys, time, json, csv, hashlib
import serial
from serial.tools import list_ports
HERE=Path(__file__).resolve().parent
APP=HERE.parents[1]/'OpenSTM-H7'
sys.path.insert(0,str(APP))
from core.protocol import Cmd,Evt,build_frame,FrameDecoder,TelemetrySample,PongInfo,payload_stream,payload_stream_off
from core.converter import HardwareConverter

def capture(rate=93,seconds=4):
    if not 1 <= seconds <= 60 or rate not in (79,87,93,97):
        raise ValueError('unsupported capture settings')
    ports=[p for p in list_ports.comports() if (p.vid,p.pid)==(0x0483,0x5740)]
    if len(ports)!=1 or ports[0].serial_number!='334634513333':
        raise RuntimeError('Expected exactly the project controller.')
    p=ports[0]
    cfg=json.loads((APP/'config.json').read_text('utf-8'))['settings']
    conv=HardwareConverter(preamp_mohm=cfg['preamp_mohm'],use_h2_cal=cfg['use_h2_cal'],current_offset_na=cfg['current_offset_na'])
    decoder=FrameDecoder()
    output=HERE/'runs'/datetime.now().strftime('fixed_%Y%m%d_%H%M%S_%f')
    output.mkdir(parents=True,exist_ok=False)
    info=dict(start=datetime.now().astimezone().isoformat(),port=p.device,serial=p.serial_number,rate=rate,duration_request=seconds,
              settings={k:cfg[k] for k in ('preamp_mohm','use_h2_cal','current_offset_na')},commands=[],result='incomplete')
    def record():
        (output/'session.json').write_text(json.dumps(info,indent=2,ensure_ascii=False),encoding='utf-8')
    record()
    print(output,flush=True)
    rows=[]
    try:
        with serial.Serial(p.device,115200,timeout=.02,write_timeout=.3) as port,(output/'rx.bin').open('wb') as wire,(output/'current.csv').open('w',encoding='utf-8',newline='') as fp:
            wr=csv.writer(fp)
            wr.writerow(['host_s','ms','x','y','z','bias','stepper','range','state','raw','mean_code','raw_nA','filtered_nA','flags','valid'])
            def tx(op,seq,payload):
                if (op,seq,payload) not in [(Cmd.PING,71,b''),(Cmd.SET_STREAM,72,payload_stream(True,rate)),(Cmd.SET_STREAM,73,payload_stream_off())]:
                    raise ValueError('Not in monitor allowlist')
                pkt=build_frame(op,seq,payload)
                info['commands'].append(pkt.hex())
                if port.write(pkt)!=len(pkt): raise IOError('short USB write')
            def receive():
                data=port.read(max(1,min(1024,port.in_waiting)))
                if data:wire.write(data)
                msg=decoder.feed(data)
                if decoder.crc_errors: raise IOError('CRC error')
                return msg
            time.sleep(.12)
            if port.in_waiting:raise RuntimeError('unsolicited traffic, no takeover')
            tx(Cmd.PING,71,b'')
            deadline=time.monotonic()+1.5
            while time.monotonic()<deadline and 'fw' not in info:
                for op,seq,pay in receive():
                    if op!=Evt.PONG or seq!=71: raise IOError('unexpected event during ping')
                    pong=PongInfo.parse(pay)
                    info['fw']=pong.version_text
                    info['uptime_ms']=pong.uptime_ms
                    if (pong.major,pong.minor,pong.pinout)!=(1,9,2):raise IOError('unsupported version')
            if 'fw' not in info:raise TimeoutError('no matching PONG')
            start=last=time.monotonic()
            first=None
            try:
                tx(Cmd.SET_STREAM,72,payload_stream(True,rate))
                while time.monotonic()-start<seconds:
                    if time.monotonic()-last>.45:raise TimeoutError('telemetry stalled')
                    for op,seq,pay in receive():
                        if op==Evt.ACK and seq==72 and pay==bytes((Cmd.SET_STREAM,0)):
                            info['stream_ack']=True
                            continue
                        if op!=Evt.TELEMETRY:raise IOError(f'unexpected response {op} {seq} {pay.hex()}')
                        t=TelemetrySample.parse(pay)
                        last=time.monotonic()
                        ok=t.valid and t.q16 is not None
                        raw,avg=[conv.adc_code_to_current_na(c,t.range_idx) for c in (t.raw,t.measured_code)] if ok else (None,None)
                        rec=[round(last-start,6),t.ms,*t.dac,t.stepper_pos,t.range_idx,t.state,t.raw,t.measured_code,raw,avg,t.flags,int(ok)]
                        rows.append(rec);wr.writerow(rec)
                        if len(rows)==1:print('first',rec,flush=True)
                        if not ok:raise RuntimeError('invalid telemetry: '+t.fault_summary)
                        if t.state!=0 or t.wave_mode!=0:raise RuntimeError('controller not idle')
                        identity=t.dac,t.stepper_pos,t.range_idx
                        if first is None:first=identity
                        if identity!=first:raise RuntimeError('outputs changed')
                        if max(abs(raw),abs(avg))>=2.0:raise RuntimeError('stationary reading reached 2 nA; do not move')
            finally:
                tx(Cmd.SET_STREAM,73,payload_stream_off())
                deadline=time.monotonic()+.6
                while time.monotonic()<deadline and not info.get('off_ack'):
                    for op,seq,pay in receive():
                        if op==Evt.ACK and seq==73 and pay==bytes((Cmd.SET_STREAM,0)):info['off_ack']=True
            if not info.get('off_ack') or not info.get('stream_ack') or not rows:
                raise IOError('missing ACK or telemetry')
            info['result']='recorded'
    except Exception as exc:
        info['error']=str(exc)
        raise
    finally:
        info.update(end=datetime.now().astimezone().isoformat(),frames=len(rows),crc=decoder.crc_errors)
        if rows:
            info.update(first=rows[0],last=rows[-1])
            for key,col in [('raw_nA',11),('filtered_nA',12)]:
                vs=sorted(r[col] for r in rows if r[col] is not None)
                if vs:info[key]=[vs[0],vs[len(vs)//2],vs[-1]]
        info['hashes']={path.name:hashlib.sha256(path.read_bytes()).hexdigest() for path in [output/'rx.bin',output/'current.csv'] if path.is_file()}
        record()
        print(json.dumps(info,ensure_ascii=False),flush=True)
    return output
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--rate',type=int,default=93);ap.add_argument('--seconds',type=int,default=4)
    args=ap.parse_args()
    capture(args.rate,args.seconds)
