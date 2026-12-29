"""Create maps using only the two raw exports. Requires numpy, scipy, matplotlib."""
from pathlib import Path
from scipy.ndimage import gaussian_filter
import numpy as np
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
out=Path(__file__).resolve().parent
frames=[out.parent/('scan_20261225_'+t) for t in ('223113','223235')]+[out.parent/'log_20261222_053519']
def raw(k,c):
    assert '±5.12 V' in frames[k].with_suffix('.txt').read_text(encoding='utf-8-sig')
    m=np.loadtxt(frames[k]/(c+'.csv'),delimiter=',')
    assert m.shape==(64,64) and np.isfinite(m).all()
    return m
def current(k): return np.abs((raw(k,'ADC')-32768)*1.5625+3.07899305556)
A,B=current(0),current(1)
prevZ=(raw(1,'Z')-32768)/3276.8
Z=(raw(2,'Z')-32768)/3276.8
C=current(2)
X,Y=np.indices((64,64))+1
font=font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name()
ink='#17324a'; muted='#466078'; teal='#007e81'; red='#b94720'
plt.rcParams.update({'font.family':font,'axes.unicode_minus':False,'font.size':10.5,'text.color':ink,'axes.labelcolor':muted,'axes.edgecolor':'#b2c3cc','xtick.color':muted,'ytick.color':muted,'axes.spines.right':False,'axes.spines.top':False})
def save(f,n):
    f.savefig(out/(n+'.png'),dpi=175)
    f.savefig(out/(n+'_view.png'),dpi=88)
    plt.close(f)
def fit(m): return gaussian_filter(m,sigma=1.2,mode='reflect')
for name,m in zip(('C_absI_pA','C_Zcmd_V'),(C,Z)):
    np.savetxt(out/(name+'_fit.csv'),fit(m),delimiter=',',fmt='%.7f')
    print(name, m.mean(1).var()/m.var(),fit(m).mean(1).var()/fit(m).var())
f=plt.figure(figsize=(14.4,9.6))
f.text(.053,.945,'STM 新帧重建   /   电流幅值与 Z 命令',fontsize=22,weight='bold')
f.text(.053,.902,'2026-12-25   22:44:56 导出     •     64 × 64 原始像素     •     X 为慢轴，Y 为快轴     •     横向坐标为像素序号，三维图的纵轴为信号值',color=muted,fontsize=12)
for idx,(m,lab,unit,lo,hi,cmap,ticks,t3) in enumerate([
    (C,'01     等效电流幅值','pA',10,62,'viridis',[10,23,36,49,62],[28,33,38,43,48]),
    (Z,'02     Z 命令电压','V',-.05,1.5,'magma',[0,.5,1,1.5],[.2,.3,.4,.5,.6,.7])]):
    base=.552-idx*.413
    f.text(.053,base+.296,lab+'  /  '+unit,fontsize=14,weight='bold',color=ink)
    for left,a,title in [(.06,m,'原始矩阵'),(.34,fit(m),'局部拟合')]:
        ax=f.add_axes([left,base,.18,.27])
        im=ax.imshow(a,cmap=cmap,origin='upper',extent=(.5,64.5,64.5,.5),interpolation='nearest',vmin=lo,vmax=hi)
        ax.set_xticks([1,16,32,48,64]);ax.set_yticks([1,16,32,48,64])
        ax.set_xlabel(title+'   ·   Y 列',labelpad=4);ax.set_ylabel('X 行',labelpad=0)
    f.colorbar(im,cax=f.add_axes([.535,base,.011,.27]),ticks=ticks)
    ax=f.add_axes([.58,base-.04,.395,.395],projection='3d')
    ax.view_init(elev=33,azim=-56)
    ax.set_proj_type('ortho')
    ax.set_box_aspect((1.1,1,.53),zoom=.99)
    ax.plot_surface(Y,X,fit(m),cmap=cmap,rcount=64,ccount=64,vmin=lo,vmax=hi,linewidth=0,antialiased=False,shade=False)
    ax.set(xlim=(1,64),ylim=(64,1),zlim=(t3[0],t3[-1]),xticks=[1,32,64],yticks=[1,32],zticks=t3)
    ax.set_xticklabels(['1','Y  32','64']);ax.set_yticklabels(['1','X  32']);ax.set_zlabel(unit,labelpad=1)
    ax.tick_params(axis='both',pad=0,labelsize=9)
    for axis in [ax.xaxis,ax.yaxis,ax.zaxis]:
        axis.pane.set_facecolor('#edf3f7');axis.pane.set_edgecolor('#dae4eb')
        axis._axinfo['grid']['color']='#d4dfe6'
    f.text(.778,base-.048,'局部拟合   ·   三维视图',ha='center',color=muted)
f.text(.053,.035,'拟合采用高斯加权局部平均（σ = 1.2 像素），未逐行校平或补造晶格。同一通道颜色范围一致，三维纵轴单独缩放。两个通道均未换算为样品高度。',fontsize=10.8,color=muted)
save(f,'new_scan')
def corr(a,b): return np.corrcoef(a.ravel(),b.ravel())[0,1]
def resid(m):return m-m.mean(1,keepdims=True)
print('I vs Z, pixel/row',corr(C,Z),corr(C.mean(1),Z.mean(1)))
print('old/new Z, raw and row-centered',corr(prevZ,Z),corr(resid(prevZ),resid(Z)))
for m in (C,Z):
    print('mean, sd, min, max',m.mean(),m.std(),m.min(),m.max())
f=plt.figure(figsize=(13,7.3))
f.text(.057,.927,'新旧扫描对比   /   中间的条带是否复现？',weight='bold',fontsize=20)
f.text(.057,.873,'每点为一行 64 个像素的均值。浅蓝色为第一帧的平台区，橙色标出新帧变化最明显的第 28–33 行。不同工作点下，行号只代表名义位置。',fontsize=11,color=muted)
for k,(p,q,u,t1,t2) in enumerate([(A,C,'电流幅值 / pA','22:31 帧','22:44 新帧'),(prevZ,Z,'相对各帧均值 / mV','22:32 帧 Z','22:44 新帧 Z')]):
    ax=f.add_axes([.096,.535-k*.38,.85,.264])
    ax.axvspan(30.5,42.5,color='#dce9f2',alpha=.8)
    ax.axvspan(27.5,33.5,color='#ffdec4',alpha=.75)
    for m,color,lab in [(p,teal,t1),(q,red,t2)]:
        g=m.mean(1)
        if k: g=1000*(g-g.mean())
        ax.plot(X[:,0],g,color=color,lw=1.9,label=lab)
    ax.set_xlim(1,64);ax.set_xticks([1,8,16,24,28,33,42,48,56,64]);ax.set_ylabel(u);ax.set_xlabel('X 行')
    ax.grid(axis='y',color='#d8e4e9',lw=.7)
    ax.legend(ncol=2,loc='upper left',bbox_to_anchor=(0,1.24),frameon=False)
f.text(.057,.032,'下图仅去掉各自的整帧平均 Z 命令（22:32 为 9.747 V，22:44 为 0.405 V）。命令差不代表实际高度差。',color=muted)
save(f,'comparison')

