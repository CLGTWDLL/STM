# -*- coding: utf-8 -*-
"""Offline numeric STM current processing. Read CSV only. Run python render_stm.py."""
from pathlib import Path
import argparse, hashlib, json
import numpy as np
import scipy
from scipy import ndimage as ndi
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, Normalize, PowerNorm
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Rectangle
from matplotlib.ticker import FuncFormatter

HOME=Path(__file__).resolve().parent
parser=argparse.ArgumentParser(description="Reproduce the 2026-12-28 current figures from the original CSV files")
parser.add_argument("--source",type=Path,default=HOME.parents[1]/"STM_Soft"/"OpenSTM-H7"/"data")
parser.add_argument("--output",type=Path,default=HOME)
parser.add_argument("--dpi",type=int,default=210)
args=parser.parse_args()
out=args.output
out.mkdir(exist_ok=True,parents=True)
(out/'data').mkdir(exist_ok=True)
mpl.rcParams.update({'axes.unicode_minus':True,'font.sans-serif':['DejaVu Sans'],'savefig.facecolor':'#fcfbf8'})
warm=LinearSegmentedColormap.from_list('ember',['#100907','#28100b','#511808','#913412','#c4551e','#eb8b36','#ffbc62','#ffe3a3','#fffae3'],N=512)
ink='#28231f'
muted='#635b50'
accent='#963e1c'
def ft(s,b=False):
    p=Path('C:/Windows/Fonts')/('msyhbd.ttc' if b else 'msyh.ttc')
    return FontProperties(fname=str(p),size=s) if p.is_file() else FontProperties(family=['Noto Sans CJK SC','SimHei'],size=s,weight='bold' if b else 'normal')
def title(fig,x,y,text,s=12,b=False,c=ink,ha='left'):
    fig.text(x,y,text,fontproperties=ft(s,b),va='center',ha=ha,color=c)
def time(t):
    return t[:2]+':'+t[2:4]+':'+t[4:]
def level(d):
    # Median slope from half-row-separated pairs, then median intercept.
    x=np.linspace(-1,1,d.shape[1])
    n=len(x)//2
    slope=np.median(d[:,n:]-d[:,:n],axis=1)/(x[n]-x[0])
    r=d-np.outer(slope,x)
    return r-np.median(r,axis=1,keepdims=True)
def smooth(d,s):
    return ndi.gaussian_filter(d,s,mode='reflect')
def curvature(h,s=0.92):
    # Smaller eigenvalue of the negative scale-normalized Hessian.
    a=ndi.gaussian_filter(h,s,order=(0,2),mode='reflect')
    b=ndi.gaussian_filter(h,s,order=(2,0),mode='reflect')
    c=ndi.gaussian_filter(h,s,order=(1,1),mode='reflect')
    return -0.5*(a+b+np.hypot(a-b,2*c))*s**2
def process(q):
    r=level(q)
    v=smooth(r,.70)-smooth(r,1.90)
    response=smooth(np.sqrt(np.maximum(curvature(r),0)*np.maximum(v,0)),.50)
    return r,v,response
def read(t):
    path=args.source/('scan_20261228_'+t)/'Current_nA.csv'
    a=np.loadtxt(path,delimiter=',')
    assert a.shape==(128,128) and np.isfinite(a).all()
    return a,hashlib.sha256(path.read_bytes()).hexdigest()
def draw(ax,a,norm,method='nearest'):
    artist=ax.imshow(a,cmap=warm,norm=norm,interpolation=method,interpolation_stage='data',origin='upper')
    ax.set_xticks([]);ax.set_yticks([])
    for sp in ax.spines.values():sp.set_visible(False)
    return artist
def fmt(x):
    if not x:return '0'
    return ('%.3g'%x).replace('-','−')
def bar(fig,im,x,y,w,ticks):
    ax=fig.add_axes([x,y,w,.016])
    c=fig.colorbar(im,cax=ax,orientation='horizontal',ticks=ticks,format=FuncFormatter(lambda x,p:fmt(x)))
    c.outline.set_visible(False)
    c.ax.tick_params(length=0,pad=4,labelsize=9.5,colors=muted)
    labels=c.ax.get_xticklabels()
    labels[0].set_ha('left')
    labels[-1].set_ha('right')
def mark(ax,roi):
    row,col,n=roi
    for color,lw in [('#111111',2.6),('#aaffe3',1.4)]:
        ax.add_patch(Rectangle((col-.5,row-.5),n,n,fc='none',ec=color,lw=lw))
def save(fig,file):
    fig.savefig(out/file,dpi=args.dpi,facecolor='#fcfbf8')
    plt.close(fig)
def comparison(t,raw,detail,score,unit,roi,zoom):
    row,col,n=roi
    if zoom:
        sl=np.s_[row:row+n,col:col+n]
        raw,detail,score=raw[sl],detail[sl],score[sl]
    fig=plt.figure(figsize=(12,5.74))
    label='局部放大' if zoom else '整帧对照'
    title(fig,.032,.936,'HOPG 扫描电流   /   '+label,17,True)
    title(fig,.968,.936,'2026.12.28     '+time(t),11.5,False,muted,'right')
    part=f'第 {row+1}–{row+n} 行、第 {col+1}–{col+n} 列'
    loc=(f'{n} × {n} 像素    ·    '+part+'    ·    与整帧方框对应') if zoom else ('128 × 128 像素    ·    绿色方框为所选局部，'+part)
    title(fig,.032,.866,loc,10.5,False,muted)
    l,h=map(float,np.percentile(raw,[1,99]))
    b=float(np.percentile(np.abs(detail),98.5))
    p=float(np.percentile(score,99.5))
    # Color bars show the displayed ranges, not acquisition limits.
    bounds=[Normalize(l,h,clip=True),Normalize(-b,b,clip=True),PowerNorm(.60,vmin=0,vmax=1,clip=True)]
    panels=[raw,detail,score/p]
    labels=['原始电流  /  '+unit,'去背景后的电流起伏  /  '+unit,'亮斑检测响应  /  相对值']
    ticks=[[l,0 if l<-.28*h else (l+h)*.5,h],[-b,0,b],[0,.3,1]]
    width=.293
    for j,x in enumerate([.032,.3535,.675]):
        title(fig,x,.793,labels[j],11.7,True,accent if j==2 else ink)
        ax=fig.add_axes([x,.144,width,width*12/5.74])
        im=draw(ax,panels[j],bounds[j],['nearest','bilinear','bicubic'][j])
        if not zoom: mark(ax,roi)
        bar(fig,im,x,.116,width,ticks[j])
    title(fig,.032,.029,'右图突出局部峰值，噪声也会形成圆形亮斑。不能据此确定原子位置。',10,False,muted)
    save(fig,t+('_局部对照.png' if zoom else '_整帧对照.png'))
    return {'raw_range':[l,h],'detail_range':[-b,b],'response_reference':p}

def feature(t,score,roi):
    i,j,n=roi
    view=score[i:i+n,j:j+n]
    upper=np.percentile(view,99.5)
    fig=plt.figure(figsize=(6.9,8.12))
    title(fig,.045,.954,'HOPG  /  亮斑检测响应',15.7,True)
    title(fig,.953,.954,time(t)+'  ·  '+str(n)+' × '+str(n)+' px',10.5,False,muted,'right')
    ax=fig.add_axes([.045,.925-.91*6.9/8.12,.91,.91*6.9/8.12])
    im=draw(ax,view/upper,PowerNorm(.6,vmin=0,vmax=1,clip=True),'bicubic')
    bar(fig,im,.054,.116,.892,[0,.1,.3,.6,1])
    title(fig,.045,.043,'电流局部峰值的相对响应。噪声也会形成亮斑，不能据此确定原子位置。',10.0,False,muted)
    save(fig,t+'_亮斑检测.png')
def control(t,raw,score,roi):
    rng=np.random.default_rng(20261228)
    # Shift rows independently and rerun the whole pipeline. Fix the area and color scale.
    shifted=np.array([np.roll(r,int(k)) for r,k in zip(raw,rng.integers(0,128,size=128))])
    null=process(shifted)[2]
    i,j,n=roi
    ref=float(np.percentile(score[i:i+n,j:j+n],99.5))
    fig=plt.figure(figsize=(9.4,5.72))
    title(fig,.041,.937,'亮斑检测的随机错行对照',16,True)
    title(fig,.958,.937,time(t)+'  ·  同一色阶',11,False,muted,'right')
    for x,arr,name in [(.041,score,'保留原始行位置'),(.519,null,'每行随机平移后重新处理')]:
        title(fig,x,.857,name,11.5,True)
        ax=fig.add_axes([x,.101,.438,.438*9.4/5.72])
        draw(ax,arr[i:i+n,j:j+n]/ref,PowerNorm(.6,vmin=0,vmax=1,clip=True),'bicubic')
    title(fig,.041,.047,'打乱行间对应关系后仍能看到圆亮斑。单凭外观不能确认石墨晶格。',10.7,False,muted)
    save(fig,t+'_错行对照.png')
frames={'025439':(32,37,24),'025834':(84,67,24),'003035':(44,20,56)}
metadata={'versions':{'numpy':np.__version__,'scipy':scipy.__version__,'matplotlib':mpl.__version__}}
early,hash0=read('003028')
assert np.array_equal(early,read('003035')[0])
metadata['003028_duplicate_of_003035']=hash0
for t,roi in frames.items():
    raw,digest=read(t)
    unit='pA' if t=='025439' else 'nA'
    if unit=='pA':
        raw=1000*raw
    r,d,b=process(raw)
    full=comparison(t,raw,d,b,unit,roi,False)
    part=comparison(t,raw,d,b,unit,roi,True)
    metadata[t]={'source_sha256':digest,'unit':unit,'roi_row_col_size_zero_based':roi,'full':full,'crop':part}
    for suffix,m in [('level_'+unit,r),('detail_'+unit,d),('response_relative',b/full['response_reference'])]:
        assert np.all(np.isfinite(m))
        np.savetxt(out/'data'/f'{t}_{suffix}.csv',m,delimiter=',',fmt='%.10g')
    if t=='025439':
        feature(t,b,roi)
        control(t,raw,b,roi)
    print(t, 'Location',roi, 'full-frame display bounds',full)
(out/'data'/'parameters.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
