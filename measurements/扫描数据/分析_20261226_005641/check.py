import numpy as np
from pathlib import Path
out=Path(__file__).resolve().parent
src=out.parent/'scan_20261226_005641'
assert '±12.288 V' in src.with_suffix('.txt').read_text(encoding='utf-8-sig')
a,z=[np.loadtxt(src/(n+'.csv'),delimiter=',') for n in ['ADC','Z']]
assert a.shape==z.shape==(64,64) and np.all(z==32768)
i=(32768-a)*.00375-.00532416666666
r=i-i.mean(1,keepdims=True)
np.savetxt(out/'current_nA.csv',i,fmt='%.6f',delimiter=',')
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
ink='#18334A'; teal='#007670'; red='#bd3e1a'
plt.rcParams.update({'font.family':font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name(),'axes.unicode_minus':False,'font.size':10,'text.color':ink,'axes.labelcolor':ink,'axes.edgecolor':'#b8c8ce','xtick.color':ink,'ytick.color':ink,'axes.spines.right':False,'axes.spines.top':False})
fig=plt.figure(figsize=(11.6,7.15))
fig.text(.075,.93,'00:56:41   /   固定 Z 扫描，60.4% 的像素超过 3 nA',weight='bold',fontsize=17)
fig.text(.075,.88,'2026-12-26     •     64 × 64     •     Z 指令 32768 码     •     按 100 MΩ 换算     •     电流均值 4.27 nA，中位数 3.61 nA',fontsize=11)
for x,m,title,lim,cmap,label in [(.06,i,'等效电流  /  全范围',(.74,18.19),'magma','nA'),(.55,r,'逐行减去均值  /  仅用于诊断',(-4,4),'RdBu_r','偏差 / nA')]:
 ax=fig.add_axes([x,.418,.342,.38])
 im=ax.imshow(m,interpolation='nearest',cmap=cmap,vmin=lim[0],vmax=lim[1],extent=(.5,64.5,64.5,.5))
 ax.set(xticks=[1,16,32,48,64],yticks=[1,16,32,48,64],xlabel='Y 列（快轴）',ylabel='X 行（慢轴）')
 ax.set_title(title,loc='left',pad=8,weight='bold',fontsize=11)
 fig.colorbar(im,cax=fig.add_axes([x+.31,.418,.012,.38]),label=label,extend='both' if x>.5 else 'neither')
 if x<.5:ax.scatter([5],[58],s=97,facecolors='none',edgecolors='#49ffff',lw=1.5)
ax=fig.add_axes([.077,.104,.865,.18])
for j,c in zip([26,27,28],[teal,red,'#5461ab']):
 ax.plot(np.arange(1,65),i[j-1],lw=1.5,label=f'第 {j} 行',color=c)
ax.axhline(3,color=ink,ls='--',lw=.9)
ax.set(xlim=(1,64),xlabel='Y 列（快轴）',ylabel='等效电流 / nA',xticks=[1,8,16,24,32,40,48,56,64],ylim=(0,20))
ax.set_title('相邻三行对比',loc='left',fontsize=11,weight='bold')
ax.legend(frameon=False,loc='upper right',ncol=3)
fig.savefig(out/'diagnosis.png',dpi=117)
