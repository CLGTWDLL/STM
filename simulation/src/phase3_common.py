"""Phase 3 machine-readable results and Phase 2 provenance access."""
from functools import lru_cache
import csv
import hashlib
import json

import numpy as np
import pandas as pd

from config import DATA, SOURCE_ROOT

PHASE2 = DATA / "phase2"
PHASE3 = DATA / "phase3"
METHODS = {"real_spice", "behavioral_sim", "analytical"}


@lru_cache
def p2_csv(stem):
    return pd.read_csv(PHASE2 / f"{stem}.csv")


@lru_cache
def p2_json(stem):
    return json.loads((PHASE2 / f"{stem}.json").read_text())


def record_sources(*paths):
    return {p: hashlib.sha256((SOURCE_ROOT / p).read_bytes()).hexdigest() for p in paths}


def write_json(stem, method, value):
    assert method in METHODS
    PHASE3.mkdir(parents=True, exist_ok=True)
    path = PHASE3 / f"{stem}.json"
    path.write_text(json.dumps({"method_type": method, **value}, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


def write_csv(stem, method, cols, rows):
    assert method in METHODS
    PHASE3.mkdir(parents=True, exist_ok=True)
    with (PHASE3 / f"{stem}.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(("method_type", *cols))
        writer.writerows((method, *row) for row in rows)


def write_rows(stem, method, rows):
    columns = tuple(dict.fromkeys(key for row in rows for key in row))
    write_csv(stem, method, columns, ((row.get(key) for key in columns) for row in rows))


def integrate(f, psd, low, high):
    inside = (f > low) & (f < high)
    grid = np.r_[low, f[inside], high]
    return float(np.trapezoid(np.interp(grid, f, psd), grid))


def complex_response(frame, f, real, imag):
    x = frame["Hz"].to_numpy()
    h = frame[real].to_numpy() + 1j*frame[imag].to_numpy()
    z = np.log(np.maximum(f, x[0]))
    result = np.interp(z, np.log(x), h.real) + 1j*np.interp(z, np.log(x), h.imag)
    return np.where(np.asarray(f) == 0, h[0].real + 0j, result)


def tone_metrics(v, fs, hz):
    n = len(v)
    i = int(round(hz*n/fs))
    if not np.isclose(i*fs/n, hz) or not 0<i<n//2:
        raise ValueError("Tone must be coherent")
    coeff = np.fft.rfft(v - np.mean(v))
    power = 2*abs(coeff/n)**2
    if n%2 == 0:
        power[-1] *= .5
    bins = np.array([j*i for j in range(2, 11) if j*i <= n//2], dtype=int)
    harmonics = float(sum(power[bins]))
    spur_pool = np.delete(power, [0, i])
    fundamental = float(power[i])
    if fundamental < 1e-24:
        return {"amplitude_V_peak": 0., "snr_dB": None, "sinad_dB": None, "thd_dBc": None,
                "sfdr_dBc": None}, power
    noise = max(1e-300, float(sum(spur_pool))-harmonics)
    return {
        "amplitude_V_peak": float(np.sqrt(2*fundamental)),
        "snr_dB": float(10*np.log10(fundamental/noise)),
        "sinad_dB": float(10*np.log10(fundamental/(noise+harmonics))),
        "thd_dBc": float(10*np.log10(max(harmonics, 1e-300)/fundamental)),
        "sfdr_dBc": float(10*np.log10(fundamental/max(float(np.max(spur_pool)),1e-300))),
    }, power
