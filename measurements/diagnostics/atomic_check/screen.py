"""Offline HOPG candidate screening, with a command-space resolution audit.
Run on the original OpenSTM export folders. No simulated frames or interpolation.
"""
from pathlib import Path
import json,hashlib
import numpy as np
from scipy.signal import detrend
from candidate import analyze
HERE=Path(__file__).resolve().parent
DATA=HERE.parents[1]/'OpenSTM-H7'/'data'
# From 2026-12-28 GUI logs / export history, not inferred from the current.
# 22:45 is a byte-identical re-export. 22:52 uses the last recorded 5-code span.
SPANS={'222449':50,'222624':25,'222732':10,'224046':5,'224533':5,'224846':5,'225225':5}
def check(folder):
    stamp=folder.name.split('_')[-1]
    v=np.loadtxt(folder/'Current_nA.csv',delimiter=',')
    z=np.loadtxt(folder/'Z.csv',delimiter=',')
    h,w=v.shape
    out=dict(scan=folder.name,shape=list(v.shape),z_codes=[int(z.min()),int(z.max())],
             digest=hashlib.sha256(b''.join((folder/name).read_bytes() for name in ['ADC.csv','Z.csv','Current_nA.csv'])).hexdigest(),
             nominal_screen=analyze(v),span_codes=SPANS.get(stamp),independent_calibration=False,
             z_command_screen=analyze(z),row_median_removed_screen=analyze(v-np.median(v,axis=1)[:,None]))
    if stamp in SPANS:
        span=SPANS[stamp]
        ix=np.arange(h)*span//(h-1);iy=np.arange(w)*span//(w-1)
        n=span+1
        # With a negative sweep, C division truncates toward zero.
        ids=ix[:,None]*n+iy[None,:]
        count=np.bincount(ids.ravel())
        block=(np.bincount(ids.ravel(),weights=v.ravel())/count)
        out.update(unique_codes=[len(np.unique(ix)),len(np.unique(iy))],unique_pairs=len(count),
                   min_repeats=int(count.min()),max_repeats=int(count.max()),
                   variance_within_same_codes=float(np.var(v-block[ids])/np.var(v)),
                   command_grid_screen=analyze(block.reshape(n,n)))
        spec=np.mean(abs(np.fft.rfft(detrend(v,axis=1)*np.hanning(w),4096,axis=1))**2,axis=0)
        # Targeted comparison with 50 Hz band from stationary control, 4-group dwell.
        f=np.fft.rfftfreq(4096);sel=(f>.16)&(f<.19)
        peak=f[sel][np.argmax(spec[sel])]
        out['local_period_near_50Hz_points']=float(1/peak)
        out['band_share_0p16_0p19']=float(spec[sel].sum()/spec[1:].sum())
        # Sensitivity check only. Removing these temporal components can also
        # remove real spatial information, so it never establishes identity.
        phase=np.arange(w)*2*np.pi*50.037*.00351956
        basis=np.array([np.ones(w),np.sin(phase),np.cos(phase),np.sin(3*phase),np.cos(3*phase)]).T
        beta=np.linalg.lstsq(basis,v.T,rcond=None)[0]
        rem=v-(basis@beta).T
        out['dwell_model_removed_screen']=analyze(rem)
        out['dwell_model_within_row_fraction']=float(1-np.var(rem)/np.var(v-v.mean(axis=1)[:,None]))
    return out
def main():
    records=[];seen={}
    for p in sorted(DATA.glob('scan_20261228_*')):
        if not (p/'Current_nA.csv').is_file():continue
        r=check(p);r['duplicate_of']=seen.get(r['digest'])
        seen.setdefault(r['digest'],p.name);records.append(r)
        print(p.name,r['duplicate_of'],r['nominal_screen']['reason'],r.get('unique_pairs'),r.get('variance_within_same_codes'),r.get('band_share_0p16_0p19'))
    report=dict(limitations='Nominal pixel FFT assumes square spacing. Collapsing repeated coordinates loses time order and cannot eliminate drift. Insufficient grid size does not exclude loci below detection. No physical pitch inferred.',
                exports=len(records),unique_data=len(seen),records=records)
    (HERE/'screen.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf8')
if __name__=='__main__':main()
