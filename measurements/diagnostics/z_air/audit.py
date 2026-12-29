"""Offline-only strict replay of the isolated Z commissioning runs."""
from pathlib import Path
import sys,struct,hashlib,json,csv
import numpy as np
BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parent/'atomic_check'))
from replay import replay,decode,TelemetrySample,PongInfo,Cmd,Evt,build_frame,CV
PLAN={'first':[1],'paired':[-1,1,1,-1,1,-1,-1,1],'abort_demo':[1]}
def require(test,msg):
    if not test:raise ValueError(msg)
def stats(x):
    return dict(mean_pA=np.mean(x),sd_pA=np.std(x),peak_abs_pA=np.max(np.abs(x)))
def process(folder):
    m=json.loads((folder/'session.json').read_text('utf8'))
    kind=m['profile']
    order=PLAN[kind]
    words=[(Cmd.PING,b''),(Cmd.SET_STREAM,struct.pack('<BH',2,97))]
    zlist=[code for step in order for code in (40000+step,40000)]
    words+=[(Cmd.DAC_SET_ONE,struct.pack('<BH',2,z)) for z in zlist]
    words.append((Cmd.SET_STREAM,struct.pack('<BH',0,50)))
    require(len(words)==len(m['tx'])==len(m['ack']),'command count')
    for i,(op,p) in enumerate(words):
        tx,ack=m['tx'][i],m['ack'][i]
        require(tx[1:]==[31+i,op.name,build_frame(op,31+i,p).hex()] and ack[1]==31+i and ack[0]>=tx[0],'TX')
    require(m['stream_off'] and not m['offset_unresolved'] and m['crc_errors']==0,'session status')
    if kind=='abort_demo':require(m['result']=='verified_early_return' and m['actual_overcurrent'] is False,'stop test')
    else:require(m['result']=='verified_origin','normal test')
    for k in ('rx.bin','telemetry.csv'):
        require(hashlib.sha256((folder/k).read_bytes()).hexdigest()==m['hashes'][k],'hash')
    out=dict(folder=folder.name,profile=kind,rx_frames=0,crc_errors=0,steps=order)
    packets=list(decode((folder/'rx.bin').read_bytes(),out))
    require(packets[0][:2]==(Evt.PONG,31) and PongInfo.parse(packets[0][2]).version_text=='H2 v1.9 (pin v2)','PONG')
    require(packets[-1]==(Evt.ACK,len(words)+30,b'\x05\x00'),'stream-off')
    with (folder/'telemetry.csv').open() as f:
        rows=list(csv.DictReader(f))
    segments=[];idx=0;k=1;z=40000;ts=[];raw=[];avg=[];zs=[]
    for op,seq,p in packets[1:]:
        if op==Evt.ACK:
            require(k<len(words) and seq==31+k and p==bytes([words[k][0],0]),'ack order')
            if words[k][0]==Cmd.DAC_SET_ONE:
                z=zlist[k-2]
                segments.append((idx,z))
            k+=1
            continue
        require(op==Evt.TELEMETRY and seq==idx%256 and k>=2,'telemetry stream')
        t=TelemetrySample.parse(p);r=rows[idx]
        require(t.dac==(30768,30773,z,32440) and t.stepper_pos==24817 and not t.state and not t.wave_mode and t.valid and t.flags==25,'unexpected position or state')
        u=CV.adc_code_to_current_na(t.raw,3);v=CV.adc_code_to_current_na(t.measured_code,3)
        require(max(abs(u),abs(v))<2.0,'current')
        require([int(r[c]) for c in ['ms','seq','X','Y','Z','bias','motor','state','flags','raw']]==
                [t.ms,seq,*t.dac,t.stepper_pos,t.state,t.flags,t.raw],'CSV codes')
        require([float(r[c]) for c in ['measured_code','raw_nA','filtered_nA']]==[t.measured_code,u,v],'CSV currents')
        raw.append(u*1000);avg.append(v*1000);zs.append(z);ts.append(t.ms);idx+=1
    require(len(rows)==idx==m['frames'] and k==len(words) and z==40000,'completion')
    require(len(segments)==len(zlist) and segments[0][0]>=145 and all(0<d<=40 for d in np.diff(ts)),'interval')
    events=[]
    for i,s in enumerate(order):
        start=segments[2*i][0];back=segments[2*i+1][0]
        end=len(ts) if i+1==len(order) else segments[2*i+2][0]
        require(back-start>=(4 if kind=='abort_demo' else 12) and end-back>=12,'confirmation missing')
        event=dict(step=s,frames_out=back-start,frames_origin=end-back,
            host_between_writes_ms=1000*(m['tx'][3+2*i][0]-m['tx'][2+2*i][0]),
            echoed_duration_ms=int(ts[back]-ts[start]),command=40000+s,return_code=40000)
        if kind!='abort_demo':
            # Skip first ~31 ms of each phase for the 20 ms averaging window.
            # Compare to the 9 preceding and 9 following settled origin samples.
            baseline=(np.mean(avg[start-9:start])+np.mean(avg[back+3:back+12]))/2
            event['local_filtered_delta_pA']=np.mean(avg[start+3:back])-baseline
        events.append(event)
    out.update(verified=True,telemetry=idx,raw=stats(raw),filtered=stats(avg),events=events,
               last_ms=ts[-1],final_z=zs[-1],stop_stream_ack=True)
    a=np.array([ts,zs,raw,avg],dtype=float).T
    a[:,0]-=a[0,0]
    return out,a
def main():
    ref=replay(next((BASE/'runs').glob('fixed_*')))
    require(ref['ok'],ref['errors'])
    report=dict(baseline=ref,runs={},summary={});arrays={}
    for kind in PLAN:
        d,arr=process(next((BASE/'runs').glob('air_'+kind+'_*')))
        report['runs'][kind]=d;arrays[kind]=arr
    runs=report['runs']
    total=sum(len(r['events']) for r in runs.values())
    summary=dict(round_trips=total,host_z_writes=total*2,telemetry=sum(r['telemetry'] for r in runs.values()),
        peak_abs_pA=max(r['raw']['peak_abs_pA'] for r in runs.values()),
        controller_state='idle',command_dac=[30768,30773,40000,32440],motor=24817,
        limitations='DAC codes reflect firmware state, not measured position. Early stop is a host test event. No real overcurrent.')
    for s in (-1,1):
        vals=[a['local_filtered_delta_pA'] for a in runs['paired']['events'] if a['step']==s]
        summary[str(s)]=dict(n=len(vals),mean_delta_pA=np.mean(vals),sample_sd_pA=np.std(vals,ddof=1),per_step_pA=vals)
    report['summary']=summary
    (BASE/'audit.json').write_text(json.dumps(report,indent=2,allow_nan=False),'utf8')
    print(json.dumps(summary,indent=2))
    return report,arrays
if __name__=='__main__':main()
