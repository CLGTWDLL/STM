import csv,numpy as np
from pathlib import Path
import matplotlib.pyplot as plt
d=Path(__file__).resolve().parent
plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#b7c4cc','text.color':'#183749','axes.labelcolor':'#183749','xtick.color':'#416070','ytick.color':'#416070'})
with (d/'online_230059.csv').open() as f:r=list(csv.DictReader(f))[-800:]
t=np.array([int(q['ms']) for q in r]);t=(t-t[0])/1000.
raw=np.array([float(q['raw_pA']) for q in r])
filt=np.array([float(q['current_pA']) for q in r])
def fit(f,y):
 A=np.column_stack([np.ones(len(t)),np.sin(2*np.pi*f*t),np.cos(2*np.pi*f*t)])
 return np.linalg.norm(np.linalg.lstsq(A,y,rcond=None)[0][1:])
freq=np.linspace(49.8,50.2,101)
print(max((fit(h,raw),h) for h in freq),raw.std(),filt.std(),abs(raw).max())
fig,axes=plt.subplots(2,1,figsize=(10,6.6),layout='constrained')
for ax in axes:ax.grid(axis='y',color='#e5edf0');ax.set_axisbelow(True)
a,b=axes
a.scatter(t,raw,s=5,alpha=.6,color='#1e6b91',label='原始样本')
a.plot(t,filt,color='#d4571a',lw=1.3,label='空闲滤波')
a.set(xlabel='时间 (s)',ylabel='等效电流 (pA)',xlim=(0,t.max()))
a.legend(ncol=2,loc='upper right',frameon=False)
a.set_title('插电，Z 指令 0 V，样品偏压指令 +50.05 mV  |  93 Hz 遥测',loc='left',fontsize=12)
with (d/'ac_summary.csv').open() as f:a1=list(csv.DictReader(f))
for q in a1:
 if q['leg']!='up' or int(q['points'])<206:continue
 p=d/(q['file'][:-4]+'_up.csv')
 if not p.exists():continue
 z,i=np.loadtxt(p,delimiter=',',skiprows=1).T
 b.plot((z[5:-5]-32768)/3276.8,np.median(np.lib.stride_tricks.sliding_window_view(i*1000,11),axis=1),lw=1.4,label=q['pos'])
b.set(xlim=(0,8),ylim=(-85,0),ylabel='等效电流 (pA)',xlabel='Z 指令 (V)')
b.legend(ncol=8,loc='lower left',title='重启后电机计数',frameon=False)
b.set_title('固定偏压的 I–Z 升程  |  11 点滑动中位数',loc='left',fontsize=12)
fig.savefig(d/'ac_check.png',dpi=128)
