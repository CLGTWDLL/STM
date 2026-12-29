import csv,numpy as np
from pathlib import Path
import matplotlib.pyplot as plt
d=Path(__file__).resolve().parent
with (d/'step_summary.csv').open() as f: rows=list(csv.DictReader(f))
fig,axes=plt.subplots(4,3,sharex=True,sharey=True,figsize=(11.5,9),layout='constrained')
plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False})
for ax,pos in zip(axes.ravel(),range(-1992,-2004,-1)):
 for leg,title,c in [('up','升程','#027871'),('down','降程','#c85525')]:
    items=[a for a in rows if int(a['pos'])==pos and a['leg']==leg]
    if pos==-1992:f=d/f'fine_223433_{leg}.csv'
    elif items:f=d/(items[-1]['file'][:-4]+'_'+leg+'.csv')
    else:continue
    if f.exists():
        z,i=np.loadtxt(f,delimiter=',',skiprows=1).T
        x=(z-32768)/3276.8;y=i*1000
    else:
        with (d/items[-1]['file']).open() as fp:r=[q for q in csv.DictReader(fp) if q['leg']==leg and int(q['index'])>=2]
        x=(np.array([int(q['z']) for q in r])[::2]-32768)/3276.8;y=np.array([float(q['current_pA']) for q in r]).reshape(-1,2).mean(axis=1)
    ax.scatter(x,y,s=4,alpha=.17,color=c,edgecolors='none')
    ax.plot(x[4:-4],np.median(np.lib.stride_tricks.sliding_window_view(y,9),axis=1),lw=1.45,color=c,label=title)
 ax.set_xlim(0,8);ax.set_ylim(-80,0);ax.grid(axis='y',color='#e5edf0');ax.set_axisbelow(True)
 ax.set_title(str(pos)+('   断连，升程未完成' if pos==-2003 else ''),loc='left',fontfamily='Microsoft YaHei',color='#9e3428' if pos==-2003 else '#193245',fontsize=11)
axes[0,0].legend(ncol=2,frameon=False,loc='lower center',prop={'family':'Microsoft YaHei','size':9})
fig.supxlabel('Z 指令 (V)',fontsize=11,fontfamily='Microsoft YaHei')
fig.supylabel('等效电流 (pA)',fontsize=11,fontfamily='Microsoft YaHei')
fig.suptitle('石墨样品  |  +50.05 mV 偏压指令  |  电机计数和 I–Z 往返  |  9 点滑动中位数',fontsize=14,fontfamily='Microsoft YaHei')
fig.savefig(d/'motor_iz.png',dpi=124)
