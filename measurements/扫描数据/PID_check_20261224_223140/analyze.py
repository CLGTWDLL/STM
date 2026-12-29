from pathlib import Path
from statistics import median,mean,stdev
import csv,sys,itertools
import numpy as np
d=Path(__file__).resolve().parent
sys.path.insert(0,str(d.parents[1]/'STM_Soft/PandaSTM-Windows'))
from tunneling import find_fit
f=sorted(d.glob('fine_??????.csv'))[-1]
with f.open() as src: rows=list(csv.DictReader(src))
print(f.name,len(rows),rows[-1])
print('max gap',max(int(r['gap_ms']) for r in rows))
for leg in ['base','up','down','end']:
 rs=[r for r in rows if r['leg']==leg]
 if not rs: continue
 a=[float(r['current_pA']) for r in rs]
 print(leg,len(a),'mean std min max',mean(a),stdev(a),min(a),max(a))
 if leg not in ('up','down'):continue
 pts=[]
 for z,g in itertools.groupby(rs,key=lambda r:int(r['z'])):
    v=list(g)
    if len(v)<7: continue
    pts.append((z,median(float(r['current_pA']) for r in v[3:])/1000))
 if len(pts)<10:continue
 fit=find_fit(pts,1)
 x,y=np.array(pts).T
 print(leg,len(pts),x.min(),x.max(),'median, low0.5, high0.5, min, max pA',np.array([np.median(y),np.median(y[x<34407]),np.median(y[x>57344]) if x.max()>57344 else 0,y.min(),y.max()])*1000,'match',fit and fit.matched,fit)
 if rows[-1]['leg']=='end':
    with (d/(f.stem+'_'+leg+'.csv')).open('w',newline='') as dest:
        w=csv.writer(dest);w.writerow(['z','nA']);w.writerows(pts)

