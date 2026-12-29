"""Offline PI and repeatability checks for the 00:55:40 acquisition. No I/O to hardware."""
from pathlib import Path
import json
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LogNorm
from review import line_level, HERE, DIAG
from candidate import analyze


SRC = DIAG / 'auto_image' / 'runs' / 'atomic_search_20261229_005540'
ARGS = json.loads((SRC/'summary.json').read_text(encoding='utf-8'))['args']
SP = ARGS['setpoint_na']


def log_counts(n):
    # stm_engine.c log_current(), non-negative input, C round-to-nearest.
    return np.floor(np.log1p(np.maximum(1, n)) * (524287 / np.log(32769)) + .5)


def predict(i, z):
    # In-row only. Z[k] is sampled before applying PID for point k.
    # H2 +/-5.12 V with 100 Mohm transimpedance gives 640 ADC counts/nA.
    # At 1 sample/pixel one PI update corresponds to one nominal 1 ms period.
    # Compare k -> k+1 for k=1..62, excluding line turns and their unknown state.
    e = log_counts(round(SP * 640)) - log_counts(np.floor(abs(i) * 640 + .5))
    prop = float(np.float32(ARGS['slow_kp']))
    integ = float(np.float32(ARGS['slow_ki']))
    pred = prop * (e[:, 1:-1] - e[:, :-2]) + integ * e[:, 1:-1]
    actual = z[:, 2:] - z[:, 1:-1]
    return pred.ravel(), actual.ravel()


def score(pred, actual):
    r = pred - actual
    return dict(n=int(r.size), rmse=float(np.sqrt(np.mean(r**2))),
                r2=float(1 - np.mean(r**2)/np.var(actual)),
                fraction_within_one_code=float(np.mean(abs(r) <= 1)))


def corr(a,b):
    return float(np.corrcoef(a.ravel(),b.ravel())[0,1])


def compare(a,b,span):
    # Firmware truncates signed integer division toward zero. After reversing
    # X, nominal command positions may differ by 1 code. Include sensitivity
    # checks with linear interpolation on the commanded grid and small shifts.
    coord = np.arange(64)*span//63
    rev = (span-coord)[::-1]
    af, bf = line_level(a), line_level(b)[::-1]
    remap = np.stack([np.interp(coord,rev,col) for col in bf.T],axis=1)
    shifts = []
    for dx in range(-3,4):
        for dy in range(-4,5):
            x1, x2 = max(0,dx), min(64,64+dx)
            y1, y2 = max(0,dy), min(64,64+dy)
            shifts.append(corr(af[x1:x2,y1:y2],bf[x1-dx:x2-dx,y1-dy:y2-dy]))
    return dict(acquisition_order_raw_r=corr(a,b), aligned_raw_r=corr(a,b[::-1]),
                aligned_line_detrended_r=corr(af,bf), interpolated_line_r=corr(af,remap),
                max_r_over_63_integer_offsets=max(shifts))


def check():
    assert ARGS['samples'] == 1 and SP == .8
    stats = dict(run=SRC.name, args=ARGS, frames={}, comparisons={},
                 model='Nominal 1 ms PI using the logged gains, 640 counts/nA. No fitted gains.',
                 caveats=['No independent position calibration or raw pixel timestamps.',
                          'Feedback consistency alone cannot establish tunnelling or data provenance.',
                          'Amplitude and spectral results are in command space. No valid zero-span frame.'])
    frames, fitted = {}, []
    for span in [128,256]:
        folder = SRC / f'span_{span}'
        for direction in ['fwd','rev']:
            i,z = [np.loadtxt(folder / f'{direction}_{ch}.csv', delimiter=',') for ch in ('I_nA','Z')]
            assert all(x.shape == (64,64) and np.isfinite(x).all() for x in (i,z))
            frames[span,direction] = (i,z)
            p,m = predict(i,z)
            fitted.append((p,m))
            stats['frames'][f'{span}_{direction}'] = dict(
                pi=score(p,m), i_median_na=float(np.median(i)), i_sd_na=float(i.std()),
                i_min_na=float(i.min()), i_max_na=float(i.max()), above_2na=int((i>2).sum()),
                within_10pct=float(np.mean(abs(i-SP)<=.1*SP)),
                median_z_slope_per_row=float(np.polyfit(np.arange(64),np.median(z,axis=1),1)[0]),
                spectrum={k:analyze(v) for k,v in [('current',i),('z',z)]})
        stats['comparisons'][str(span)] = {
            key:compare(frames[span,'fwd'][idx],frames[span,'rev'][idx],span)
            for idx,key in enumerate(['current','z'])}
    p,m = [np.concatenate(u) for u in zip(*fitted)]
    stats['pi_pooled'] = score(p,m)
    return stats, frames, p,m


def chart(stats, frames, p, m):
    plt.rcParams.update({'font.family':'Microsoft YaHei', 'axes.unicode_minus':False,
                         'axes.edgecolor':'#b0bec7', 'xtick.color':'#496074',
                         'ytick.color':'#496074','font.size':9,'axes.labelcolor':'#496074'})
    ink,quiet,blue,orange = '#163047','#465f73','#086876','#bb481c'
    fig = plt.figure(figsize=(12,8.4),dpi=135,facecolor='#f7f9fb')

    def note(x,y,s,sz=10,c=ink,bold=False):
        fig.text(x,y,s,va='center',fontsize=sz,color=c,weight='bold' if bold else 'normal')

    note(.042,.95,'HOPG   /   恒流反馈与正反扫复核',19,ink,True)
    note(.042,.904,'2026-12-29   00:55:40 批次      +150 mV      0.80 nA      每帧 64 × 64      慢速 PI 反馈',10,quiet)
    note(.055,.842,'01    用实测电流预测下一步 Z 变化',12,ink,True)
    note(.545,.842,'02    改变扫描方向，Z 仍整体下降',12,ink,True)
    ax = fig.add_axes([.093,.562,.356,.235])
    lim = int(np.ceil(max(abs(p).max(),abs(m).max())/10)*10)
    ax.hist2d(p,m,bins=180,range=[[-lim,lim]]*2,cmap='viridis',norm=LogNorm(),cmin=1)
    ax.plot([-lim,lim],[-lim,lim],ls='--',lw=.8,color=orange,alpha=.7)
    ax.set_xlabel('预测 ΔZ（码）')
    ax.set_ylabel('记录 ΔZ（码）')
    ax.text(.045,.87,'R² = %.4f'%stats['pi_pooled']['r2'],color=blue,fontsize=11,transform=ax.transAxes)
    ax.text(.045,.755,'RMSE = %.2f 码'%stats['pi_pooled']['rmse'],color=blue,transform=ax.transAxes)
    ax = fig.add_axes([.592,.562,.364,.235])
    ax.grid(axis='y',color='#dbe4eb',lw=.7)
    for j,((span,direction),(_,z)) in enumerate(frames.items()):
        ax.plot(np.arange(64)+64*j,np.median(z,axis=1),color=(blue if direction=='fwd' else orange),lw=1.4)
        if j:
            ax.axvline(j*64-.5,color='#b1c2ce',lw=.7,linestyle='--')
    ax.set_ylabel('每行 Z 中位数（码）')
    ax.set_xticks([31.5,95.5,159.5,223.5],['128 正扫','128 反扫','256 正扫','256 反扫'])
    ax.set_xlim(-1,256)
    ax.set_xlabel('按采集先后排列，每段 64 行')
    note(.042,.431,'03    最新一对图  /  跨度 256 码，慢轴 X 换向，逐行去直线趋势',12,ink,True)
    for j,(idx,key,direction) in enumerate([(0,'电流','fwd'),(0,'电流','rev'),(1,'Z','fwd'),(1,'Z','rev')]):
        left = [.042,.269,.523,.750][j]
        ax = fig.add_axes([left,.075,.207,.296])
        a = line_level(frames[256,direction][idx])
        if direction=='rev':
            a = a[::-1]
        limit = [0.15,65][idx]
        ax.imshow(a,cmap=['viridis','inferno'][idx],vmin=-limit,vmax=limit,interpolation='nearest')
        ax.set_axis_off()
        label = '正扫' if direction=='fwd' else '反扫（已翻转 X）'
        note(left,.39,f'{key}  ·  {label}',9.4,quiet,True)
    for x,key,label in [(.042,'current','电流色阶 ±0.15 nA'),(.523,'z','Z 色阶 ±65 码')]:
        r=stats['comparisons']['256'][key]['aligned_line_detrended_r']
        note(x,.04,f'{label}      同位置相关系数  r = {r:+.4f}',9.4,quiet)
    fig.savefig(HERE/'cc_005540.png')
    plt.close(fig)


if __name__=='__main__':
    stats,frames,p,m = check()
    (HERE/'cc_005540.json').write_text(json.dumps(stats,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    chart(stats,frames,p,m)
    print(stats['pi_pooled'],stats['comparisons'])
    for k,v in stats['frames'].items():
        print(k,{j:u for j,u in v.items() if j!='spectrum'},[u['reason'] for u in v['spectrum'].values()])
