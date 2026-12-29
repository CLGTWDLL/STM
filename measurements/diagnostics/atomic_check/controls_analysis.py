"""Offline analysis of the 2026-12-28 zero-span scan controls.

Run with python -B controls_analysis.py. This script only reads archived
stationary_* data and writes controls.json and controls.png alongside itself.
It has no controller, serial, GUI or other project imports.
"""
import hashlib
import json
from pathlib import Path

import matplotlib as mpl
import numpy as np
from scipy.optimize import minimize_scalar
from scipy.signal import detrend, find_peaks

mpl.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties


HERE = Path(__file__).resolve().parent
COMMANDS = dict(x=30768, y=30773, z=40000, bias=32440, stepper=24817)
CHUNK = 64
LOW = 5.0


def fold(freq, fs):
    return abs((freq + fs / 2) % fs - fs / 2)


def load_data(folder, meta):
    """Check local integrity and the observed command codes. No origin guarantee."""
    if meta["result"] != "recorded" or meta["crc"] != 0:
        raise ValueError(f"Bad recording or CRC count in {folder}")
    if (meta["experiment"] != "stationary time series, no spatial extent"
            or meta["fixed_codes"] + [meta["stepper"]] != list(COMMANDS.values())
            or (meta["range_index"], meta["preamp_MOhm"], meta["h2_cal"],
                meta["offset_nA"]) != (3, 100, True, 0)):
        raise ValueError(f"Unexpected acquisition settings in {folder}")
    for name in ("current.csv", "monitor.csv", "rx.bin"):
        if hashlib.sha256((folder/name).read_bytes()).hexdigest() != meta["hashes"][name]:
            raise ValueError(f"Digest mismatch in {folder/name}")
    def csv(name):
        return np.genfromtxt(folder/name, names=True, delimiter=",", encoding="utf-8")
    a, monitor = csv("current.csv"), csv("monitor.csv")
    rows, cols = meta["shape"]
    n = len(a)
    if (n != rows * cols or n != meta["points"] or n % CHUNK or n < 3*CHUNK
            or not np.all(a["row"] == np.arange(n)//cols)
            or not np.all(a["col"] == np.arange(n)%cols)
            or not np.all(a["Z_command"] == COMMANDS["z"])
            or not np.all((0 < a["ADC"]) & (a["ADC"] < 65535))
            or not np.isfinite(a["current_nA"]).all()):
        raise ValueError(f"Unexpected sample values or layout in {folder}")
    if (any(np.any(monitor[k] != v) for k, v in COMMANDS.items())
            or set(monitor["state"]) != {0, 5}):
        raise ValueError(f"Unexpected monitor values in {folder}")
    batches = a["chunk_end_s"].reshape(-1, CHUNK)
    if not (np.all(np.ptp(batches, axis=1) == 0) and np.all(np.diff(batches[:, 0]) > 0)):
        raise ValueError(f"Unexpected timestamp sequence in {folder}")
    times = batches[:, 0]
    index = np.arange(1, len(times) + 1)*CHUNK
    dt, intercept = np.polyfit(index, times, 1)
    error_ms = (times - (dt*index + intercept))*1e3
    timing = dict(chunks=len(times), points_per_chunk=CHUNK, estimated_point_ms=1e3*dt,
                  fs_hz=1/dt, nyquist_hz=.5/dt, native_bin_hz=1/(n*dt),
                  span_s=dt*(n-1), fit_intercept_s=intercept,
                  receipt_fit_rms_ms=np.sqrt(np.mean(error_ms**2)),
                  receipt_fit_max_abs_ms=np.max(abs(error_ms)),
                  batch_min_median_max_ms=np.percentile(np.diff(times)*1e3, [0, 50, 100]).tolist())
    return timing, a["current_nA"]*1000, len(monitor)


def spectra(y, fs):
    n = len(y)
    t = np.arange(n)/fs
    w = np.hanning(n)
    z = detrend(y)
    wy = z*w*(2/w.sum())
    nfft = max(131072, 32*n)
    f = np.fft.rfftfreq(nfft, 1/fs)[1:-1]
    amp = abs(np.fft.rfft(wy, n=nfft))[1:-1]
    def amplitude(hz):
        return float(abs(wy @ np.exp(-2j*np.pi*hz*t)))
    def refine(j):
        low, high = f[max(0, j-1)], f[min(len(f)-1, j+1)]
        r = minimize_scalar(lambda h: -amplitude(h), bounds=(low, high), method="bounded")
        return dict(freq_hz=r.x, peak_pA=-r.fun, points_per_cycle=fs/r.x)

    # Full observed band first. There is no 50 Hz prior in this search.
    start = np.searchsorted(f, LOW, side="right")
    best = start + np.argmax(amp[start:])
    top = refine(best)
    freq = top["freq_hz"]
    phase = 2*np.pi*freq*t
    design = np.column_stack([np.ones(n), t, np.cos(phase), np.sin(phase)])
    beta = np.linalg.lstsq(design, y, rcond=None)[0]
    residual = y - design@beta
    sep = abs(f-freq)
    local = np.median(amp[(sep >= 2*fs/n) & (sep <= 3)])
    top.update(above_local_median_dB=20*np.log10(top["peak_pA"]/local),
               ols_peak_pA=np.linalg.norm(beta[-2:]),
               fraction_of_detrended_variance=1-np.var(residual)/np.var(z),
               residual_sd_pA=residual.std())
    peaks = find_peaks(amp, distance=round(2*nfft/n))[0]
    ranked = sorted(peaks[f[peaks] > LOW], key=lambda i: -amp[i])
    # Targeted checks follow the blind search. A fold is a prediction, not a detection.
    def check(source):
        predicted = fold(source, fs)
        near = peaks[abs(f[peaks] - predicted) <= fs/n]
        return dict(expected_observed_hz=predicted,
                    peak_amplitude_at_prediction_pA=amplitude(predicted),
                    strongest_local_max_within_one_bin=refine(near[amp[near].argmax()]) if len(near) else None)
    spectrum = dict(strongest_above_5Hz=top, strongest_all_nonzero=refine(np.argmax(amp)),
                    top_local_maxima_above_5Hz=[refine(i) for i in ranked[:6]],
                    hypothesis_50Hz=check(50.), hypothesis_150Hz=check(150.))
    return spectrum, (f[start:], amp[start:])


def inspect(folder, meta):
    timing, y, monitor_rows = load_data(folder, meta)
    fs = timing["fs_hz"]
    t = np.arange(len(y))/fs
    first, last = y[t < 1].mean(), y[t > t[-1]-1].mean()
    stats = dict(mean_pA=y.mean(), min_pA=y.min(), max_pA=y.max(),
                 p05_median_p95_pA=np.percentile(y, [5, 50, 95]).tolist(),
                 sd_pA=y.std(), detrended_sd_pA=detrend(y).std(),
                 adjacent_diff_sd_pA=np.diff(y).std(), slope_pA_per_s=np.polyfit(t, y, 1)[0],
                 first_second_mean_pA=first, last_second_mean_pA=last,
                 last_minus_first_pA=last-first)
    spectrum, trace = spectra(y, fs)
    record = dict(folder=folder.relative_to(HERE).as_posix(), start=meta["start"],
                  hashes=meta["hashes"], crc_errors=meta["crc"], monitor_samples=monitor_rows,
                  profile=meta["profile"], averages=meta["samples"], num_points=len(y),
                  shape=meta["shape"], timing=timing, current=stats, spectrum=spectrum)
    return record, (t, y, *trace)


def plot(records, traces):
    mpl.rcParams.update({"font.sans-serif":["Microsoft YaHei", "DejaVu Sans"],
                         "axes.unicode_minus":False, "font.size":10})
    def font(size, bold=False):
        path = Path("C:/Windows/Fonts")/("msyhbd.ttc" if bold else "msyh.ttc")
        return (FontProperties(fname=str(path), size=size) if path.is_file()
                else FontProperties(family=["Noto Sans CJK SC", "SimHei"], size=size))
    ink, muted, blue, rust, teal = "#162f3e", "#506471", "#194f70", "#ad421c", "#00716a"
    pitch, width = 1.26, 15.0
    height = 3.02 + len(records)*pitch
    fig = plt.figure(figsize=(width, height), facecolor="white")
    def label(x, y, s, size=11, color=ink, bold=False, ha="left"):
        fig.text(x/width, 1-y/height, s, ha=ha, va="center", color=color,
                 fontproperties=font(size, bold))
    def axis(x, y, w):
        ax = fig.add_axes([x/width, 1-(y+.85)/height, w/width, .85/height])
        ax.set_axisbelow(True)
        ax.grid(axis="y", lw=.65, color="#dbe4e8")
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.tick_params(length=0, pad=3, labelsize=8.8, labelcolor=muted, which="both")
        return ax
    label(.36,.35,"零跨度对照    固定坐标下的电流周期与采样间隔",20,ink,True)
    label(14.59,.35,"STM    /    2026.12.28",11,muted,False,"right")
    total = sum(r["num_points"] for r in records)
    label(.37,.81,f"X、Y、Z 指令固定在 30768、30773、40000。共 {total:,} 个定点电流读数，每 64 点共享一个接收时戳，按批末序号线性拟合点间隔。",11.3,muted)
    label(.37,1.28,"每点平均",12,ink,True)
    label(2.16,1.28,"电流 / pA    ·    横轴为经过时间 / s",11.5,ink,True)
    label(6.19,1.28,"单边振幅 / pA    ·    横轴为频率 / Hz",11.5,ink,True)
    for x, header in [(10.8,"最强峰"), (11.88,"点 / 周期"), (12.98,"波动"), (14.07,"首尾差")]:
        label(x,1.20,header,11.6,ink,True,"center")
        label(x,1.44,"Hz" if x==10.8 else ("点" if x==11.88 else "pA"),9.5,muted,False,"center")
    for i,(r,(t,y,f,mag)) in enumerate(zip(records,traces)):
        p = 1.67+i*pitch
        timing, stats = r["timing"], r["current"]
        pk = r["spectrum"]["strongest_above_5Hz"]
        label(.37,p+.16,f"{r['averages']} 组",13.2,blue,True)
        label(.37,p+.46,f"{timing['estimated_point_ms']:.3f} ms / 点",10,muted)
        label(.37,p+.73,r["start"][11:19],9.6,muted)
        ax = axis(2.16,p,3.52)
        ax.plot(t,y,color="#9abfc2",lw=.48)
        k = np.floor(t*10).astype(int)
        count = np.bincount(k)
        ax.plot(np.bincount(k,t)/count, np.bincount(k,y)/count, color=teal,lw=1.5)
        ax.set_xlim(0,t[-1])
        ax.set_ylim(-100,450)
        ax.set_yticks([0,200,400])
        ax = axis(6.19,p,3.91)
        ax.set_xscale("log")
        ax.set_xlim(5,1000)
        ax.set_ylim(0,26)
        ax.set_yticks([0,10,20])
        ticks = [5,10,20,50,100,200,500,1000]
        ax.set_xticks(ticks, labels=ticks)
        ax.axvspan(timing["nyquist_hz"],1000,color="#edf1f4",zorder=0)
        ax.plot(f,mag,lw=.74,color=blue)
        ax.scatter([pk["freq_hz"]],[pk["peak_pA"]],s=28,color=rust,zorder=4)
        label(10.8,p+.43,f"{pk['freq_hz']:.2f}",13,rust,True,"center")
        label(11.88,p+.43,f"{pk['points_per_cycle']:.2f}",13,blue,True,"center")
        label(12.98,p+.43,f"{stats['detrended_sd_pA']:.1f}",12,ink,False,"center")
        label(14.07,p+.43,f"{stats['last_minus_first_pA']:+.1f}",12,ink,False,"center")
    bottom = 1.67+pitch*len(records)
    slow = next(r for r in records if r["averages"] == 20)
    alias = slow["spectrum"]["hypothesis_50Hz"]["expected_observed_hz"]
    label(.37,bottom+.06,f"20 组平均时每秒约 {slow['timing']['fs_hz']:.2f} 点，50 Hz 会折叠到 {alias:.2f} Hz，落在图示频带之外。低采样率下无法据此判定干扰已消失。",11.6,ink,True)
    label(.37,bottom+.48,"浅绿为逐点电流，深绿为每 0.1 s 的均值。频谱去线性趋势并加 Hann 窗，红点为 5 Hz 到奈奎斯特频率之间的最强峰。灰区超出可观测频带。",10.1,muted)
    label(.37,bottom+.84,"波动取去线性趋势后的标准差，首尾差取末秒减首秒的均值。各段分时采集，无法单独归因于平均组数。这些记录没有空间跨度，不能用于判定晶格。",10.1,muted)
    fig.savefig(HERE/"controls.png",dpi=155,facecolor="white")
    plt.close(fig)


def main():
    pairs, skipped = [], []
    for folder in sorted((HERE/"runs").glob("stationary_20261228_*")):
        if not (folder/"session.json").is_file():
            skipped.append(dict(folder=folder.name, reason="no metadata"))
            continue
        meta = json.loads((folder/"session.json").read_text(encoding="utf-8"))
        if meta["result"] != "recorded":
            skipped.append(dict(folder=folder.name, reason=meta["result"]))
            continue
        pairs.append(inspect(folder, meta))
    pairs.sort(key=lambda pair: (pair[0]["averages"], pair[0]["start"]))
    records, traces = zip(*pairs)
    summary = dict(
        scope="Zero-span 2026-12-28 stationary controls only. Samples are chronological, not a spatial raster.",
        checks="Command codes in monitor.csv, Z in current.csv, row order, recorded status, zero logged CRC errors, SHA-256 digests vs local session.json. Not independent proof of provenance.",
        fixed_command_codes=COMMANDS, range_index=3, preamp_MOhm=100,
        methods=dict(time="OLS of host receipt seconds versus cumulative points in batches of 64. Equal spacing within each recording assumed. No per-sample clock or measured displacement.",
                     spectrum="pA, linear detrend, Hann window, coherent-gain normalized one-sided peak amplitude. Search all frequencies >5 Hz and <Nyquist without a target. Zero padding and peak refinement do not improve native resolution fs/N.",
                     strength="Local median amplitude within 3 Hz excluding +/-2 native bins. Variance fraction is OLS improvement of affine trend plus sinusoid over affine trend.",
                     periodicity="Points per cycle = fitted point rate / observed peak frequency. 50 and 150 Hz checks are targeted. Predicted aliases are not identifications.",
                     variation="Population SD after subtracting a straight line includes slow fluctuations and interference. Last minus first one-second means quantify current changes, not mechanical drift.",
                     limits="Separate records have different duration and bandwidth. Frequency agreement neither identifies the source nor rules out aliases. Temporal periodicity alone cannot establish a lattice or material."),
        records=records, skipped=skipped)
    (HERE/"controls.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2,
                                                   allow_nan=False)+"\n", encoding="utf-8")
    plot(records, traces)
    for r in records:
        pk, stats = r["spectrum"]["strongest_above_5Hz"], r["current"]
        print("%2d avg %4d pts: %.5f ms/pt, %.3f Hz, %.2f pts/cycle, %.2f pA peak, %.2f pA SD, %+.2f pA change" %
              (r["averages"],r["num_points"],r["timing"]["estimated_point_ms"],
               pk["freq_hz"],pk["points_per_cycle"],pk["peak_pA"],
               stats["detrended_sd_pA"],stats["last_minus_first_pA"]))


if __name__ == "__main__":
    main()
