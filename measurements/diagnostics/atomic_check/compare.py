"""Compare measured rows and fast-axis frequencies, without inferred XY units."""
import numpy as np
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from scipy.signal import detrend
from screen import HERE,DATA

def plot():
    controls=HERE/'runs'/'stationary_20261228_230329_283266'
    zero=np.loadtxt(controls/'current.csv',delimiter=',',skiprows=1)[:,-1].reshape(-1,128)*1000
    scans=[np.loadtxt(DATA/f'scan_20261228_{k}'/'Current_nA.csv',delimiter=',')*1000 for k in ('222624','222732')]
    datasets=scans+[zero]
    labels=['22:26:24    扫描跨度 25 码','22:27:32    扫描跨度 10 码','23:03:29    定点采集，跨度 0 码']
    dark='#163042';teal='#02766e';hot='#ab3a13'
    mpl.rcParams.update({'font.family':['Microsoft YaHei','DejaVu Sans'],'axes.unicode_minus':False,
                         'font.size':10,'axes.labelcolor':dark,'text.color':dark,'axes.titlecolor':dark,
                         'xtick.color':'#47657a','ytick.color':'#47657a','axes.edgecolor':'#bcd0da'})
    fig=plt.figure(figsize=(12,7.2))
    fig.text(.067,.922,'固定坐标也测到了约 5.68 点的周期',fontsize=21,weight='bold')
    fig.text(.067,.857,'左侧为各记录最初 24 行的电流，右侧为全部行的平均功率谱。每行均为 128 点，每点平均 4 组。',fontsize=11)
    for j,(v,title) in enumerate(zip(datasets,labels)):
        y=.638-.221*j
        a=fig.add_axes([.067,y,.525,.138]);b=fig.add_axes([.69,y,.275,.138])
        im=a.imshow(v[:24],vmin=-50,vmax=200,cmap='cividis',interpolation='nearest',aspect='auto',origin='upper')
        a.set_title(title,loc='left',weight='bold',pad=8)
        a.set_yticks([0,11,23],labels=['1','12','24'])
        a.set_xticks([0,31,63,95,127],labels=['1','32','64','96','128'])
        a.set_ylabel('行序号')
        f=np.fft.rfftfreq(8192)
        p=(abs(np.fft.rfft(detrend(v,axis=1)*np.hanning(128),n=8192,axis=1))**2).mean(axis=0)
        j0=np.where((f>.16)&(f<.19))[0]
        k=j0[np.argmax(p[j0])]
        db=10*np.log10(np.maximum(p/p.max(),1e-8))
        b.plot(f,db,c=teal,lw=1.3)
        b.scatter(f[k],db[k],s=28,c=hot,zorder=5)
        b.set_xlim(0,.5);b.set_ylim(-45,4);b.set_yticks([-40,-20,0]);b.set_ylabel('相对功率 / dB')
        b.grid(axis='y',color='#dfe9eb',lw=.6)
        b.set_title(f'每周期 {1/f[k]:.2f} 点',loc='left',weight='bold',color=hot,pad=8)
        if j==2:
            a.set_xlabel('行内采样序号');b.set_xlabel('空间或时间频率（周期 / 采样点）')
        else:
            a.tick_params(labelbottom=False);b.tick_params(labelbottom=False)
        for ax in [a,b]:ax.spines[['top','right']].set_visible(False)
    cb=fig.colorbar(im,cax=fig.add_axes([.068,.081,.275,.015]),orientation='horizontal',ticks=[-50,0,50,100,150,200],extend='both')
    cb.ax.tick_params(labelsize=8)
    fig.text(.367,.077,'等效电流 / pA',fontsize=9.5)
    fig.text(.5,.077,'仅显示色阶限幅。频谱逐行去线性趋势，加 Hann 窗，每幅各自归一化。',fontsize=9)
    fig.text(.067,.016,'末行图为一个坐标的时间序列。红点标记 0.16 至 0.19 周期/点的局部峰。图中没有插值、补画或筛选亮点。',fontsize=9.5)
    fig.savefig(HERE/'comparison.png',dpi=132,facecolor='white')
if __name__=='__main__':plot()
