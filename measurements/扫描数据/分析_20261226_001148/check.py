import numpy as np
from pathlib import Path
out=Path(__file__).resolve().parent
d=out.parent/'scan_20261226_001148'
def read(d,n):return np.loadtxt(d/(n+'.csv'),delimiter=',')
a,z=[read(d,n) for n in ['ADC','Z']]
def volts(m):return (m-32768)*12.288/32768
def current(m):return -10*(volts(m)+0.000532416666666)
i=current(a)
v=volts(a)
def cor(a,b):return np.corrcoef(a.ravel(),b.ravel())[0,1]
def res(m):return m-m.mean(1,keepdims=True)

old=d.parent/'scan_20261224_213223'
prev=d.parent/'scan_20261225_233609'
for src in [old,prev,d]:
 meta=src.with_suffix('.txt').read_text(encoding='utf-8-sig')
 assert '±12.288 V' in meta and 'b87e48814000b87e488140000400' in meta
 m=current(read(src,'ADC'));zz=read(src,'Z')
 assert m.shape==zz.shape==(64,64)
 print(src.name,'nA mean/sd/min/max',m.mean(),m.std(),m.min(),m.max(),'count |I|>=3',np.sum(abs(m)>=3),'Z',zz.min(),zz.max())
 assert np.all(np.isfinite(m))
print('min/max volts',v.min(),v.max(),'argmax I (row,col)',np.array(np.unravel_index(i.argmax(),i.shape))+1)
print('row variance share',i.mean(1).var()/i.var(),'corr adjacent rows after demeaning',cor(res(i)[1:],res(i)[:-1]))
np.savetxt(out/'current_nA.csv',i,delimiter=',',fmt='%.7f')
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
ink='#142f48';muted='#425d77';teal='#007873';red='#b73f1f'
plt.rcParams.update({'font.family':font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name(),'axes.unicode_minus':False,'font.size':11,'text.color':ink,'axes.labelcolor':muted,'axes.edgecolor':'#b2c3cc','xtick.color':muted,'ytick.color':muted,'axes.spines.right':False,'axes.spines.top':False})
f=plt.figure(figsize=(12,7.6))
f.text(.061,.921,'固定 Z 扫描   /   4096 个像素的等效电流均超过此前的 3 nA 阈值',fontsize=18,weight='bold')
f.text(.061,.857,'2026-12-26   00:11:48     •     64 × 64     •     每像素 4 组     •     ADC ±12.288 V     •     全帧 Z 指令为 32768 码（0 V）',fontsize=11.4,color=muted)
ax=f.add_axes([.072,.373,.29,.458])
im=ax.imshow(i,extent=(.5,64.5,64.5,.5),interpolation='nearest',cmap='magma',vmin=28,vmax=86)
ax.set(xticks=[1,16,32,48,64],yticks=[1,9,16,32,48,64],xlabel='Y 列（快轴）',ylabel='X 行（慢轴）')
ax.scatter([1],[9],s=135,facecolors='none',edgecolors='#94ffe8',lw=1.7,clip_on=False)
f.colorbar(im,cax=f.add_axes([.374,.373,.014,.458]),label='等效电流 / nA',ticks=[30,40,50,60,70,80])
ax=f.add_axes([.534,.373,.416,.43])
ax.axhspan(-3,3,color='#fbe6dd')
ax.axhline(3,color=red,ls='--',lw=1)
ax.text(1.53,5,'此前保护阈值 +3 nA',color=red,fontsize=10)
for k,src in enumerate([old,prev,d]):
 m=current(read(src,'ADC'));low,high=m.min(),m.max()
 ax.vlines(k,low,high,lw=3,color=teal)
 ax.scatter(k,m.mean(),s=56,color=ink,zorder=3)
 ax.text(k+.08,m.mean(),f'{m.mean():+.2f}',va='center',fontsize=11,color=ink,weight='bold')
ax.set(xticks=[0,1,2],xticklabels=['12/24  21:32','12/25  23:36','12/26  00:11'],xlim=(-.38,2.56),ylim=(-7,90),ylabel='等效电流 / nA')
ax.set_title('同量程扫描对比   ·   圆点为均值，竖线为全范围',fontsize=11,loc='left',pad=8,weight='bold')
ax.grid(axis='y',lw=.5,color='#dce6e9')
ax=f.add_axes([.077,.106,.873,.153])
for k,c in [(7,'#8b9eae'),(9,teal),(8,red)]:ax.plot(np.arange(1,65),i[k],lw=1.7,color=c,label=f'第 {k+1} 行')
ax.set(xlim=(1,64),ylim=(20,90),xticks=[1,8,16,24,32,40,48,56,64],ylabel='等效电流 / nA',yticks=[30,50,70,90])
ax.set_xlabel('Y 列',labelpad=-1)
ax.legend(loc='upper right',ncol=3,frameon=False)
ax.grid(axis='y',color='#dce6e9')
f.text(.06,.015,'圆圈标记第 9 行第 1 列峰值。按 100 MΩ 反相前放和 H2 接地标定换算。文件没有记录偏压和前放状态，无法单凭扫描确定电流来源。',fontsize=10,color=muted)
for name,dpi in [('diagnosis',165),('preview',85)]:f.savefig(out/(name+'.png'),dpi=dpi)

