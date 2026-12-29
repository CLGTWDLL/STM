"""Read-only I-Z threshold replay, including a fixed-Z time-domain negative control.
No serial or motion imports. This script does not compute safe position codes.
"""
from pathlib import Path
import json, csv
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
ROOT=Path(__file__).resolve().parent
DATA=ROOT.parents[1]/'OpenSTM-H7'/'data'
LIMIT=2.0
def search(x,y,n):
    # Ascending Z only in today's files. Use actual code values, not voltages
    # or estimated displacement. Stationary controls use elapsed time only.
    if len(x)<n:return {'windows':0,'loose_count':0,'strict_count':0}
    a=sliding_window_view(np.asarray(x,dtype=float),n)
    v=sliding_window_view(np.asarray(y,dtype=float),n)
    same_sign=(v.min(1)>0)|(v.max(1)<0)
    v=np.abs(v)
    use=same_sign&(v.min(1)>=.020)&(v.max(1)<LIMIT)&(np.diff(a,axis=1)>0).all(1)
    log=np.log(np.maximum(v,1e-12))
    ac=a-a.mean(1,keepdims=True)
    def fit(target):
        tc=target-target.mean(1,keepdims=True)
        slope=(ac*tc).sum(1)/np.maximum((ac**2).sum(1),1e-20)
        yp=target.mean(1,keepdims=True)+ac*slope[:,None]
        return slope,yp,1-((target-yp)**2).sum(1)/np.maximum((tc**2).sum(1),1e-20)
    slope,pred,r2=fit(log)
    _,line,_=fit(v)
    ratio=v[:,-1]/np.maximum(v[:,0],1e-12)
    rss_exp=((v-np.exp(pred))**2).sum(1)
    rss_lin=((v-line)**2).sum(1)
    loose=use&(slope>0)&(r2>=.90)
    stronger=loose&(ratio>=5)&(rss_exp<rss_lin)
    strict=stronger&(n>=10)
    def detail(i):
        return dict(start=float(a[i,0]),end=float(a[i,-1]),start_nA=v[i,0],end_nA=v[i,-1],r2_log=r2[i],
                    ratio=ratio[i],slope=slope[i],exp_better=bool(rss_exp[i]<rss_lin[i]))
    def best(mask):
        ids=np.flatnonzero(mask)
        return detail(ids[r2[ids].argmax()]) if len(ids) else None
    return dict(windows=len(a),loose_count=int(loose.sum()),strict_count=int(strict.sum()),
                best=best(use&(slope>0)),best_loose=best(loose),best_strict=best(strict))
def replay(x,y):
    crossing=np.flatnonzero(abs(y)>=LIMIT)
    end=int(crossing[0]) if len(crossing) else len(y)
    hit=None
    if len(crossing):
        hit=dict(z=int(x[end]),observed_nA=y[end],previous_z=int(x[end-1]) if end else None,
                 previous_nA=y[end-1] if end else None)
    return dict(count=len(y),before_trip=end,first_trip=hit,
        windows={n:search(x[:end],y[:end],n) for n in (5,10,15,20,30)})
def main():
    result=dict(limit_nA=LIMIT,curves={},fixed_z_time_only={})
    for d in sorted(DATA.glob('IZ_20261228_*.csv')):
        m=np.loadtxt(d,delimiter=',',skiprows=1)
        x=m[:,0];y=m[:,2]
        assert np.isfinite(m[:,:3]).all() and (np.diff(x)>0).all()
        r=replay(x,y);result['curves'][d.stem]=r
        print(d.stem,r['first_trip'],[(n,a['loose_count'],a['strict_count']) for n,a in r['windows'].items()])
        if any(a['strict_count'] for a in r['windows'].values()):print('strict',[(n,a['best_strict']) for n,a in r['windows'].items() if a['strict_count']])
    d=ROOT.parent/'atomic_check'/'runs'/'fixed_20261228_230620_393272'/'current.csv'
    m=np.loadtxt(d,delimiter=',',skiprows=1)
    assert np.all(m[:,2:9]==[30768,30773,40000,32440,24817,3,0])
    # Decimate to ~51.5 ms with phase anchored at the first sample.
    t=(m[::5,1]-m[0,1])/1e3
    for n in (5,10,15,20,30):
        a=search(t,m[::5,12],n)
        result['fixed_z_time_only'][n]=a
        print('fixed time',n,a['loose_count'],a['strict_count'],a['best_loose'])
    (ROOT/'iz_replay.json').write_text(json.dumps(result,indent=2,allow_nan=False),'utf8')
if __name__=='__main__':main()
