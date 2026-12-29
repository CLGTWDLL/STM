import csv,numpy as np
from pathlib import Path
d=Path(__file__).resolve().parent
with (d.parent/'power_IZ_20261224_221852.csv').open(encoding='utf-8-sig') as fp: old=list(csv.reader(fp))[-8:]
out=[]
for j,line in enumerate(old):
 with (d.parent/line[1]).open(encoding='utf-8-sig') as f:r=list(csv.DictReader(f))[10:]
 t=np.array([int(a['ms']) for a in r])/1000.;t-=t[0]
 def cur(key):return (32768-np.array([float(a[key]) for a in r]))*1.5625
 raw=cur('raw');filt=cur('measured')
 def fit(freq,y):
    M=np.column_stack([np.ones(len(t)),np.sin(2*np.pi*freq*t),np.cos(2*np.pi*freq*t)])
    u=np.linalg.lstsq(M,y,rcond=None)[0]
    return np.linalg.norm(u[1:])
 peak,f=max((fit(q,raw),q) for q in np.linspace(49.8,50.2,201))
 out.append(['AC' if j<4 else 'battery',line[1],line[2],round(f,3),peak,fit(f,filt),np.std(raw,ddof=1),np.std(filt,ddof=1)])
with (d/'noise_check.csv').open('w',newline='') as fp:
 w=csv.writer(fp);w.writerow('power file Hz peak_Hz raw_peak_pA idle_at_same_frequency_pA raw_sd_pA idle_sd_pA'.split());w.writerows(out)
for r in [out[:4],out[4:]]:print(r[0][0],np.mean([a[4:] for a in r],axis=0))
print('z',(51328-32768)/3276.8)
