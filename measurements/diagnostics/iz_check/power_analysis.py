"""Offline comparison of COM4 battery telemetry and 24 Dec power controls."""
from pathlib import Path
import json,sys,csv
import numpy as np
from scipy.signal import periodogram
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'atomic_check'))
from replay import replay,decode,Evt,TelemetrySample

def calculate(d):
    rr=replay(d)
    a=np.loadtxt(d/'current.csv',delimiter=',',skiprows=1)
    # The legacy file-count rule assumes N rather than N+1 samples when
    # t=0 and the endpoint both fall in the half-open host capture interval.
    # Check endpoint timing and the last RX-only frame explicitly.
    if not rr['ok']:
        if rr['errors']!=['unexpected extra RX']:raise RuntimeError(rr['errors'])
        m=json.loads((d/'session.json').read_text('utf8'))
        packets=list(decode((d/'rx.bin').read_bytes(),dict(crc_errors=0,rx_frames=0)))
        end_ms=1000*m['duration_request']
        interval=1000/m['rate']
        if (len(a)!=1+m['rate']*m['duration_request'] or rr['telemetry']!=len(a)+1 or
            [p[0] for p in packets[-3:]]!=[Evt.TELEMETRY,Evt.TELEMETRY,Evt.ACK] or
            abs(a[-1,0]*1000-end_ms)>interval or
            not a[-1,1]-a[0,1]<=end_ms<TelemetrySample.parse(packets[-2][2]).ms-a[0,1] or
            abs(TelemetrySample.parse(packets[-2][2]).ms-a[-1,1]-interval)>1):
            raise RuntimeError('unresolved tail timing')
    fs=(len(a)-1)*1000/(a[-1,1]-a[0,1])
    # Same reference calculation as historical peak search. Discard 10 startup frames.
    a=a[10:];t=(a[:,1]-a[0,1])/1000
    res=dict(session=d.name,legacy_replay_errors=rr['errors'],checked_rows=len(a)+10,tail_frames=rr['telemetry']-len(a)-10,actual_fs=fs,
             codes=a[0,2:8].astype(int).tolist(),crc=rr['crc_errors'])
    for i,label in ((11,'raw'),(12,'filtered')):
        y=1e3*a[:,i]
        grid=np.arange(49800,50201)/1000
        def amplitude(f):
            s=2*np.pi*f*t
            design=np.column_stack((np.ones_like(s),np.cos(s),np.sin(s)))
            return np.linalg.norm(np.linalg.lstsq(design,y,rcond=None)[0][1:])
        amp=np.array([amplitude(f) for f in grid])
        f,p=periodogram(y,fs=fs,window='hann',detrend='linear',nfft=65536,scaling='spectrum')
        k=np.argmax(np.where(f>=5,p,-1))
        band=(abs(f-(fs-50))<=.2)
        near=(abs(f-(fs-50))>0.35)&(abs(f-(fs-50))<2.0)
        res[label]=dict(sd_pA=y.std(),median_pA=np.median(y),at50_pA=amp[200],
                        max_fit_pA=amp.max(),max_fit_freq=grid[amp.argmax()],
                        strongest_over5_Hz=f[k],strongest_over5_pA=np.sqrt(2*p[k]),
                        folded_band_Hann_peak_pA=np.sqrt(2*p[band].max()),
                        folded_to_local_median_db=10*np.log10(p[band].max()/np.median(p[near])))
    return res
def main():
    report={'battery':[],'historical':{},'note':'Applied the sine projection near 50 Hz to controller milliseconds. A band maximum includes noise and aliases. It is not an identified line.'}
    for p in sorted(HERE.glob("power_[0-9]*.json")):
        m=json.loads(p.read_text('utf8'))
        if m['before']['ac'] or m['after']['ac'] or not m.get('run'):raise ValueError(p)
        r=calculate(HERE/'runs'/m['run'])
        r['power']=m;report['battery'].append(r)
        print(r['session'],r['raw'])
    source=HERE.parents[2]/'扫描数据'/'power_IZ_20261224_221852.csv'
    with source.open(encoding='utf-8-sig') as fp:
        items=list(csv.reader(fp))[1:]
    for label in ['拔线前','拔线后稳定段','仅充电器移远','电脑也移远','再次拔线']:
        subset=[r for r in items if r[0].startswith(label)]
        report['historical'][label]=dict(n=len(subset),near50_pA=np.mean([float(r[5]) for r in subset]),
                                      raw_sd_pA=np.mean([float(r[4]) for r in subset]))
    print(report['historical'])
    (HERE/'power_summary.json').write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False),'utf8')
if __name__=='__main__':main()
