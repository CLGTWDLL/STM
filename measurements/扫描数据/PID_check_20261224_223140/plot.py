import numpy as np, matplotlib.pyplot as plt
from pathlib import Path
import csv
d=Path(__file__).resolve().parent
plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#bcc9cf','text.color':'#183749','axes.labelcolor':'#183749','xtick.color':'#416070','ytick.color':'#416070'})
fig,axes=plt.subplots(2,1,figsize=(10.4,6.8),height_ratios=[1.2,1],layout='constrained')
a,b=axes
for ax in axes:ax.grid(axis='y',color='#e5edf0');ax.set_axisbelow(True)
for lab,title,color in [('up','升程','#147b82'),('down','降程','#b55422')]:
 z,i=np.loadtxt(d/('fine_223433_'+lab+'.csv'),delimiter=',',skiprows=1).T
 x=(z-32768)/3276.8;y=1000*i
 a.scatter(x,y,s=4,alpha=.25,color=color,edgecolors='none')
 a.plot(np.convolve(x,np.ones(19)/19,'valid'),np.median(np.lib.stride_tricks.sliding_window_view(y,19),axis=1),label=title+'  '+str(len(y))+' 点',color=color,lw=1.9)
a.legend(ncol=2,loc='lower left',frameon=False)
a.set(xlim=(-.03,8.03),ylim=(-80,0),xlabel='Z 指令 (V)',ylabel='等效电流 (pA)')
a.set_title('固定偏压 +50.05 mV  |  电机计数 −1992  |  实测点及 19 点滑动中位数',loc='left',fontsize=12,pad=10)
with (d/'fine_223433.csv').open() as f:
 r=list(csv.DictReader(f))
t=(np.array([int(q['ms']) for q in r])-int(r[0]['ms']))/1000
i=np.array([float(q['current_pA']) for q in r])
z=(np.array([int(q['z']) for q in r])-32768)/3276.8
c=b.twinx()
b.plot(t,i,color='#6197ae',lw=.45,alpha=.38)
b.plot(t[50:-50],np.median(np.lib.stride_tricks.sliding_window_view(i,101),axis=1),color='#15506c',lw=1.5)
c.plot(t,z,lw=1.5,color='#b55422',ls='--')
b.set(xlim=(0,t[-1]),ylim=(-80,0),xlabel='设备时间 (s)',ylabel='等效电流 (pA)')
c.set(ylim=(-.2,9));c.set_ylabel('Z 指令 (V)',color='#b55422')
b.set_title('按时间排列  |  蓝线为电流及约 1 秒滑动中位数，橙色虚线为 Z 指令',loc='left',fontsize=12,pad=10)
fig.savefig(d/'fine_223433.png',dpi=160)
