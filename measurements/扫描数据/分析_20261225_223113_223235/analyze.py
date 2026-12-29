"""Offline review of the two 25 Dec scans. Requires NumPy and Matplotlib."""
from pathlib import Path
import numpy as np
import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import struct
out=Path(__file__).resolve().parent
frames=[out.parent/('scan_20261225_'+t) for t in ('223113','223235')]
def matrix(d,c):
    m=np.loadtxt(d/(c+'.csv'),delimiter=',')
    assert m.shape==(64,64) and np.isfinite(m).all()
    return m
for d in frames:
    txt=d.with_suffix('.txt').read_text(encoding='utf-8-sig')
    assert '±5.12 V' in txt
    cmd=struct.unpack('<7H',bytes.fromhex(txt.split('Raw command: ')[1].splitlines()[0]))
    assert cmd==(32276,33260,64,32276,33260,64,10)
a,b=[matrix(d,'ADC') for d in frames]
z1,z2=[matrix(d,'Z') for d in frames]
def volts(m): return (m-32768)/3276.8
def pa(m): return -(m-32768)*1.5625-3.07899305556
def corr(x,y): return np.corrcoef(x.ravel(),y.ravel())[0,1]
def residual(m):return m-m.mean(1,keepdims=True)
def sd(m):return m.std()
i,j=pa(a),pa(b)
v=volts(z2)
num=np.arange(1,65)
y=cmd[3]+(cmd[4]-cmd[3])*(num-1)//(cmd[5]-1)
bit=y%2
def diff(m):return m[:,bit==1].mean(1)-m[:,bit==0].mean(1)
def profile(m):return m.mean(0)-m.mean()
def fit(m):return (bit-bit.mean())*diff(m).mean()
for name,m in zip(['I1 pA','I2 pA','Z1 V','Z2 V'],[i,j,volts(z1),v]):
    print(name, 'mean/sd/min/max',m.mean(),sd(m),m.min(),m.max())
    if sd(m)>0:
        r=residual(m)
        print('row variance share, within-row rms, adjacent-line r',m.mean(1).var()/m.var(),sd(r),corr(r[1:],r[:-1]))
        print('odd-even, r(profile,LSB), explained fraction of residual variance',diff(m).mean(),corr(profile(m),bit),fit(m).var()/r.var())
print('I1,I2 residual r',corr(residual(i),residual(j)))
print('ADC2,Z2 r',corr(b,z2),'row means r',corr(b.mean(1),z2.mean(1)))
print('Z2 >9.5 V',sum((v>9.5).ravel()),'odd>even ADC rows',sum(diff(a)>0),sum(diff(b)>0))
print('row 30 before and after col 40',i[29,:39].mean(),i[29,39:].mean())
for m in (a,b):
    f=np.fft.rfft(profile(m),6400)
    print('peak cycles/line (interpolated)', (np.argmax(abs(f[100:3201]))+100)/100)
np.savetxt(out/'columns.csv',np.c_[num,y,bit,profile(a),fit(a),profile(b),profile(z2)],delimiter=',',fmt=['%d']*3+['%.6f']*4,header='column_1based,Y_command,Y_bit0,ADC1_centered_codes,ADC1_parity_fit,ADC2_centered_codes,Z2_centered_codes',comments='')
np.savetxt(out/'rows.csv',np.c_[num,i.mean(1),j.mean(1),v.mean(1),diff(a),diff(b)],delimiter=',',fmt=['%d']+['%.6f']*5,header='row_1based,I1_pA,I2_pA,Z2_command_V,ADC1_odd_minus_even_codes,ADC2_odd_minus_even_codes',comments='')
font=font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name()
ink='#132e46'; muted='#476179'; teal='#007e81'; red='#c44c21'
plt.rcParams.update({'font.family':font,'axes.unicode_minus':False,'font.size':11,'text.color':ink,'axes.labelcolor':muted,'axes.edgecolor':'#aac0c9','xtick.color':muted,'ytick.color':muted,'axes.spines.right':False,'axes.spines.top':False})
fig=plt.figure(figsize=(14,10.2),facecolor='white')
fig.text(.055,.944,'STM 双帧诊断    /    固定 Z 时，电流在第 30 行中途跳变',weight='bold',fontsize=22)
fig.text(.055,.902,'2026-12-25     •     64 × 64 像素     •     X、Y 指令约 ±0.15 V     •     每像素 10 组     •     样品偏压 0.1 V（用户提供）',fontsize=12,color=muted)
for k,(m,title,lo,hi,cmap) in enumerate([(i,'A   22:31:13   等效电流 / pA',-60,0,'viridis'),(j,'B   22:32:35   等效电流 / pA',-60,0,'viridis'),(v,'B   22:32:35   Z 命令 / V',9.45,10,'magma')]):
    left=.06+.316*k
    ax=fig.add_axes([left,.528,.213,.292])
    im=ax.imshow(m,extent=(.5,64.5,64.5,.5),interpolation='nearest',cmap=cmap,vmin=lo,vmax=hi)
    ax.set_title(title,loc='left',fontsize=13,weight='bold',pad=12)
    ax.set_xticks([1,16,32,48,64]);ax.set_yticks([1,16,32,48,64])
    ax.set_xlabel('Y 列（快轴）')
    if k==0:ax.set_ylabel('X 行（慢轴）')
    fig.colorbar(im,cax=fig.add_axes([left+.226,.528,.011,.292]),ticks=[-60,-45,-30,-15,0] if k<2 else [9.45,9.6,9.8,10])
    if k==0:ax.scatter([40],[30],s=140,facecolors='none',edgecolors='white',lw=1.4)
def panel(y0,h,title):
    ax=fig.add_axes([.076,y0,.859,h])
    ax.set_title(title,fontsize=13,weight='bold',pad=9,loc='left')
    ax.set_xlim(.5,64.5);ax.set_xticks([1,8,16,24,32,40,48,56,64])
    ax.grid(axis='y',color='#d9e3e9',lw=.65)
    return ax
ax=panel(.298,.111,'逐行平均电流    /    A 帧第 30 行中途跳变，第 44 行附近电流幅值回落')
ax.plot(num,i.mean(1),color=teal,lw=2,label='A 帧')
ax.plot(num,j.mean(1),color=red,lw=1.6,label='B 帧')
ax.set_ylabel('电流 / pA');ax.set_xlabel('X 行',labelpad=0)
ax.legend(loc='upper right',frameon=False,ncol=2)
ax=panel(.091,.111,'A 帧第 30 行    /    按 Y 命令奇偶分组，两组在第 40 列附近均出现跳变')
for t,color,label,dy in [(0,teal,'偶数码',-1),(1,red,'奇数码',1)]:
    mask=bit==t
    ax.scatter(num[mask],i[29,mask],s=18,color=color,label=label)
    for sl in (slice(0,39),slice(39,64)):
        u=i[29,sl][mask[sl]].mean()
        print(label,sl,'mean',u)
        ax.hlines(u,num[sl][0]-.5,num[sl][-1]+.5,color=color,lw=1.7)
ax.axvline(39.5,color=muted,lw=1,ls='--')
ax.set_ylim(-61,-6);ax.set_yticks([-60,-45,-30,-15]);ax.set_ylabel('电流 / pA');ax.set_xlabel('Y 列',labelpad=0)
ax.legend(loc='lower left',frameon=False,ncol=2,fontsize=10)
fig.text(.055,.015,'白圈标记 A 帧第 30 行第 40 列。底图横线为各组分段均值。电流按 100 MΩ 反相换算，仅扣 ADC 接地零偏。Z 为命令值。',fontsize=10,color=muted)
fig.savefig(out/'diagnosis.png',dpi=170)
fig.savefig(out/'preview.png',dpi=88)

