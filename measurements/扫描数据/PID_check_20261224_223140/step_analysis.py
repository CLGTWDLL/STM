import csv,itertools,sys,statistics as st
from pathlib import Path
import numpy as np
d=Path(__file__).resolve().parent
sys.path.insert(0,str(d.parents[1]/'STM_Soft/PandaSTM-Windows'))
from tunneling import find_fit
with (d/'step_summary.csv').open('w',newline='') as out:
 w=csv.writer(out)
 w.writerow('file pos leg points lowZ_median_pA highZ_median_pA min_pA max_pA exp_match'.split())
 for f in sorted([*d.glob('one_??????.csv'),*d.glob('quick_??????.csv')],key=lambda f:f.stem[-6:]):
    with f.open() as p:r=list(csv.DictReader(p))
    if not r:continue
    print(f.name,len(r),'final',[(k,r[-1][k]) for k in ['leg','pos','z','state']],'max gap',max(int(q['gap_ms']) for q in r))
    for leg,g in itertools.groupby(r,key=lambda q:q['leg']):
        a=list(g)
        if leg not in ('up','down'):
            print(leg,len(a),round(st.median(float(q['current_pA']) for q in a[3:]),2),'moving frames',sum(q['state']=='1' for q in a))
            continue
        pts=[]
        for z,gg in itertools.groupby(a,key=lambda q:int(q['z'])):
            vals=[float(q['current_pA']) for q in gg if int(q['index'])>=(2 if f.stem.startswith('quick') else 3)]
            if len(vals)>=(1 if f.stem.startswith('quick') and leg=='down' else 2):pts.append((z,st.median(vals)/1000))
        if len(pts)<10:continue
        z,y=np.array(pts).T;y*=1000
        fit=find_fit(pts,1)
        med=lambda y:round(float(np.median(y)),2) if len(y) else None
        line=[f.name,a[-1]['pos'],leg,len(pts),med(y[z<34407]),med(y[z>57344]),round(float(y.min()),2),round(float(y.max()),2),bool(fit and fit.matched)]
        print(*line);w.writerow(line)
        if r[-1]['leg']=='end':
            with (d/(f.stem+'_'+leg+'.csv')).open('w',newline='') as dest:
                writer=csv.writer(dest);writer.writerow(['z','nA']);writer.writerows(pts)

