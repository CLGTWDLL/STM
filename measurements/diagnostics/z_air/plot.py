"""Offline plot of controller telemetry. No serial access."""
from audit import BASE,main
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt
import numpy as np

def draw():
    report,arrays=main()
    ink='#173347';blue='#145b80';green='#00786f';orange='#ae4517'
    mpl.rcParams.update({'font.family':['Microsoft YaHei','DejaVu Sans'],'axes.unicode_minus':False,
      'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#bdcdd7',
      'axes.labelcolor':ink,'text.color':ink,'xtick.color':'#405c70','ytick.color':'#405c70','axes.titlecolor':ink})
    fig=plt.figure(figsize=(11.7,6.2))
    fig.text(.084,.922,'空载 Z 单码往返    20 次写入，10 次返回起点',fontsize=18,weight='bold')
    fig.text(.084,.857,'2026-12-28    |    COM4    H2 v1.9    |    左图为 8 次双向往返，右图为 1 次提前中止。另有 1 次预试。',fontsize=10.4)
    for key,left,width,title in [('paired',.087,.546,'双向往返  ·  23:25:53'),('abort_demo',.725,.24,'主机主动中止  ·  23:26:42')]:
        m=arrays[key]
        t=(m[:,0]-m[np.flatnonzero(m[:,1]!=40000)[0],0])/1000
        ax=fig.add_axes([left,.57,width,.17]);ax2=fig.add_axes([left,.226,width,.24])
        ax.step(t,m[:,1],where='post',color=blue,lw=1.8)
        ax.set_title(title,loc='left',fontsize=12,weight='bold',pad=13)
        ax.set(ylim=(39998.54,40001.55),yticks=[39999,40000,40001])
        ax.ticklabel_format(useOffset=False,axis='y')
        ax2.plot(t,m[:,2],color='#97b4c6',lw=.75,label='单帧原始值')
        ax2.plot(t,m[:,3],color=green,lw=1.25,label='板端滤波值',marker='.' if key=='abort_demo' else None)
        ax2.set(ylim=(-240,240),yticks=[-200,-100,0,100,200],xlabel='相对首个偏离起点的遥测帧 / s')
        for a in (ax,ax2):
            a.set_xlim((-.12,2.72) if key=='paired' else (-.075,.16))
            a.grid(axis='y',lw=.7,color='#dce6ea');a.set_axisbelow(True)
            if key=='abort_demo':
                a.axvspan(0,.041,color=orange,alpha=.09,lw=0)
        if key=='paired':
            ax.set_ylabel('Z 指令码');ax2.set_ylabel('电流 / pA')
            ax2.legend(loc='upper left',ncol=2,frameon=False,fontsize=9)
        else:
            back=t[np.flatnonzero((t>0)&(m[:,1]==40000))[0]]
            ax.annotate(f'{back*1000:.0f} ms',xy=(back,40000),xytext=(.071,40000.8),
                        arrowprops=dict(arrowstyle='-',lw=1,color=orange),color=orange,weight='bold')
    fig.text(.084,.088,'Z 曲线是控制器回报的指令码，不能换算成实测机械位移。阴影表示提前中止测试中指令偏离起点的时间。',fontsize=10)
    fig.text(.084,.04,'全部动作共 933 帧，遥测原始电流绝对值最高 0.213 nA。中止由主机脚本触发，未触发真实过流，未测试带样退针。',fontsize=10)
    fig.savefig(BASE/'air_results.png',dpi=135,facecolor='white')
if __name__=='__main__':draw()
