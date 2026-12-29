import numpy as np
from pathlib import Path
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
out=Path(__file__).resolve().parent
def read(t):
 d=out.parent/('scan_20261226_'+t)
 assert '±12.288 V' in d.with_suffix('.txt').read_text(encoding='utf-8-sig')
 a,z=[np.loadtxt(d/(n+'.csv'),delimiter=',') for n in ['ADC','Z']]
 assert a.shape==z.shape==(64,64) and np.all(z==32768)
 return -(a-32768)*.00375-.00532416667
a,b=map(read,['001148','001444'])
def rem(a):return a-a.mean(1,keepdims=True)
ink='#17314a'
plt.rcParams.update({'font.family':font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name(),'axes.unicode_minus':False,'font.size':10,'text.color':ink,'axes.labelcolor':ink,'axes.edgecolor':'#a3b3bf','xtick.color':ink,'ytick.color':ink,'axes.spines.right':False,'axes.spines.top':False})
f=plt.figure(figsize=(11.4,6.85))
f.text(.07,.925,'00:14:44   /   电流下降，但全帧仍超过 3 nA',fontsize=17,weight='bold')
f.text(.07,.868,'2026-12-26     •     64 × 64     •     全帧 Z 指令 32768 码     •     按 100 MΩ 换算     •     亮度变化中 89.9% 来自行均值变化',fontsize=11)
for x,m,title,lim,cmap,label in [(.07,b,'原始电流图', (6,15.1),'viridis','等效电流 / nA'),(.565,rem(b),'逐行减均值后（仅供诊断）',(-1.6,1.6),'RdBu_r','电流偏差 / nA')]:
 ax=f.add_axes([x,.397,.342,.377])
 im=ax.imshow(m,interpolation='nearest',cmap=cmap,vmin=lim[0],vmax=lim[1],extent=(.5,64.5,64.5,.5))
 ax.set(xticks=[1,16,32,48,64],yticks=[1,16,32,48,64],xlabel='Y 列',ylabel='X 行')
 ax.set_title(title,loc='left',pad=8,weight='bold',fontsize=11)
 f.colorbar(im,cax=f.add_axes([x+.31,.397,.012,.377]),label=label,extend='both' if x>.5 else 'neither')
ax=f.add_axes([.07,.095,.869,.184])
r=np.arange(1,65)
ax.fill_between(r,b.min(1),b.max(1),color='#c6e6e2',label='行内范围')
ax.plot(r,b.mean(1),color='#006e6b',label='行均值')
ax.axhline(3,color='#bb4523',ls='--',label='此前保护值')
ax.set(xticks=[1,8,16,24,32,40,48,56,64],xlim=(1,64),ylim=(1.5,16),yticks=[3,6,9,12,15],xlabel='扫描行号',ylabel='等效电流 / nA')
ax.legend(ncol=3,frameon=False,loc='lower right',bbox_to_anchor=(1,.08))
f.savefig(out/'diagnosis.png',dpi=130)
