"""Plot the recorded I-Z points and power controls only."""
from check_iz import ROOT, DATA
import numpy as np, json
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt

def draw():
    mpl.rcParams.update({'font.family':['Microsoft YaHei','DejaVu Sans'],'axes.unicode_minus':False,
                        'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#b5c6cf',
                        'text.color':'#173147','axes.labelcolor':'#173147','axes.titlecolor':'#173147',
                        'xtick.color':'#436077','ytick.color':'#436077','font.size':10})
    navy='#154c73';rust='#b74718';teal='#00786f'
    report=json.loads((ROOT/'power_summary.json').read_text('utf8'))
    fig=plt.figure(figsize=(11.4,7.05))
    fig.text(.078,.933,'Z 步进记录回放与 50 Hz 供电对照',fontsize=18,weight='bold')
    fig.text(.078,.882,'2026-12-28    |    上图为已导出的 I–Z 数据，横轴为软件记录的指令码。此次复测只读遥测。',fontsize=10)
    a=fig.add_axes([.08,.505,.87,.30])
    for k,c in [('224724',navy),('224740',rust)]:
        d=np.loadtxt(DATA/f'IZ_20261228_{k}.csv',delimiter=',',skiprows=1)
        d=d[d[:,0]>=44000];x=d[:,0];y=d[:,2]
        a.plot(x,y,'.-',label='22:47:'+k[-2:],lw=1.5,markersize=6,color=c)
        hit=float(y[x==45800][0])
        a.scatter(45800,hit,color=c,zorder=4)
        a.annotate(f'{hit:.3f} nA',xy=(45800,hit),xytext=(45890,hit+.06 if hit>1 else hit-.55),fontsize=10,color=c,weight='bold')
    a.axhline(2,ls='--',c='#805b37',lw=1.15)
    a.text(44035,2.17,'2 nA 停测阈值',color='#805b37')
    a.axvspan(44600,46500,alpha=.055,color=teal)
    a.text(44650,4.13,'首条曲线的候选段   44600–46500\n20 点，ln|I| 拟合 R² = 0.939',color=teal,fontsize=10)
    a.legend(loc='upper left',frameon=False)
    a.set(xlim=(44000,46900),ylim=(0,5.65),ylabel='等效电流 / nA',xlabel='Z 指令码（仅显示 44000 及以上）')
    a.set_xticks([44000,44600,45200,45800,46400,46800])
    a.grid(axis='y',color='#d8e3e7',linewidth=.7)
    for j,box in enumerate([[.08,.151,.40,.192],[.58,.151,.37,.192]]):
        b=fig.add_axes(box)
        if j==0:
            labels=['仅移远充电器','电脑也移远','拔掉外接供电']
            vals=[report['historical'][k]['near50_pA'] for k in ['仅充电器移远','电脑也移远','再次拔线']]
            title='12 月 24 日    每种状态四段均值'
        else:
            logs=sorted(report['battery'],key=lambda r:r['session'])
            labels=[str(round(r['actual_fs']))+' Hz 采样' for r in logs]
            vals=[r['raw']['max_fit_pA'] for r in logs]
            title='12 月 28 日    电脑电池供电，三次定点'
        b.bar(labels,vals,color=([navy,navy,teal] if j==0 else [teal]*3),width=.55)
        b.set_title(title,loc='left',fontsize=11,weight='bold',pad=9)
        b.set(ylabel='近 50 Hz 幅值 / pA',ylim=(0,max(vals)*1.31));b.set_axisbelow(True)
        b.grid(axis='y',color='#d8e3e7',linewidth=.6)
        for i,v in enumerate(vals):b.text(i,v+max(vals)*.032,f'{v:.2f}',ha='center',size=9)
    fig.text(.078,.045,'下方两图纵轴刻度不同。按设备时戳在 49.8–50.2 Hz 内做正弦拟合并取最大幅值。数值含噪声和混叠，不能单独定位干扰源。',fontsize=9.2)
    fig.savefig(ROOT/'review.png',dpi=132,facecolor='white')
if __name__=='__main__':draw()
