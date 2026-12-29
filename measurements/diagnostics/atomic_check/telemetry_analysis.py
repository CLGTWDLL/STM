"""Read three already-recorded current.csv files and render a static report.

Run python -B telemetry_analysis.py. No serial, controller or GUI dependencies.
The first-stage peak search has no target frequency. Alias enumeration tests
consistency, not cause. Diagnostic bands do not imply statistical significance.
"""
from itertools import product
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.signal import detrend, find_peaks
from scipy.optimize import minimize_scalar
import matplotlib as mpl

mpl.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties


HERE = Path(__file__).resolve().parent
RECORDINGS = ("225933_462715", "225949_416489", "230005_667076")
MAX_SOURCE_HZ = 500.
MIN_BAND_HZ = 5.
NFFT = 65536


def fold(source, fs):
    return abs((source + .5*fs) % fs - .5*fs)


def spectrum(y, fs):
    """One-sided window-coherent sinusoid amplitude. DC and Nyquist excluded."""
    window = np.hanning(len(y))
    w = detrend(y) * window * (2/window.sum())
    f = np.fft.rfftfreq(NFFT, 1/fs)[1:-1]
    amp = abs(np.fft.rfft(w, n=NFFT))[1:-1]
    t = np.arange(len(y))/fs
    def exact(hz):
        return float(abs(w @ np.exp(-2j*np.pi*hz*t)))
    def refine(i):
        peak = minimize_scalar(lambda hz: -exact(hz),
                               bounds=(f[i-1], f[i+1]), method="bounded")
        return peak.x, -peak.fun
    peaks = find_peaks(amp, distance=round(2*NFFT/len(y)))[0]
    peaks = sorted(peaks, key=lambda j: -amp[j])
    hf = [j for j in peaks if f[j] >= MIN_BAND_HZ]
    return f, amp, peaks, hf, refine, exact


def stats(t, y):
    start, end = np.mean(y[t < 1]), np.mean(y[t > t[-1]-1])
    return dict(mean_pA=y.mean(), median_pA=np.median(y), sd_pA=y.std(),
                min_pA=y.min(), max_pA=y.max(), p05_p95_pA=np.percentile(y, [5, 95]).tolist(),
                first_second_mean_pA=start, last_second_mean_pA=end,
                last_minus_first_pA=end-start, linear_slope_pA_s=np.polyfit(t, y, 1)[0],
                detrended_sd_pA=detrend(y).std())


def inspect(path):
    meta = json.loads((path.parent/"session.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if (meta["result"] != "recorded" or meta["crc"] or
            digest != meta["hashes"]["current.csv"]):
        raise ValueError(f"Recording or integrity error in {path}")
    a = np.genfromtxt(path, names=True, delimiter=",", encoding="utf-8")
    keys = ("x", "y", "z", "bias", "stepper", "range", "state")
    if (len(a) != meta["frames"] or not np.all(a["valid"] == 1) or
            not np.all(a["state"] == 0) or any(np.ptp(a[k]) for k in keys)):
        raise ValueError(f"Unexpected state or incomplete telemetry in {path}")
    n = len(a)
    t = (a["ms"]-a["ms"][0])/1000.
    fs = 1/np.polyfit(np.arange(n), t, 1)[0]
    nominal = meta["rate"]
    if not np.all(abs(np.diff(t)-1/nominal) < .002) or abs(fs-nominal) > .1:
        raise ValueError(f"Nonuniform record or missing packet in {path}")
    raw, avg = a["raw_nA"]*1000, a["filtered_nA"]*1000
    if not (np.isfinite(raw).all() and np.isfinite(avg).all()):
        raise ValueError(f"Non-finite current in {path}")
    f, mag, peaks, hf, refine, exact = spectrum(raw, fs)
    _, _, _, _, _, filtered_tone = spectrum(avg, fs)
    df = fs/n
    def measure(j):
        freq, amp = refine(j)
        sep = abs(f-freq)
        floor = np.median(mag[(sep >= 2*df) & (sep <= 2)])
        phase = np.arange(n)*2*np.pi*freq/fs
        design = np.column_stack([np.ones(n), np.arange(n), np.sin(phase), np.cos(phase)])
        coeff = np.linalg.lstsq(design, raw, rcond=None)[0]
        return dict(freq_hz=freq, raw_peak_pA=amp,
                    filtered_at_same_frequency_pA=filtered_tone(freq),
                    local_median_pA=floor, above_local_median_dB=20*np.log10(amp/floor),
                    unwindowed_fit_peak_pA=np.linalg.norm(coeff[-2:]),
                    fraction_of_detrended_variance=1-np.var(raw-design@coeff)/np.var(detrend(raw)))
    peak = measure(hf[0])
    # Targeted follow-up at the 150 Hz alias. Not an independent peak discovery.
    third_expected = fold(150., fs)
    nearby = [j for j in hf if abs(f[j]-third_expected) < max(.3, 3*df)]
    third = measure(nearby[0]) if nearby else None
    if third:
        third.update(rank_above_5Hz=hf.index(nearby[0])+1,
                     nearest_150Hz_branch=150+np.sign(150-round(150/fs)*fs)*
                     (third["freq_hz"]-third_expected))
    info = dict(path=path.relative_to(HERE).as_posix(), sha256=digest, start=meta["start"],
                samples=n, crc_errors=meta["crc"], span_s=t[-1], rate_nominal_hz=nominal,
                fs_est_hz=fs, nyquist_hz=fs/2, native_bin_hz=df,
                frame_gap_ms=np.unique(np.diff(a["ms"])).astype(int).tolist(),
                fixed={k:int(a[k][0]) for k in keys}, raw=stats(t, raw),
                filtered=stats(t, avg), raw_peak_above_5Hz=peak,
                strongest_raw_peak_all_hz=refine(peaks[0])[0],
                top_peaks_above_5Hz=[dict(freq_hz=hz, peak_pA=amp)
                                     for hz, amp in map(refine, hf[:6])],
                predicted_50Hz_alias_hz=fold(50, fs), inferred_fs_minus_peak_hz=fs-peak["freq_hz"],
                predicted_150Hz_alias_hz=third_expected, near_150Hz_alias=third,
                raw_at_predicted_50Hz_alias_pA=exact(fold(50., fs)))
    return info, (t, avg, f, mag)


def candidates(records):
    """Enumerate all folded-frequency branches under one-bin tolerance."""
    intervals = []
    for r in records:
        fs, df = r["fs_est_hz"], r["native_bin_hz"]
        p = r["raw_peak_above_5Hz"]["freq_hz"]
        intervals.append([(freq-df, freq+df) for k in range(int(MAX_SOURCE_HZ/fs)+2)
                          for freq in (k*fs-p, k*fs+p) if -df <= freq <= MAX_SOURCE_HZ+df])
    result = []
    for combo in product(*intervals):
        lo, hi = max(0., max(x[0] for x in combo)), min(MAX_SOURCE_HZ, min(x[1] for x in combo))
        if lo <= hi:
            result.append([lo, hi])
    return result


def render(records, traces, intervals):
    mpl.rcParams.update({"font.sans-serif":["Microsoft YaHei", "DejaVu Sans"],
                         "axes.unicode_minus":False, "font.size":11})
    family = Path("C:/Windows/Fonts")
    def font(sz, bold=False):
        tt = family/("msyhbd.ttc" if bold else "msyh.ttc")
        return (FontProperties(fname=str(tt), size=sz) if tt.is_file()
                else FontProperties(family=["Noto Sans CJK SC", "SimHei"], size=sz))
    ink, muted = "#162f3e", "#506471"
    blue, rust, teal = "#194f70", "#ae4018", "#00716a"
    fig = plt.figure(figsize=(13.55, 8.55), facecolor="white")
    def label(x, y, s, size=11, color=ink, bold=False, ha="left"):
        fig.text(x, y, s, ha=ha, va="center", color=color, fontproperties=font(size, bold))
    def axis(x, y, w, h):
        ax = fig.add_axes([x, y, w, h])
        ax.set_axisbelow(True)
        ax.grid(axis="y", lw=.8, color="#dde6ea")
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.tick_params(length=0, pad=5, labelsize=9.2, labelcolor=muted)
        return ax
    label(.032,.951,"固定坐标下的电流变化与频率折叠",20,ink,True)
    label(.963,.95,"STM    /    2026.12.28",11,muted,False,"right")
    fixed = records[0]["fixed"]
    label(.033,.895,f"三段独立记录，X = {fixed['x']}，Y = {fixed['y']}，Z = {fixed['z']}。"
          "左侧为固件滤波电流，右侧为原始遥测电流的单边振幅谱。", 11.2,muted)
    label(.155,.825,"定点电流    /    pA",13,ink,True)
    label(.540,.825,"5 Hz 以上频谱    /    峰值振幅 pA",13,ink,True)
    for i,(r,(t, avg, f, mag)) in enumerate(zip(records, traces)):
        y = .607-i*.218
        label(.034,y+.131,f"{r['rate_nominal_hz']} Hz",15.8,blue,True)
        label(.034,y+.087,r["start"][11:19],10,muted)
        label(.034,y+.046,f"{r['samples']} 点",10,muted)
        ax = axis(.154,y,.322,.161)
        ax.plot(t, avg, lw=.63, color="#84aaaa")
        groups = np.floor(t*4).astype(int)
        ax.plot([t[groups==g].mean() for g in np.unique(groups)],
                [avg[groups==g].mean() for g in np.unique(groups)], lw=1.7, color=teal)
        ax.set_ylim(0,515)
        ax.set_yticks([0,200,400])
        end = round(r["samples"]/r["rate_nominal_hz"])
        ax.set_xlim(0,end)
        ax.set_xticks(np.linspace(0,end,6 if end==5 else 5))
        ax.text(.99,.96,f"首尾差  {r['filtered']['last_minus_first_pA']:.0f} pA",
                transform=ax.transAxes,va="top",ha="right",color=teal,fontproperties=font(10,True))
        ax = axis(.54,y,.421,.161)
        ax.set_xlim(5,50)
        ax.set_ylim(0,43)
        ax.set_xticks([5,10,20,30,40,50])
        ax.set_yticks([0,15,30])
        ax.axvspan(r["nyquist_hz"],50,color="#eef2f3",zorder=0)
        ax.plot(f[f>=5],mag[f>=5],color=blue,lw=.9)
        peak=r["raw_peak_above_5Hz"]
        px, py=peak["freq_hz"],peak["raw_peak_pA"]
        ax.scatter([px],[py],s=34,color=rust,zorder=4)
        ax.text(px-.6,py+2.1,f"{px:.2f} Hz",color=rust,ha="right",fontproperties=font(10.8,True))
    label(.315,.122,"各段经过时间 / s",10.5,muted,ha="center")
    label(.75,.122,"观测频率 / Hz",10.5,muted,ha="center")
    if intervals:
        s = "、".join(f"{l:.2f}–{h:.2f}" for l,h in intervals)
        label(.033,.068,f"0–500 Hz 内，三段高频主峰的共同折叠解为 {s} Hz。频率匹配不能定位干扰源。",11.6,ink,True)
    label(.033,.025,"深绿线为每 0.25 s 均值，首尾差取最后与最初各 1 s 的均值之差。灰区超过奈奎斯特频率。共同解以一个原生频格为容差。",9.8,muted)
    fig.savefig(HERE/"telemetry.png", dpi=156, facecolor="white")
    plt.close(fig)


def main():
    recordings = [inspect(HERE/"runs"/("fixed_20261228_"+tag)/"current.csv") for tag in RECORDINGS]
    records, traces = zip(*recordings)
    if any(q["fixed"] != records[0]["fixed"] for q in records):
        raise ValueError("The controller states differ between recordings")
    intervals = candidates(records)
    obj = dict(
        scope="Three separate idle-controller recordings with fixed commanded outputs. No scanner displacement measurement.",
        methods=dict(timebase="Fit device milliseconds against packet index. FFT assumes uniformly spaced transmissions, not exact ADC aperture times.",
                     spectra="nA to pA; remove linear trend; Hann coherent-gain corrected peak amplitude; zero-padding for display only.",
                     alias_search="Strongest local maximum >=5 Hz below each Nyquist. Test all k*fs +/- peak in 0..500 Hz, allowing +/-fs/N in each run. Heuristic tolerance, not a confidence interval.",
                     strength="dB above median amplitude within 2 Hz excluding +/-2 native bins. Variance fraction: OLS improvement from one sinusoid over affine trend.",
                     drift="Device-time linear slope and last minus first one-second means. No attribution to thermal or mechanical drift.",
                     follow_up="150 Hz check is targeted. Harmonic assignment and frequency above sampled Nyquist are not unique without assumptions.",
                     limitations="The streams can support a common time-dependent disturbance but cannot identify its physical origin or establish stable tunneling. Filtered idle telemetry uses a different path from imaging."),
        common_source_intervals_hz=intervals, records=records)
    (HERE/"telemetry.json").write_text(json.dumps(obj, ensure_ascii=False, indent=2,
                                                   allow_nan=False)+"\n",encoding="utf-8")
    render(records, traces, intervals)
    print("Common intervals (Hz):", intervals)
    for r in records:
        p=r["raw_peak_above_5Hz"]
        print("%d Hz: %.3f Hz, %.2f pA, %.1f dB, filtered delta %.2f pA" %
              (r["rate_nominal_hz"], p["freq_hz"], p["raw_peak_pA"],
               p["above_local_median_dB"], r["filtered"]["last_minus_first_pA"]))


if __name__ == "__main__":
    main()
