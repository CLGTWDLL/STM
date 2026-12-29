import csv,statistics as st
from pathlib import Path
import numpy as np
from scipy.stats import t
d=Path(__file__).resolve().parent
with (d/'abba_224210.csv').open() as f:r=list(csv.DictReader(f))
print(len(r),r[-1])
print('max gap ms',max(int(a['gap_ms']) for a in r))
assert all([a[k] for k in ['x','y','z','pos','state','flags']]==['33096','32440','32768','-1992','0','25'] for a in r)
assert r[-1]['leg']=='end' and r[-1]['sample']=='32604'
rows=[]
for i in range(64):
 bins={-1:[],0:[],1:[]}
 for j,v in enumerate((1,-1,-1,1,0)):
    s=v*(-1)**i
    group=[a for a in r if a['leg']==f'{i}_{j}']
    assert len(group)==16 and all(int(a['sample'])==32768-164*s for a in group)
    bins[s].append(st.mean(float(a['current_pA']) for a in group[5:]))
 neg,zero,pos=[st.mean(bins[k]) for k in (-1,0,1)]
 rows.append([i,neg,zero,pos,pos-neg])
with (d/'abba_groups.csv').open('w',newline='') as f:
 w=csv.writer(f);w.writerow(['group','minus_pA','zero_pA','plus_pA','diff_pA']);w.writerows(rows)
a=np.array(rows)
print('means',a.mean(axis=0))
print('sd',a[:,-1].std(ddof=1))
print('by order',a[::2,-1].mean(),a[1::2,-1].mean())
for m in [1,4,8]:
 y=a[:,-1].reshape(-1,m).mean(axis=1)
 err=t.ppf(.975,len(y)-1)*y.std(ddof=1)/np.sqrt(len(y))
 print('size',m,'95%',y.mean()-err,y.mean()+err)
print('end',st.mean(float(a['current_pA']) for a in r if a['leg']=='end'))
