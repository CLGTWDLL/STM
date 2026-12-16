"""Shared ngspice runner, topology access, and quantitative reductions."""
import csv
from functools import lru_cache
import json
import os
import re
import subprocess

import numpy as np

from config import DATA, MODELS, NGSPICE_BIN, PROJECT, VALIDATION

NETLISTS = PROJECT / "netlists"
RESULTS = DATA / "phase2"
LOGS = VALIDATION / "phase2"
K = 1.380649e-23
Q = 1.602176634e-19
TEMPERATURE = 298.15
ERRORS = re.compile(r"(?im)^\s*(?:error\b|fatal\b|doanalyses:|.*simulation\(s\) aborted|.*no such vector)")


@lru_cache
def truth():
    return json.loads((DATA / "circuit_truth.json").read_text())["boards"]


def node(net):
    names = {"GND": "0", "AGND": "0", "+15V": "p15", "-15V": "n15",
             "V++": "vpbat", "V--": "vnbat", "5V": "v5", "3.3V": "v33", "$1N15": "pa_link"}
    return names.get(net, "n_" + re.sub(r"[^a-zA-Z0-9]", "_", net).lower())


def component(board, ref):
    return truth()[board]["components"][ref]


def pin(board, ref, number):
    return node(component(board, ref)["pins"][str(number)])


def value(board, ref):
    raw = component(board, ref)["Value"].replace("Ω", "").removesuffix("F")
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([mkMGTunp]?)", raw)
    number, prefix = match.groups()
    return float(number) * {"": 1, "m": 1e-3, "k": 1e3, "M": 1e6, "G": 1e9,
                            "T": 1e12, "u": 1e-6, "n": 1e-9, "p": 1e-12}[prefix]


def passive(board, ref, replacement=None, mapping=None, name=None):
    a, b = (pin(board, ref, k) for k in (1, 2))
    mapping = mapping or {}
    return f"{name or ref} {mapping.get(a, a)} {mapping.get(b, b)} {value(board, ref) if replacement is None else replacement:.13g}"


def out(filename, vectors):
    return f"wrdata {filename}.dat {' '.join(vectors)}"


def run(section, name, circuit, commands, outputs, *, model=None,
        options=("reltol=1e-5 abstol=1e-16 vntol=1e-9",), timeout=15):
    folder = NETLISTS / section / name
    logdir = LOGS / section / name
    folder.mkdir(parents=True, exist_ok=True)
    logdir.mkdir(parents=True, exist_ok=True)
    (folder / ".spiceinit").write_text("set ngbehavior=ps\n" if model else "unset ngbehavior\n")
    include = f'.include "{os.path.relpath(MODELS / "ngspice" / model, folder)}"\n' if model else ""
    deck = folder / "bench.cir"
    for attempt, settings in enumerate(options):
        for filename in outputs:
            (folder / f"{filename}.dat").unlink(missing_ok=True)
        deck.write_text(
            f"STM Phase 2 {section}/{name}\n{include}.temp 25\n.options {settings}\n"
            + "\n".join(circuit) + "\n.control\nset numdgt=16\nset wr_singlescale\nset wr_vecnames\n"
            + "\n".join(commands) + "\nquit\n.endc\n.end\n"
        )
        log = logdir / "ngspice.log"
        with log.open("w") as stdout:
            try:
                proc = subprocess.run([NGSPICE_BIN, "-b", deck.name], cwd=folder, stdout=stdout,
                                      stderr=subprocess.STDOUT, timeout=timeout, check=False)
                timed_out = False
            except subprocess.TimeoutExpired:
                proc, timed_out = None, True
        logtext = log.read_text(errors="replace")
        if not timed_out and proc.returncode == 0 and not ERRORS.search(logtext):
            try:
                results = {key: np.loadtxt(folder / f"{key}.dat", skiprows=1, ndmin=2)
                           for key in outputs}
                for key, (columns, rows) in outputs.items():
                    actual = results[key]
                    if actual.shape[1] != columns or len(actual) < rows or not np.isfinite(actual).all():
                        raise ValueError(f"Invalid {key}: shape {actual.shape}")
                for key in results:
                    (folder / f"{key}.dat").unlink()
                return results
            except (OSError, ValueError) as failure:
                with log.open("a") as stdout:
                    stdout.write(f"\nOutput validation: {failure}\n")
        for filename in outputs:
            partial = folder / f"{filename}.dat"
            if partial.exists():
                partial.replace(logdir / f"attempt_{attempt + 1}_{filename}.dat")
        if timed_out:
            with log.open("a") as stdout:
                stdout.write(f"\nTimed out at {timeout} seconds.\n")
        if attempt + 1 < len(options):
            log.replace(logdir / f"attempt_{attempt + 1}.log")
            (logdir / f"attempt_{attempt + 1}.cir").write_text(deck.read_text())
    raise RuntimeError(f"Simulation failed: {section}/{name}; see {log}")


def complex_data(raw):
    return raw[:, 0], raw[:, 1::2] + 1j * raw[:, 2::2]


def write_json(name, method, payload):
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{name}.json").write_text(
        json.dumps({"method_type": method, **payload}, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    )


def write_csv(name, method, columns, rows):
    RESULTS.mkdir(parents=True, exist_ok=True)
    with (RESULTS / f"{name}.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(("method_type", *columns))
        writer.writerows((method, *row) for row in rows)


def logat(freq, y, target):
    return np.interp(np.log(target), np.log(freq), y)


def crossings(freq, y, target, *, descending=False):
    residual = y - target
    bounds = np.flatnonzero(
        (residual[:-1] >= 0) & (residual[1:] < 0)
        if descending else (np.signbit(residual[:-1]) != np.signbit(residual[1:]))
    )
    logf = np.log(freq)
    return [float(np.exp(logf[i] - residual[i] * (logf[i+1] - logf[i]) /
                         (residual[i+1] - residual[i]))) for i in bounds]


def gain_metrics(freq, signal):
    db = 20 * np.log10(np.maximum(np.abs(signal), 1e-280))
    bandwidth = crossings(freq, db, db[0] - 10 * np.log10(2), descending=True)
    return {"low_frequency_gain": float(abs(signal[0])), "low_frequency_dB": float(db[0]),
            "bandwidth_Hz": next(iter(bandwidth), None), "peaking_dB": float(max(db) - db[0])}


def margins(freq, loop):
    db = 20 * np.log10(np.maximum(abs(loop), 1e-280))
    phase = np.unwrap(np.angle(loop)) * 180 / np.pi
    unity = crossings(freq, db, 0, descending=True)
    phase_levels = np.arange(-180.0, min(phase) - 1, -360)
    phase_crossings = sorted(f for level in phase_levels for f in crossings(freq, phase, level))
    return {
        "unity_crossings": [{"Hz": f, "PM_deg": float(180 + logat(freq, phase, f))} for f in unity],
        "negative_real_crossings": [{"Hz": f, "GM_dB": float(-logat(freq, db, f))} for f in phase_crossings],
        "fc_Hz": next(iter(unity), None),
        "PM_deg": float(min(180 + logat(freq, phase, f) for f in unity)) if unity else None,
        "GM_dB": float(min(-logat(freq, db, f) for f in phase_crossings)) if phase_crossings else None,
    }


def integrate(freq, density, low, high):
    if low < freq[0] * (1-1e-9) or high > freq[-1] * (1+1e-9):
        raise ValueError(f"RMS integration outside simulated band: {low}, {high}")
    mask = (freq > low) & (freq < high)
    x = np.r_[low, freq[mask], high]
    y = np.r_[logat(freq, density, low), density[mask], logat(freq, density, high)]
    return float(np.sqrt(np.trapezoid(y**2, x)))


def step_metrics(time, signal, edge, start, final, until=None):
    end = time[-1] if until is None else until
    select = (time >= edge) & (time <= end)
    t, y = time[select], (signal[select] - start)/(final - start)
    if len(t) < 2:
        raise ValueError("Step window has insufficient data")

    def threshold(level):
        hits = np.flatnonzero((y[:-1] < level) & (y[1:] >= level))
        return float(np.interp(level, y[hits[0]:hits[0]+2], t[hits[0]:hits[0]+2])) if len(hits) else None

    def settling(tolerance):
        deviation = abs(y - 1)
        bad = np.flatnonzero(deviation > tolerance)
        if not len(bad):
            return 0.0
        i = bad[-1]
        if i + 1 >= len(t):
            return None
        return float(np.interp(tolerance, deviation[i:i+2][::-1], t[i:i+2][::-1]) - edge)

    t10, t90 = threshold(.1), threshold(.9)
    return {"rise_10_90_s": t90-t10 if t10 is not None and t90 is not None else None,
            "settle_1pct_s": settling(.01), "settle_0p1pct_s": settling(.001),
            "overshoot_pct": float(max(0, np.max(y)-1)*100), "final_V": float(final)}


def tian(circuit, section, name, model, a, b):
    """Two loaded AC experiments at a zero-DC series probe and shunt injector."""
    # For the second excitation the probe remains a short. Use exact port KCL
    # (with current injected on side a) to recover the two-port Y combinations.
    analyses = {}
    for suffix, vac, iac in (("v", 1, 0), ("i", 0, 1)):
        lines = circuit + [f"Vloop {a} {b} DC 0 AC {vac}", f"Iloop 0 {a} DC 0 AC {iac}"]
        analyses[suffix] = run(section, f"{name}_{suffix}", lines, [
            "op", out("op", (f"v({a})", f"v({b})")), "ac dec 110 0.1 100meg",
            out("loop", (f"v({a})", f"v({b})", "i(Vloop)"))],
            {"op": (3, 1), "loop": (7, 990)}, model=model)
    fv, av = complex_data(analyses["v"]["loop"])
    fi, ai = complex_data(analyses["i"]["loop"])
    left, right, iv = av.T
    common, other, ii = ai.T
    if not (np.allclose(fv, fi) and np.allclose(left-right, 1, rtol=1e-5)
            and np.allclose(common, other, rtol=1e-5)):
        raise ValueError(f"Invalid Tian injection samples: {name}")
    # Y12+Y21 and Y11+Y22 after cancelling the numerically large i_v terms.
    cross_times_v = (1-ii)*left - ii*right + 2*iv*common
    diagonal_times_v = (left-right) - cross_times_v
    loop = cross_times_v / diagonal_times_v
    vc = analyses["v"]["op"][0, 1:]
    ic = analyses["i"]["op"][0, 1:]
    if max(np.ptp(vc), np.ptp(ic), abs(vc[0]-ic[0])) > 1e-7:
        raise ValueError(f"Tian injection changed DC bias: {name}")
    return fv, loop, float(vc[0])
