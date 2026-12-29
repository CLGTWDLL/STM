from pathlib import Path
import numpy as np,csv
import matplotlib.pyplot as plt
d=Path(__file__).resolve().parent
plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#b7c4cc','text.color':'#183749','axes.labelcolor':'#183749','xtick.color':'#416070','ytick.color':'#416070'})
fig,axs=plt.subplots(2,2,figsize=(10,6.4),sharex=True,sharey=True,layout='constrained')
with (d/'ac_summary.csv').open() as f:items=list(csv.DictReader(f))
for ax,pos in zip(axs.ravel(),(-5,-6,-7,-8)):
 a=next(q for q in items if int(q['pos'])==pos)
 with (d/a['file']).open() as f:rs=list(csv.DictReader(f))
 assert len(rs)==1714 and all(all(r[k]==v for k,v in zip(['x','y','sample','flags'],['32768','32768','32604','25'])) for r in rs)
 assert rs[-1]['z']=='32768' and rs[-1]['state']=='0' and int(rs[-1]['pos'])==pos
 assert set(int(q['pos']) for q in rs)=={pos,pos+1}
 print(pos, max(int(r['gap_ms']) for r in rs),max(abs(float(r['raw_pA'])) for r in rs),np.mean([float(r['current_pA']) for r in rs[-65:]]))
 for leg,title,c in [('up','升程','#007779'),('down','降程','#bd5225')]:
    z,i=np.loadtxt(d/(a['file'][:-4]+'_'+leg+'.csv'),delimiter=',',skiprows=1).T
    x=(z-32768)/3276.8;y=i*1000
    ax.scatter(x,y,s=6,alpha=.19,color=c,edgecolors='none')
    ax.plot(x[4:-4],np.median(np.lib.stride_tricks.sliding_window_view(y,9),axis=1),lw=1.6,color=c,label=title)
 ax.set_xlim(0,8);ax.set_ylim(-85,0);ax.grid(axis='y',color='#e5edf0');ax.set_axisbelow(True)
 ax.set_title('计数 '+str(pos),loc='left',fontsize=11)
axs[0,0].legend(ncol=2,loc='lower center',frameon=False)
fig.supxlabel('Z 指令 (V)',fontsize=11)
fig.supylabel('等效电流 (pA)',fontsize=11)
fig.suptitle('插电复测  |  样品偏压指令 +50.05 mV  |  停留点与 9 点滑动中位数',fontsize=13)
fig.savefig(d/'ac_5_8.png',dpi=132)
