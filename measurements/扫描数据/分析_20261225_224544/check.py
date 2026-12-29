import numpy as np,sys,csv
from pathlib import Path
out=Path(__file__).resolve().parent
sys.path.insert(0,str(out.parents[1]/'STM_Soft/PandaSTM-Windows'))
import tunneling as t
p=out.parent/'IZ_20261225_224544.csv'
leg=t.load_csv(p).sweeps[-1]
z,current=np.array(leg.points).T
i=abs(current)*1000
v=(z-32768)/3276.8
fit=t.find_fit(leg.points)
print(leg.source, len(i),fit)
print('currents',i.min(),i.max(),np.median(i),i.mean(),i.std(),(i<20).sum(),i.max()/i.min(),z[i.argmax()],z[i.argmin()],np.sign(current).mean())
print('full',np.corrcoef(z,np.log(i))[0,1]**2,np.polyfit(z,np.log(i),1))
print('first last',[(seg.mean(),np.median(seg)) for seg in np.array_split(i,4)])
print(z[fit.start],z[fit.stop-1],np.median(np.diff(z)))
print('loose',t.find_fit(leg.points,floor=0.0))
def compare():
 data=[]
 for k in range(len(i)-9):
  for e in range(k+10,len(i)+1):
   a=i[k:e]
   if min(a)<20:break
   b=z[k:e];slope=np.polyfit(b,np.log(a),1)[0]; rsq=np.corrcoef(b,np.log(a))[0,1]**2
   data.append((rsq,a[-1]/a[0],slope,k,e-1))
 print('all',len(data),max(data),'best slope +',max(f for f in data if f[2]>0),'max ratio',max(data,key=lambda x:x[1]),'max ratio both',max(max(x[1],1/x[1])for x in data))
compare()

import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
ink='#16314b';teal='#007e81';red='#bd4820';muted='#49637b'
plt.rcParams.update({'font.family':font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name(),'axes.unicode_minus':False,'font.size':11,'text.color':ink,'axes.labelcolor':muted,'axes.edgecolor':'#b2c3cc','xtick.color':muted,'ytick.color':muted,'axes.spines.right':False,'axes.spines.top':False})
f=plt.figure(figsize=(11.8,6.6))
f.text(.065,.913,'I–Z 复核   /   电流幅值没有随 Z 命令增大而持续上升',weight='bold',fontsize=18)
f.text(.065,.849,'2026-12-25   22:45:44    •    H2 自动逼近    •    偏压指令 +0.1001 V    •    104 个遥测点    •    Z 命令不代表实测位移',fontsize=11,color=muted)
ax=f.add_axes([.09,.22,.865,.53])
ax.grid(axis='y',color='#dae3e9',lw=.7)
ax.axhspan(0,20,color='#f2f5f7')
ax.axhline(20,color=muted,ls='--',lw=1)
ax.text(65000,16,'默认下限 20 pA',color=muted,ha='right',va='top',fontsize=10)
ax.plot(z,i,color='#8cb7bd',lw=1.1)
ax.scatter(z,i,c=np.where(i>=20,teal,'#8094a6'),s=17,zorder=3)
sl=slice(fit.start,fit.stop)
ax.axvspan(z[fit.start],z[fit.stop-1],color='#f8dece',alpha=.6)
ax.plot(z[sl],np.exp(fit.intercept+fit.slope*z[sl])*1000,color=red,lw=2.5,zorder=4)
ax.annotate('软件标出的候选段为下降趋势，R² = 0.599',xy=(3100,45),xytext=(10800,76),color=red,fontsize=11,arrowprops=dict(arrowstyle='->',color=red,connectionstyle='angle,angleA=180,angleB=60,rad=5'))
ax.set(xlim=(-300,65700),ylim=(-1,82),xticks=[0,10000,20000,30000,40000,50000,60000,65300],yticks=[0,20,40,60,80],xlabel='Z 命令码（增大为靠近）',ylabel='等效电流幅值 / pA')
f.text(.065,.065,'连续至少 10 点、同极性且均达到 20 pA 的区间共 88 个。正斜率区间中最高 R² 为 0.224，最大首尾增幅为 2.15 倍，两项均未达标。',fontsize=10.8,color=muted)
for name,dpi in [('IZ',165),('preview',85)]:f.savefig(out/(name+'.png'),dpi=dpi)

