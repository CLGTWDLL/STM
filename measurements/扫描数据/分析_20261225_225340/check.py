import numpy as np
from pathlib import Path
out=Path(__file__).resolve().parent
d=out.parent/'scan_20261225_225340'
a,z=[np.loadtxt(d/(n+'.csv'),delimiter=',') for n in ('ADC','Z')]
m=(a-32768)*1.5625+3.07899305556
v=(z-32768)/3276.8
def cor(a,b):return np.corrcoef(a.ravel(),b.ravel())[0,1]
def res(a):return a-a.mean(1,keepdims=True)

from scipy.ndimage import uniform_filter1d
import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
assert m.shape==v.shape==(128,128) and m.min()>0
u=np.log1p(m/1.5625)
k=.05*524287/np.log(32769)/3276.8
print('corr, pixel and row',cor(m,v),cor(m.mean(1),v.mean(1)))
for s in [slice(65,70),slice(73,78),slice(79,84)]: print(s,m[s].mean(),v[s].mean())
print('nominal P change, observed Z difference',k*(u[65:70].mean()-u[73:78].mean()),v[73:78].mean()-v[65:70].mean())
F=uniform_filter1d(m.ravel(),21)
G=uniform_filter1d(v.ravel(),21)
for j,e in np.flatnonzero(np.diff(np.r_[False,F<34,False])).reshape(-1,2):
 if e-j<6:continue
 print((j//128+1,j%128+1),((e-1)//128+1,(e-1)%128+1),e-j,m.ravel()[j:e].mean(),v.ravel()[j:e].mean())
ink='#17324a'; muted='#466078'; teal='#007e81'; red='#b94720'
plt.rcParams.update({'font.family':font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name(),'axes.unicode_minus':False,'font.size':11,'text.color':ink,'axes.labelcolor':muted,'axes.edgecolor':'#b2c3cc','xtick.color':muted,'ytick.color':muted,'axes.spines.right':False,'axes.spines.top':False})
f=plt.figure(figsize=(12.3,9.4))
f.text(.066,.94,'横带如何形成   /   电流幅值降低时，Z 命令同步升高',fontsize=19,weight='bold')
f.text(.066,.897,'2026-12-25   22:53:40     •     128 × 128     •     每像素 10 组     •     每行固定 X，按 Y 从左向右采集，再回到下一行左端',fontsize=11,color=muted)
for x,q,t,c in [(.105,m,'等效电流幅值  /  pA','viridis'),(.565,v,'Z 命令电压  /  V','magma')]:
 ax=f.add_axes([x,.502,.255,.334])
 im=ax.imshow(q,interpolation='nearest',cmap=c,extent=(.5,128.5,128.5,.5))
 ax.set_title(t,weight='bold',loc='left',fontsize=13,pad=9)
 ax.set(xticks=[1,32,64,96,128],yticks=[1,35,74,100,122],xlabel='Y 列',ylabel='X 行')
 for row in [8,35,75,122]:
  ax.scatter(-3,row,marker='>',color=red,s=33,clip_on=False)
 ax.tick_params(axis='y',pad=9)
 f.colorbar(im,cax=f.add_axes([x+.27,.502,.013,.334]))
f.text(.069,.406,'展开第 69–81 行   /   同一段低电流持续跨过多个换行点',weight='bold',fontsize=13)
f.text(.069,.37,'竖线表示换行。浅色为原始像素，深色为连续 21 像素滑动平均，仅用于显示。横坐标为行号，行内从左到右。',fontsize=10.5,color=muted)
x=np.arange(m.size)/128+1
for base,q,sm,label,c in [(.229,m,F,'幅值 / pA',teal),(.087,v,G,'Z 命令 / V',red)]:
 ax=f.add_axes([.105,base,.828,.122])
 ax.plot(x,q.ravel(),color=c,alpha=.2,lw=.75)
 ax.plot(x,sm,color=c,lw=1.7)
 ax.set_xlim(69,82)
 for n in range(69,83):ax.axvline(n,color='#b0c2cb',lw=.6)
 ax.set_xticks(np.arange(69,82)+.5,labels=list(range(69,82)))
 ax.tick_params(axis='x',labelbottom=base<.2,length=0)
 ax.set_ylabel(label)
 ax.axvspan(73+89/128,79+4/128,color='#fae0bd',alpha=.35,zorder=-2)
f.text(.07,.018,'浅橙区为滑动平均低于 34 pA 的最长一段，约从第 73 行第 90 列延续到第 79 行第 4 列。该阈值用于标示横带。',color=muted,fontsize=10)
for n,dpi in [('raster',165),('preview',85)]:f.savefig(out/(n+'.png'),dpi=dpi)

