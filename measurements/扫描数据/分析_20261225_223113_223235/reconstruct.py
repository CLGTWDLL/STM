"""Create maps using only the two raw exports. Requires numpy, scipy, matplotlib."""
from pathlib import Path
from scipy.ndimage import gaussian_filter
import numpy as np
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
out=Path(__file__).resolve().parent
frames=[out.parent/('scan_20261225_'+t) for t in ('223113','223235')]
def raw(k,c):
    assert '±5.12 V' in frames[k].with_suffix('.txt').read_text(encoding='utf-8-sig')
    m=np.loadtxt(frames[k]/(c+'.csv'),delimiter=',')
    assert m.shape==(64,64) and np.isfinite(m).all()
    return m
def current(k): return np.abs((raw(k,'ADC')-32768)*1.5625+3.07899305556)
A,B=current(0),current(1)
Z=(raw(1,'Z')-32768)/3276.8
X,Y=np.indices((64,64))+1
font=font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name()
ink='#17324a'; muted='#466078'; teal='#007e81'; red='#b94720'
plt.rcParams.update({'font.family':font,'axes.unicode_minus':False,'font.size':10.5,'text.color':ink,'axes.labelcolor':muted,'axes.edgecolor':'#b2c3cc','xtick.color':muted,'ytick.color':muted,'axes.spines.right':False,'axes.spines.top':False})
def save(f,n):
    f.savefig(out/(n+'.png'),dpi=175)
    f.savefig(out/(n+'_view.png'),dpi=88)
    plt.close(f)
def fit(m): return gaussian_filter(m,sigma=1.2,mode='reflect')
for name,m in zip(('A_absI_pA','B_absI_pA','B_Zcmd_V'),(A,B,Z)):
    np.savetxt(out/(name+'_fit.csv'),fit(m),delimiter=',',fmt='%.7f')
    print(name, m.mean(1).var()/m.var(),fit(m).mean(1).var()/fit(m).var())
f=plt.figure(figsize=(14.4,9.6))
f.text(.053,.945,'STM 扫描重建   /   电流幅值与 Z 命令',fontsize=22,weight='bold')
f.text(.053,.902,'2026-12-25     •     64 × 64 原始像素     •     X 为慢轴，Y 为快轴     •     横向坐标为像素序号，三维图的纵轴为信号值',color=muted,fontsize=12)
for idx,(m,lab,unit,lo,hi,cmap,ticks,t3) in enumerate([
    (A,'A    22:31:13     固定 Z，等效电流幅值','pA',0,60,'viridis',[0,15,30,45,60],[15,25,35,45]),
    (Z,'B    22:32:35     Z 命令电压','V',9.45,10,'magma',[9.45,9.6,9.8,10],[9.65,9.7,9.75,9.8,9.85])]):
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
f.text(.053,.035,'拟合采用高斯加权局部平均（σ = 1.2 像素），未逐行校平或补造晶格。同一帧颜色范围一致，三维纵轴单独缩放。两帧均未换算为样品高度。',fontsize=10.8,color=muted)
save(f,'surface')
f=plt.figure(figsize=(14,7.8))
f.text(.052,.932,'晶格与台阶核查   /   原始数据的二维频谱和逐行剖面',weight='bold',fontsize=20)
f.text(.052,.879,'频谱仅扣除整帧均值。亮度为各图幅度相对中位数的分贝值，中心为零频。横轴为 Y 频率，纵轴为 X 频率，单位为周期 / 帧。',fontsize=11,color=muted)
for k,(m,title) in enumerate([(A,'A  ·  电流幅值'),(B,'B  ·  电流幅值'),(Z,'B  ·  Z 命令')]):
    ax=f.add_axes([.065+.30*k,.477,.19,.341])
    F=np.abs(np.fft.fftshift(np.fft.fft2(m-m.mean())))
    F[32,32]=0
    im=ax.imshow(20*np.log10(np.maximum(F/np.median(F),.01)),vmin=-7,vmax=24,cmap='inferno',origin='lower',extent=(-32.5,31.5,-32.5,31.5),interpolation='nearest')
    ax.set_xticks([-24,-12,0,12,24]);ax.set_yticks([-24,-12,0,12,24])
    ax.set_title(title,fontsize=12,weight='bold')
    if k==0: ax.scatter([-12,12],[0,0],facecolors='none',edgecolors='#6ef7ea',s=130,lw=1.3)
f.colorbar(im,cax=f.add_axes([.886,.477,.012,.341]),ticks=[-6,0,6,12,18,24],label='dB')
f.text(.054,.388,'青圈标出 A 帧快轴每行约 12 个周期的峰。三幅图的主要低频峰均沿慢轴排列，未见清晰六角峰组。',color=muted,fontsize=11)
for k,(m,title,c,unit) in enumerate([(A,'A 帧电流幅值',teal,'pA'),(Z,'B 帧 Z 命令',red,'V')]):
    ax=f.add_axes([.076+k*.49,.114,.385,.192])
    ax.axvspan(30.5,42.5,color='#dce9f2',alpha=.8)
    ax.plot(X[:,0],m.mean(1),color=c,lw=2)
    ax.set_title(title+'   ·   每行取 64 列平均',fontsize=12,loc='left',weight='bold')
    ax.set_xlim(1,64);ax.set_xticks([1,10,20,30,43,54,64]);ax.set_ylabel(unit);ax.set_xlabel('X 行')
    ax.grid(axis='y',color='#d8e4e9',lw=.7)
f.text(.052,.022,'浅蓝色区域为第 31–42 行。两帧的 Z 工作点差异很大，只能比较名义行号，无法据此确定同一处物理边界。',fontsize=10.5,color=muted)
save(f,'spectrum')

