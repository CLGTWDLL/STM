"""Offline replay of the two command acknowledgments and the actual event stream."""
from pathlib import Path
import csv,sys,struct,hashlib,json
import numpy as np
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'atomic_check'))
from replay import decode,replay,PongInfo,TelemetrySample,Cmd,Evt,build_frame,CV
D=ROOT/'runs'/'pair_20261228'
def require(ok,reason):
    if not ok: raise ValueError(reason)
def describe(y):
    return dict(mean_pA=y.mean(),median_pA=np.median(y),sd_pA=y.std(),
                min_pA=y.min(),max_pA=y.max(),abs_max_pA=np.max(abs(y)))
def run():
    ref=replay(next((ROOT/'runs').glob('fixed_*')))
    require(ref['ok'],'idle reference')
    s=json.loads((D/'session.json').read_text('utf8'))
    for fn in ['rx.bin','telemetry.csv']:
        require(s['hashes'][fn]==hashlib.sha256((D/fn).read_bytes()).hexdigest(),fn)
    wanted=[(61,Cmd.PING,b''),(62,Cmd.SET_STREAM,struct.pack('<BH',2,97)),
        (63,Cmd.MOTOR_MOVE,struct.pack('<iH',1,15000)),
        (64,Cmd.MOTOR_MOVE,struct.pack('<iH',-1,15000)),(66,Cmd.SET_STREAM,struct.pack('<BH',0,50))]
    require([r[1:] for r in s['tx']]==[[seq,op.name,build_frame(op,seq,p).hex()] for seq,op,p in wanted],'transmit list')
    r=dict(start=s['start'],end=s['end'],rx_frames=0,crc_errors=0)
    packets=list(decode((D/'rx.bin').read_bytes(),r))
    require(packets[0][:2]==(Evt.PONG,61) and PongInfo.parse(packets[0][2]).version_text=='H2 v1.9 (pin v2)','identity')
    require(packets[-1]==(Evt.ACK,66,b'\x05\x00'),'stream off')
    with (D/'telemetry.csv').open() as f:rows=list(csv.DictReader(f))
    n=0;acks=[];ms=[];raw=[];filt=[];counts=[];state=[];phase=[];ack_frame=[]
    for op,seq,p in packets[1:]:
        if op==Evt.ACK:
            ack_frame.append(n)
            acks.append((seq,p));continue
        require(op==Evt.TELEMETRY and seq==n%256,'event sequence')
        t=TelemetrySample.parse(p)
        require(t.valid and t.dac==(30768,30773,40000,32440) and t.flags==25 and t.state in (0,1) and t.wave_mode==0,'ADC, state or DAC')
        rr=rows[n];n+=1
        u,v=CV.adc_code_to_current_na(t.raw,3),CV.adc_code_to_current_na(t.measured_code,3)
        require([int(rr[key]) for key in 'ms seq x y z bias counter state flags raw'.split()]==
                [t.ms,seq,*t.dac,t.stepper_pos,t.state,t.flags,t.raw],'fields')
        require([float(rr[key]) for key in ['measured_code','raw_nA','filtered_nA']]==[t.measured_code,u,v],'current')
        require(max(abs(u),abs(v))<2.,'threshold')
        ms.append(t.ms);counts.append(t.stepper_pos);state.append(t.state)
        raw.append(u*1000);filt.append(v*1000);phase.append(rr['phase'])
    require(acks==[(q,bytes([cmd,0])) for q,cmd,_ in wanted[1:]],'ack list')
    require(ack_frame[0]==0 and ack_frame[-1]==n==s['frames']==len(rows),'frame count')
    ms,counts,state,raw,filt=map(np.asarray,(ms,counts,state,raw,filt))
    require(np.all((np.diff(ms)>0)&(np.diff(ms)<=35)),'time continuity')
    moves=(np.flatnonzero(np.diff(counts))+1).tolist()
    require(moves==ack_frame[1:3] and counts[[0,*moves,-1]].tolist()==[24817,24818,24817,24817],'count sequence')
    require(np.flatnonzero(state).tolist()==moves and state[-1]==0,'motor states')
    r.update(verified=True,telemetry=n,ack_before_frame=ack_frame,baseline=ref['run'],step_state_ms=ms[moves].tolist(),
             step_current_pA=raw[moves].tolist(),raw=describe(raw),filtered=describe(filt),phases={},
             ms_interval_range=[int(np.diff(ms).min()),int(np.diff(ms).max())],initial_count=int(counts[0]),
             last_count=int(counts[-1]),last_dac=t.dac,last_state=t.state,stream_off=True)
    for label,lo,hi in zip(('before','plus','return'),ack_frame,ack_frame[1:]):
        require(all(a==label for a in phase[lo:hi]),'phase order')
        mask=np.arange(lo,hi)
        stable=mask[ms[mask]-ms[lo]>=100]
        r['phases'][label]=dict(count=int(counts[lo]),n=hi-lo,discard_100ms_n=len(stable),
            raw=describe(raw[stable]),filtered=describe(filt[stable]),
            first_100ms_abs_peak_pA=float(np.max(abs(raw[lo:stable[0]]))))
    (ROOT/'review.json').write_text(json.dumps(r,indent=2,allow_nan=False),'utf8')
    return r,((ms-ms[0])/1000,counts,state,raw,filt)
if __name__=='__main__':print(json.dumps(run()[0],indent=2))
