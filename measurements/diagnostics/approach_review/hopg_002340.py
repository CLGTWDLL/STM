"""Compare raw arrays from the 00:23:40 HOPG session. No device access."""
import json
import numpy as np
import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from review import HERE, DIAG, review, line_level


SRC = DIAG / 'auto_image' / 'runs' / 'run_20261229_002340'


def adjacent(a):
    def r(u, v):
        return float(np.corrcoef(u.ravel(), v.ravel())[0, 1])
    return dict(along_y=r(a[:, 1:], a[:, :-1]), across_x=r(a[1:], a[:-1]))


def shift_check(f, r):
    # Exploratory upper bound for an integer translation in the stated window.
    best = (-2, None, None)
    for x in range(-3, 4):
        for y in range(-4, 5):
            a = f[max(x, 0):min(len(f), len(f)+x), max(y, 0):min(64, 64+y)]
            b = r[max(-x, 0):min(len(r), len(r)-x), max(-y, 0):min(64, 64-y)]
            best = max(best, (float(np.corrcoef(a.ravel(), b.ravel())[0, 1]), x, y))
    return dict(best_r=best[0], x=best[1], y=best[2])


def test_mains(a):
    # At 2 groups per pixel under PID the nominal spacing within a row is
    # 2 ms, *excluding* retrace. No measured pixel timestamps in this export.
    x = np.arange(a.shape[1])
    phi = 2*np.pi*50*.002*x
    design = np.column_stack([np.ones_like(x), x, np.cos(phi), np.sin(phi)])
    residual = a.T - design @ np.linalg.lstsq(design, a.T, rcond=None)[0]
    return float(1 - np.sum(residual**2)/np.sum(line_level(a)**2))


def draw(zp, fft, current, pairs, details):
    plt.rcParams.update({'font.family':'Microsoft YaHei', 'axes.unicode_minus':False})
    fig = plt.figure(figsize=(11.6, 11.1), dpi=140, facecolor='#f8fafc')
    w, h = fig.get_size_inches()
    ink, sub, accent = '#132f43', '#425b6e', '#006d73'
    zmap = LinearSegmentedColormap.from_list('codes',
        ['#132947', '#255686', '#a0cbdc', '#fffaf0', '#ffcc85', '#dc622e', '#791d19'])

    def note(x, y, s, size=10, c=ink, weight='normal', align='left'):
        fig.text(x, y, s, fontsize=size, color=c, weight=weight, ha=align, va='center')

    def raster(x, top, width, a, title, cmap, lo, hi):
        height = width*w/h * a.shape[0]/a.shape[1]
        ax = fig.add_axes([x, top-height, width, height])
        ax.imshow(a, cmap=cmap, vmin=lo, vmax=hi, interpolation='nearest', aspect='equal')
        ax.set_axis_off()
        note(x, top+.019, title, 10.3, ink, 'bold')

    note(.042,.962,'HOPG  |  同一片区域的细纹能否复现？',19,ink,'bold')
    note(.042,.924,'2026-12-29  00:23:40    /    64 × 64 像素    /    +200 mV    /    设定 0.85 nA    /    正扫 24.53 秒',10,sub)
    raster(.042,.861,.284,zp,'01    正扫 Z  ·  去平面',zmap,-600,600)
    raster(.358,.861,.284,fft,'02    Z 的二维频谱  ·  对数功率','magma',-65,0)
    raster(.674,.861,.284,current,'03    正扫电流  ·  每像素平均值','viridis',.65,1.05)
    note(.042,.545,'色阶  −600 至 +600 DAC 码',9,sub)
    note(.358,.545,'二维 Hann 窗，−65 至 0 dB',9,sub)
    note(.674,.545,'色阶  0.65 至 1.05 nA',9,sub)
    note(.042,.497,'正反扫重叠区  |  两次反扫均沿 X 轴反向，已按指令行号对齐',13,accent,'bold')
    note(.042,.465,'只去除每行的直线趋势。下方四幅 Z 图共用色阶（±450 DAC 码），未平滑、补点或移动图案。',9.6,sub)
    for idx, (ref, rev, r) in enumerate(pairs):
        n = len(ref)
        top = [.411,.154][idx]
        raster(.042, top, .439, ref, f'正扫末 {n} 行   /   第 {65-n} 至 64 行', zmap,-450,450)
        raster(.519, top, .439, rev, f'第 {idx+1} 次反扫  ·  {n} 行      细纹相关系数  r = {r:+.3f}', zmap,-450,450)
    note(.042,.017,'横向为快轴 Y，纵向为慢轴 X。X、Y 未独立标定，图中长度均以像素表示。色阶只影响显示，统计采用完整数值。',8.8,sub)
    fig.savefig(HERE / 'hopg_002340.png', facecolor=fig.get_facecolor())
    plt.close(fig)


def main():
    details = review(SRC)
    def read(name):
        return [np.loadtxt(SRC/name/p, delimiter=',') for p in ('Z.csv','Current_nA.csv')]
    z, i = read('scan1_fwd')
    y, x = np.indices(z.shape)
    design = np.column_stack([x.ravel(), y.ravel(), np.ones(z.size)])
    zp = z - (design @ np.linalg.lstsq(design, z.ravel(), rcond=None)[0]).reshape(z.shape)
    fft = np.abs(np.fft.fftshift(np.fft.fft2(zp * np.outer(np.hanning(64), np.hanning(64)))))
    fft = 20*np.log10(np.maximum(fft/fft.max(), 1e-10))
    details['forward'] = {}
    for ch, v in [('z',z),('current',i)]:
        a = line_level(v)
        energy = np.sum(a**2, axis=1)
        top = energy.argsort()[-3:]
        details['forward'][ch] = dict(line_residual_adjacent_r=adjacent(a),
            top_rows_1based=(top+1).tolist(), top_three_residual_power=float(energy[top].sum()/energy.sum()),
            incremental_r2_50hz_assuming_2ms=test_mains(v))
    pairs = []
    for name, comp in details['comparisons'].items():
        assert comp['reversed_axis']=='X'
        n = comp['rows']
        rz, ri = read(name)
        for ch, v, rev in [('z',z,rz),('current',i,ri)]:
            a, b = line_level(v[-n:]), line_level(rev[::-1])
            comp[ch]['best_shift_x3_y4'] = shift_check(a,b)
            if ch=='z':
                pairs.append((a,b,comp[ch]['line_r']))
    assert [len(p[0]) for p in pairs] == [27,16]
    details['notes'] = ['Uncalibrated command space. Partial frames use the first rows of the original grid.',
                        'FFT screening band 8 to 20.48 cycles per image, angular half width 8 degrees.',
                        '50 Hz fit uses nominal within-row timing only. No pixel timestamps are available.',
                        'A fault is logged for each partial image. Exact underlying causes are not resolved.']
    (HERE/'hopg_002340.json').write_text(json.dumps(details, ensure_ascii=False, indent=2, allow_nan=False),encoding='utf8')
    draw(zp,fft,i,pairs,details)
    print(details['forward'],details['comparisons'])


if __name__=='__main__':
    main()
