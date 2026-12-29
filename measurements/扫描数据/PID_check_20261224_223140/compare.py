from pathlib import Path
import csv,sys,itertools,statistics
import numpy as np
d=Path(__file__).resolve().parent
sys.path.insert(0,str(d.parents[1]/'STM_Soft/PandaSTM-Windows'))
from tunneling import find_fit
summary=[]
for src in ['fine_223433','repeat_223657','window_223736']:
 with (d/(src+'.csv')).open() as f: rs=list(csv.DictReader(f))
 print(src,len(rs),rs[-1],max(int(r['gap_ms']) for r in rs))
 assert all([r[k] for k in ['x','y','pos','state','flags','sample']]==['33096','32440','-1992','0','25','32604'] for r in rs)
 for leg,group in itertools.groupby(rs,key=lambda r:r['leg']):
    group=list(group)
    if leg in ('end','base'):
        print(leg,np.mean([float(r['current_pA']) for r in group]))
        continue
    pts=[]
    for z,g in itertools.groupby(group,key=lambda r:int(r['z'])):
        v=list(g)
        if len(v)<(5 if leg in ['rise','return'] else 7):continue
        pts.append((z,statistics.median(float(r['current_pA']) for r in v[3:])/1000))
    if len(pts)<10:continue
    fit=find_fit(pts,1)
    z,y=np.array(pts).T
    x=(z-32768)/3276.8
    lo=y[(x>4.75)&(x<5.05)]*1000;hi=y[(x>5.52)&(x<5.75)]*1000
    med=lambda r:round(float(np.median(r)),3) if len(r) else None
    line=[src,leg,len(x),min(x),max(x),med(y*1000),med(lo),med(hi),round(med(hi)-med(lo),3) if len(lo) and len(hi) else None,bool(fit and fit.matched)]
    print(*line)
    summary.append(line)
with (d/'summary.csv').open('w',newline='') as f:
 w=csv.writer(f);w.writerow('file leg points minV maxV median_pA median_4.75_5.05_pA median_5.52_5.75_pA difference_pA matched'.split());w.writerows(summary)

