"""Read the stored current only. No serial imports in this offline analysis."""
from audit import BASE,replay,require
import numpy as np,json
D=BASE/'current_only'
def stats(d):
    r=replay(d)
    x=np.loadtxt(d/'current.csv',delimiter=',',skiprows=1)
    require(r['ok'] or (r['errors']==['unexpected extra RX'] and len(x)==1941 and r['telemetry']==1942
                        and x[-1,1]-x[0,1]<=20000<r['rx_only_tail_ms'][0]-x[0,1] and
                        9<=r['rx_only_tail_ms'][0]-x[-1,1]<=12),str(r['errors']))
    out=dict(run=d.name,start=r['start'],end=r['end'],csv_rows=len(x),final=r['final'],
             packets=r['rx_frames'],off_ack=r['off_ack'],rx_tail=r['telemetry']-len(x),crc=r['crc_errors'],
             csv_mismatch_rows=r['csv']['current.csv']['mismatch_rows'],legacy_replay_notes=r['errors'])
    for i,key in [(11,'raw'),(12,'filtered')]:
        y=x[:,i]*1e3
        means=y[:97*20].reshape(-1,97).mean(1)
        out[key]=dict(mean_pA=y.mean(),median_pA=np.median(y),sd_pA=y.std(),min_pA=y.min(),max_pA=y.max(),
                    max_abs_pA=np.max(abs(y)),peak_time_s=x[np.argmax(abs(y)),0],
                    pct05_95_pA=np.percentile(y,[5,95]).tolist(),
                    blocks_of_97_minmax_pA=[means.min(),means.max()],
                    above_1nA=int(np.count_nonzero(abs(y)>=1000)),above_2nA=int(np.count_nonzero(abs(y)>=2000)))
    return out
if __name__=='__main__':
    out=stats(sorted((D/'runs').glob('fixed_*'))[-1])
    s=json.dumps(out,indent=2,allow_nan=False)
    (D/'result.json').write_text(s,'utf8')
    print(s)
