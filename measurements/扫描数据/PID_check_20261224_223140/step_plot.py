import numpy as np,csv
from pathlib import Path
import matplotlib.pyplot as plt
d=Path(__file__).resolve().parent
with (d/'step_summary.csv').open() as f: rows=list(csv.DictReader(f))
chosen={}
for r in rows:
 if r['leg']=='down' and int(r['points'])>=410 and (d/(r['file'][:-4]+'_down.csv')).exists():
    chosen[r['pos']]=r['file'][:-4]
plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#b7c4cc','text.color':'#183749','axes.labelcolor':'#183749','xtick.color':'#416070','ytick.color':'#416070'})
fig,axes=plt.subplots(len(chosen),1,sharex=True,sharey=True,squeeze=False,figsize=(9,1.9*len(chosen)+1.05),layout='constrained')
for ax,(pos,src) in zip(axes.ravel(),chosen.items()):
 for leg,title,color in [('up','升程','#00867d'),('down','降程','#c05624')]:
    z,i=np.loadtxt(d/(src+'_'+leg+'.csv'),delimiter=',',skiprows=1).T
    x=(z-32768)/3276.8; y=1000*i
    ax.scatter(x,y,s=4,alpha=.23,color=color,edgecolors='none')
    ax.plot(x[5:-5],np.median(np.lib.stride_tricks.sliding_window_view(y,11),axis=1),lw=1.5,label=title,color=color)
 ax.grid(axis='y',color='#e5edf0');ax.set_axisbelow(True)
 ax.set_ylabel('电流 (pA)')
 ax.set_xlim(0,8);ax.set_ylim(min(-85,ax.get_ylim()[0]),max(0,ax.get_ylim()[1]))
 ax.text(.015,.83,'电机计数 '+pos,transform=ax.transAxes,weight='bold')
axes[0,0].legend(ncol=2,loc='upper right',frameon=False)
axes[-1,0].set_xlabel('Z 指令 (V)')
fig.suptitle('石墨样品  |  偏压指令 +50.05 mV  |  停留点和 11 点滑动中位数',fontsize=13)
fig.savefig(d/'motor_iz.png',dpi=140)
