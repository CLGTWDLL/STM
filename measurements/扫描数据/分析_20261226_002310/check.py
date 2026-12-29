import numpy as np,csv
from pathlib import Path
out=Path(__file__).resolve().parent
d=list(csv.DictReader(open(out.parent/'telemetry_20261226_002529.csv',encoding='utf-8-sig')))
def col(k):return np.asarray([float(r[k] or 'nan') for r in d])
t,raw,v,m,s,b,i,ir,x,y,z,f,mm=map(col,'device_ms raw valid motor state sample nA raw_nA x y z flags measured_code'.split())
ts=lambda k:d[k]['host_time'][11:]
def show(k):print(ts(k),int(t[k]),int(m[k]),int(b[k]),int(s[k]),int(f[k]),int(raw[k]),round(ir[k],3),round(i[k],3))
def splits(mask):return np.split(np.arange(len(d)),np.flatnonzero(mask)+1)

import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
ink='#18334A'; teal='#007670'; red='#c23721';blue='#2465ac'
plt.rcParams.update({'font.family':font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name(),'axes.unicode_minus':False,'font.size':10,'text.color':ink,'axes.labelcolor':ink,'axes.edgecolor':'#b8c8ce','xtick.color':ink,'ytick.color':ink,'axes.spines.right':False,'axes.spines.top':False})
fig=plt.figure(figsize=(12,7.65))
fig.text(.075,.94,'两次跳变   /   先看 ADC 原始码，再看控制指令',weight='bold',fontsize=18)
fig.text(.075,.889,'2026-12-26     •     H2 v1.8     •     50 Hz 遥测     •     下图两段均为偏压指令 +0.1001 V，X、Y、Z 指令均为 0 V',fontsize=11)
def panel(x0,y0,base,span,lab,ticks):
 ax=fig.add_axes([x0,y0,.381,.212])
 tm=(t-base)/1e3
 pick=(tm>=span[0])&(tm<=span[1])
 ax.grid(axis='y',lw=.6,color='#d5e1e5')
 ax.set(xlim=span,xticks=ticks,ylabel=lab)
 return ax,tm,pick
for xx,base,span,ticks,ttl in [(.084,272390,(-.1,.4),[-.1,0,.1,.2,.3,.4],'00:22:54.108   /   正向点动期间'),(.57,299610,(-.35,1.25),[-.3,0,.3,.6,.9,1.2],'00:23:21.328   /   电机计数保持不变')]:
 a,u,q=panel(xx,.565,base,span,'ADC 原始码',ticks)
 a.set_title(ttl,loc='left',fontsize=13,pad=12,weight='bold')
 a.set(ylim=(-4000,71000),yticks=[0,16384,32768,49152,65535])
 a.axhline(32768,color='#829aaa',ls='--',lw=1)
 a.plot(u[q],np.where(f[q]==1,raw[q],np.nan),'.-',color=teal,lw=1.5,ms=5)
 bad=q&(v==0)&(f==1)
 a.scatter(u[bad],raw[bad],s=18,color=red,zorder=5)
 a.tick_params(labelbottom=False)
 if xx<.5:
  a.text(.09,50200,'20 ms 内从 32772 降到 21485',color=teal)
  a.text(.172,5950,'触底',color=red)
  c,_,_=panel(xx,.283,base,span,'逻辑位置 / 半步',ticks)
  c.plot(u[q],m[q],'.-',color=blue)
  c.text(-.09,-1140,'共 +216 半步',color=blue)
  for ax in (a,c):ax.axvspan(-.009,.21,color=blue,alpha=.065)
 else:
  a.text(.17,58000,'连续两帧触顶',color=red)
  a.text(-.315,7500,'触底',color=red)
  c,_,_=panel(xx,.283,base,span,'ADC 状态',ticks)
  status=np.where(f==0,0,np.where(f==3,1,np.where(v==0,2,3)))
  c.step(u[q],status[q],where='post',color=blue,lw=1.8)
  c.set(yticks=[0,1,2,3],yticklabels=['帧无效','欠压','端点','有效'],ylim=(-.4,3.45))
  c.text(.41,1.27,'+0.94 s  报欠压',color=red)
  for ax in (a,c):ax.axvspan(.94,1.25,color=red,alpha=.07)
 c.set_xlabel('相对时间 / s（按设备时钟）')
fig.text(.077,.159,'左图    点动前电流接近零，随后原始码快速下降。停下后高电流仍在持续。',fontsize=11)
fig.text(.077,.11,'右图    原始码从低端转到高端，恢复约 0.9 秒后出现 AVDD 欠压，随后转换帧失效。',fontsize=11)
fig.text(.077,.05,'红点代表 ADC 端点码，无法换算成可靠电流。逻辑位置只记录驱动指令，未测量实际位移。',fontsize=10,color='#506879')
fig.savefig(out/'events.png',dpi=126)
assert np.nanmax(abs((32768-raw)*.00375-.00532416666666-ir))<1e-9
assert np.nanmax(abs((32768-mm)*.00375-.00532416666666-i))<1e-9
with open(out/'events.csv','w',encoding='utf-8-sig',newline='') as ff:
 w=csv.DictWriter(ff,fieldnames=list(d[0]))
 w.writeheader()
 for k in np.where(((t>=272290)&(t<272800))|((t>=299260)&(t<300870))|((t>=211110)&(t<=211490))|((t>=217800)&(t<=218050)))[0]:w.writerow(d[k])
