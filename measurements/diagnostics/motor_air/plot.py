"""Plot only the recorded motor test packets."""
from review import run,ROOT
import numpy as np
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
if __name__=='__main__':
    r,(t,c,m,raw,filt)=run()
    fg='#15344b';blue='#1b5a82';green='#00786f';orange='#b54817'
    mpl.rcParams.update({'font.family':['Microsoft YaHei','DejaVu Sans'],'axes.unicode_minus':False,
      'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#b4cbd6',
      'axes.labelcolor':fg,'text.color':fg,'xtick.color':'#405c70','ytick.color':'#405c70','axes.titlecolor':fg})
    fig=plt.figure(figsize=(10.6,5.65))
    fig.text(.09,.925,'空载电机半步往返    计数与电流实测',weight='bold',fontsize=18)
    fig.text(.09,.862,'2026-12-28  23:31:31    |    Z 指令码 40000    |    97 Hz 遥测，共 875 帧    |    样品已移开',fontsize=10.5)
    a=fig.add_axes([.09,.603,.865,.158]);b=fig.add_axes([.09,.225,.865,.318])
    a.step(t,c,where='post',c=blue,lw=2)
    a.set(ylim=(24816.72,24818.74),yticks=[24817,24818],ylabel='发步计数')
    a.ticklabel_format(useOffset=False,axis='y')
    a.tick_params(labelbottom=False)
    for s,k in zip(['+1 半步','−1 半步'],np.flatnonzero(m)):
        a.text(t[k],24818.27,s,ha='center',weight='bold',c=orange)
        for ax in [a,b]:ax.axvline(t[k],color=orange,ls=':',lw=1.1)
    b.plot(t,raw,color='#99b9cb',lw=.75,label='原始遥测')
    b.plot(t,filt,color=green,lw=1.1,label='板端滤波')
    b.scatter(t[m==1],raw[m==1],s=30,color=orange,zorder=5,label='电机运行状态帧')
    b.set(ylabel='等效电流 / pA',xlabel='设备经过时间 / s',ylim=(-270,310))
    b.legend(loc='upper left',ncol=3,fontsize=9,frameon=False)
    for ax in [a,b]:
        ax.set_xlim(0,t[-1]);ax.set_axisbelow(True);ax.grid(axis='y',lw=.65,c='#d9e4eb')
    fig.text(.09,.084,'每段略去最初 100 ms 后，滤波电流均值依次为 −16.3、−12.8、−14.6 pA。图中保留全部采样点。',fontsize=10)
    fig.text(.09,.035,'每个方向只记录到一帧电机运行状态。计数来自固件，未测量丝杆位移、回差或针尖方向。',fontsize=9.6)
    fig.savefig(ROOT/'motor_current.png',dpi=138,facecolor='white')
