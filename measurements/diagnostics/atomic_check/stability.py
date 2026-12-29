"""Offline bias response and stability analysis for 28 Dec controls."""
from pathlib import Path
import json,hashlib
import numpy as np
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator
HERE=Path(__file__).resolve().parent
def read(run,name):
    d=HERE/'runs'/run
    meta=json.loads((d/'session.json').read_text('utf8'))
    if meta['result']!='recorded' or meta['crc'] or not meta['hashes'][name]==hashlib.sha256((d/name).read_bytes()).hexdigest():raise ValueError(run)
    return np.loadtxt(d/name,skiprows=1,delimiter=',')
def iv_data(d):
    a=read(d,'iv.csv')
    data=[];traces=[]
    for s in range(8):
        rows=a[a[:,0]==s]
        x=rows[:,3];y=rows[:,5]*1000
        if len(rows)!=42 or min(x)!=0 or not 100<max(x)<101:raise ValueError('wrong endpoints')
        g,b=np.polyfit(x,y,1)
        upper=y[x>90].mean();lower=y[x<10].mean()
        data.append(dict(sweep=s,direction='down' if x[0]>x[-1] else 'up',
                         slope_pA_per_mV=g,intercept_pA=b,R2=np.corrcoef(x,y)[0,1]**2,
                         high_mean_pA=upper,low_mean_pA=lower,delta_pA=upper-lower))
        traces.append((x,y))
    return dict(run=d,sweeps=data,median_slope_pA_per_mV=np.median([r['slope_pA_per_mV'] for r in data]),
                median_delta_pA=np.median([r['delta_pA'] for r in data])),traces

def compute():
    key='fixed_20261228_230620_393272'
    m=read(key,'current.csv')
    assert len(m)==60*97 and (m[:,2:9]==[30768,30773,40000,32440,24817,3,0]).all() and (m[:,14]==1).all()
    y=m[:,11];z=m[:,12];t=(m[:,1]-m[0,1])/1e3
    sec=y.reshape(60,97).mean(axis=1)
    data=dict(run=key,frames=len(t),duration_s=t[-1],raw_min_median_max_nA=np.percentile(y,[0,50,100]).tolist(),
              peak_s=t[y.argmax()],raw_gt_1nA=int((y>1).sum()),filtered_peak_nA=z.max(),
              means_97_samples_nA=sec.tolist(),minmax_97_nA=[sec.min(),sec.max()],
              minmax_ratio=sec.max()/sec.min(),first_last_s_mean_nA=[sec[0],sec[-1]])
    # Compare before/after projecting out only the 50 Hz component on one fixed-position
    # capture. One global amplitude and phase, no other frequencies removed.
    d=read('stationary_20261228_230329_283266','current.csv')
    dt=np.polyfit(np.arange(63,len(d),64),d[63::64,0],1)[0]
    p=d[:,5]*1000
    freq=50.037
    phase=2*np.pi*freq*dt*np.arange(len(d))
    basis=np.array([np.ones(len(d)),np.sin(phase),np.cos(phase)]).T
    betas=np.linalg.lstsq(basis,p,rcond=None)[0]
    clean=p-basis[:,1:]@betas[1:]
    data['line_fit']=dict(run='stationary_20261228_230329_283266',fit_Hz=freq,
       amplitude_pA=np.linalg.norm(betas[1:]),before_sd_pA=p.std(),after_sd_pA=clean.std(),
       variance_removed=1-clean.var()/p.var())
    # Durations up to the full earlier 58 s scan. Min-max of consecutive 97-sample means.
    data['window_span_nA']={}
    for width in [2,5,10,15,30,58]:
        w=np.lib.stride_tricks.sliding_window_view(sec,width)
        span=np.ptp(w,axis=1)
        data['window_span_nA'][str(width)]=dict(best=span.min(),median=np.median(span),worst=span.max(),best_start_s=int(span.argmin()))
    data['bias_controls']=[]
    plots=[]
    for run in ('bias_20261228_230525_368812','bias_20261228_230600_199993'):
        iv,trace=iv_data(run);data['bias_controls'].append(iv);plots.append(trace)
    (HERE/'stability.json').write_text(json.dumps(data,allow_nan=False,indent=2),encoding='utf8')
    print({k:v for k,v in data.items() if k not in ('means_97_samples_nA','bias_controls')})
    print([(r['median_slope_pA_per_mV'],r['median_delta_pA']) for r in data['bias_controls']])
    return t,y,z,sec,data,plots

def draw(t,y,z,sec,data,plots):
    dark='#163042';jade='#02766e';amber='#b34814'
    mpl.rcParams.update({'font.family':['Microsoft YaHei','DejaVu Sans'],'axes.unicode_minus':False,
                         'font.size':10,'axes.labelcolor':dark,'text.color':dark,'axes.titlecolor':dark,
                         'xtick.color':'#47657a','ytick.color':'#47657a','axes.edgecolor':'#bcd0da'})
    fig=plt.figure(figsize=(12,8.8))
    fig.text(.075,.937,'HOPG 定点实测    同一组位置指令下的电流变化',fontsize=20,weight='bold')
    fig.text(.075,.895,'2026-12-28    |    X 30768    Y 30773    Z 40000    |    电机计数 24817    |    电流按 100 MΩ 反相前放和 H2 零点换算',fontsize=10.5)
    main=fig.add_axes([.08,.57,.88,.232])
    main.set_title('23:06:20    固定偏压指令 +100.10 mV，连续采集 60 s',loc='left',weight='bold',pad=14)
    main.plot(t,y,color='#a2c1ce',lw=.55,label='原始遥测')
    main.plot(t,z,color=jade,lw=.85,label='板端滤波')
    main.plot(np.arange(60)+.5,sec,color='#183e62',marker='.',ms=3.5,lw=1.5,label='每 97 帧均值')
    main.set(xlim=(0,60),ylim=(-.22,2.08),ylabel='等效电流 / nA',xlabel='经过时间 / s')
    main.scatter(t[y.argmax()],max(y),s=22,c=amber,zorder=5)
    main.annotate(f'{max(y):.2f} nA',xy=(t[y.argmax()],max(y)),xytext=(43,1.66),color=amber,weight='bold',
                  arrowprops=dict(arrowstyle='-',color=amber,lw=1))
    main.legend(loc='upper left',ncol=3,frameon=False,fontsize=9)
    left=fig.add_axes([.08,.193,.39,.217]);right=fig.add_axes([.57,.193,.39,.217])
    for j,(axes,traces) in enumerate(zip([left,right],plots)):
        for i,(x,v) in enumerate(traces):
            axes.plot(x,v,color=jade if i%2==0 else amber,alpha=.78,lw=.98,label=(['降偏压','升偏压'][i] if i<2 else None))
        axes.axhline(0,color='#a8b8be',ls='--',lw=.7)
        axes.set(xlim=(-1,101),xlabel='样品偏压指令 / mV',ylabel='等效电流 / pA')
        axes.set_title(['23:05:25    第一轮，4 次往返','23:06:00    第二轮，4 次往返'][j],loc='left',weight='bold',pad=12)
        axes.legend(frameon=False,fontsize=8.5,loc='upper left',ncol=2)
        axes.set_ylim([(-35,64),(-50,545)][j])
    for a in (main,left,right):
        a.spines[['top','right']].set_visible(False);a.set_axisbelow(True);a.grid(axis='y',color='#dde7ea',lw=.7)
        a.yaxis.set_major_locator(MaxNLocator(5))
    fig.text(.076,.085,'两轮 I–V 使用相同参数，每条曲线 42 点，每点平均 20 组。两图纵轴范围不同，保留所有数据点。',weight='bold',fontsize=10)
    fig.text(.076,.047,'偏压相关电流随时间明显变化。仅凭该响应无法区分隧穿、接触或漏电。三轴位置指令保持不变，实际针样间隙未测。',fontsize=10)
    fig.savefig(HERE/'stability.png',dpi=158,facecolor='white')
if __name__=='__main__':draw(*compute())
