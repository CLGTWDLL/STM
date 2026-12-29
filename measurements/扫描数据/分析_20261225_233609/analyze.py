import numpy as np
from pathlib import Path
out=Path(__file__).resolve().parent
d=out.parent/'scan_20261225_233609'
def read(d,n):return np.loadtxt(d/(n+'.csv'),delimiter=',')
a,z=[read(d,n) for n in ['ADC','Z']]
i=(a-32768)*3.75+5.32416666666
v=(z-32768)/3276.8
def cor(a,b):return np.corrcoef(a.ravel(),b.ravel())[0,1]
def res(a):return a-a.mean(1,keepdims=True)
def top(m,k=7):
 f=np.fft.fftshift(np.fft.fft2(m-m.mean()))/m.size
 x,y=np.indices(m.shape)-32
 f[(y<0)|((y==0)&(x<=0))]=0
 return [(int(b-32),int(c-32),round(float(2*abs(f[b,c])),4),round(float(200*abs(f[b,c])**2/m.var()),2))for b,c in zip(*np.unravel_index(np.argsort(-abs(f).ravel())[:k],m.shape))]
x=np.arange(64)
def model(m, freq):
 p=2*np.pi*freq*x
 D=np.stack([np.ones_like(x),np.sin(p),np.cos(p),np.sin(2*p),np.cos(2*p)],axis=1)
 B=np.linalg.lstsq(D,m.T,rcond=None)[0].T
 return np.hypot(B[:,1],B[:,2]),np.hypot(B[:,3],B[:,4]),m-B[:,1:]@D[:,1:].T
amp,h,rem=model(i,.2)

assert i.shape==v.shape==(64,64) and np.all(i>0)
assert '±12.288 V' in d.with_suffix('.txt').read_text(encoding='utf-8-sig')
assert np.array_equal(a,read(d,'ADC_view')) and np.array_equal(z,read(d,'Z_view'))
za,zh,zrem=model(v,.2)
print('current magnitude mean/sd pA, Z V mean/sd, corr',i.mean(),i.std(),v.mean(),v.std(),cor(i,v))
for sl in (slice(0,55),slice(55,None)):
 print('mean/std pA, fundamental/harmonic amplitude, residual std, variance fraction removed, Z amplitude V',i[sl].mean(),i[sl].std(),amp[sl].mean(),h[sl].mean(),rem[sl].std(),1-rem[sl].var()/i[sl].var(),za[sl].mean())
print('remaining adjacent row r',cor(res(rem)[1:],res(rem)[:-1]))
print('peaks',top(i),top(rem))
np.savetxt(out/'row_stats.csv',np.c_[x+1,i.mean(1),i.std(1),amp,h,rem.std(1),v.mean(1),za,zh],fmt='%.6f',delimiter=',',header='row,mean_absI_pA,std_absI_pA,amp5_pA,amp2p5_pA,resid_std_pA,Zcmd_V,amp5_V,amp2p5_V',comments='')
np.savetxt(out/'diagnostic_only_pA.csv',rem,delimiter=',',fmt='%.5f')
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
ink='#17324a'; muted='#466078'; teal='#007e81'; red='#b94720'
plt.rcParams.update({'font.family':font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name(),'axes.unicode_minus':False,'font.size':10.5,'text.color':ink,'axes.labelcolor':muted,'axes.edgecolor':'#b2c3cc','xtick.color':muted,'ytick.color':muted,'axes.spines.right':False,'axes.spines.top':False})
f=plt.figure(figsize=(13.6,8.8))
f.text(.054,.935,'STM  /  第 56 行起，周期条纹明显减弱，平均电流幅值基本不变',weight='bold',fontsize=20)
f.text(.055,.886,'2026-12-25   23:36:09     •     64 × 64 像素     •     X、Y 命令约 ±0.10 V     •     每点 4 组     •     ADC 量程 ±12.288 V',color=muted,fontsize=11.5)
for left,m,t,c,lo,hi,ticks in [
 (.056,i,'原始电流幅值 / pA','viridis',100,1170,[100,350,600,850,1100]),
 (.366,v,'原始 Z 命令 / V','magma',-.1,2.33,[0,.5,1,1.5,2]),
 (.676,rem,'去除两项周期分量后 / pA','viridis',100,1170,[100,350,600,850,1100])]:
 ax=f.add_axes([left,.49,.208,.3215])
 im=ax.imshow(m,interpolation='nearest',extent=(.5,64.5,64.5,.5),cmap=c,vmin=lo,vmax=hi)
 ax.set(xticks=[1,16,32,48,64],yticks=[1,16,32,48,56,64],xlabel='Y 列')
 if left<.1:ax.set_ylabel('X 行')
 ax.set_title(t,loc='left',fontsize=12.5,weight='bold',pad=10)
 ax.scatter(66,55.5,marker='<',s=44,color=red,clip_on=False)
 f.colorbar(im,cax=f.add_axes([left+.224,.49,.011,.3215]),ticks=ticks)
def graph(left,title,ylabel):
 ax=f.add_axes([left,.139,.382,.217])
 ax.set_title(title,loc='left',fontsize=12.5,weight='bold',pad=10)
 ax.set_ylabel(ylabel)
 ax.grid(axis='y',lw=.6,color='#d6e1eb')
 return ax
ax=graph(.074,'每行的 5 像素周期分量','拟合峰值 / pA')
ax.axvspan(55.5,64.5,color='#fee7d3')
ax.plot(x+1,amp,color=teal,lw=1.6,marker='.',ms=4)
ax.set(xlabel='X 行',xlim=(.5,64.5),ylim=(0,290),xticks=[1,8,16,24,32,40,48,56,64])
ax.text(4,48,'前 55 行平均 195.6 pA',color=teal)
ax.text(59.9,129,'后 9 行\n20.4 pA',color=red,ha='center',fontsize=9)
ax=graph(.557,'快轴频谱对比','均方根谱幅 / pA')
for sl,c,t in [(slice(0,55),teal,'第 1–55 行'),(slice(55,None),red,'第 56–64 行')]:
 spec=np.sqrt(np.mean(abs(np.fft.rfft(res(i[sl]),n=6400,axis=1)/32)**2,axis=0))
 ax.plot(np.fft.rfftfreq(6400,.004),spec,color=c,label=t,lw=1.65)
ax.set(xlim=(0,125),ylim=(0,240),xlabel='按 4 ms / 像素估算的频率 / Hz',xticks=[0,25,50,75,100,125])
ax.text(50,206,'约 50 Hz',ha='center',color=teal);ax.text(100,81,'约 100 Hz',ha='center',color=teal)
ax.legend(loc='upper right',frameon=False,fontsize=9)
f.text(.054,.032,'右上图逐行拟合并扣除 5 和 2.5 像素周期的正弦、余弦项，保留行均值，仅用于诊断。电流按 100 MΩ 反相前放换算，扣除 ADC 接地零偏。',color=muted)
for n,dpi in [('diagnosis',165),('preview',87)]:f.savefig(out/(n+'.png'),dpi=dpi)

