"""Offline replay of 2026-12-28 H2 controls. No serial, Qt, or capture imports.

Run python -B replay.py. Only replay.json is written. Require a complete
normal transaction; report partial, aborted or unknown runs as failures.
"""
import binascii
from collections import Counter
import csv
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import struct
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
APP = HERE.parents[1] / "OpenSTM-H7"
sys.path.insert(0, str(APP))
from core.protocol import Cmd, Evt, PongInfo, TelemetrySample, build_frame
from core.converter import HardwareConverter

DAC = (30768, 30773, 40000, 32440)
STEPPER = 24817
PROFILES = dict(short=(8, 128, 4), normal=(24, 128, 4), fast=(48, 128, 1),
                double=(32, 128, 2), long=(8, 64, 20), mid=(12, 128, 8), slow=(8, 64, 21))
IV = dict(pilot=[(32440, 32600), (32600, 32440)],
          response=[(32440, 32768), (32768, 32440)] * 4)
CV = HardwareConverter(100.0, True, 0.0)
HEADERS = {
    "fixed": "host_s ms x y z bias stepper range state raw mean_code raw_nA filtered_nA flags valid",
    "stationary": "host_s ms x y z bias stepper state raw raw_nA mean_nA flags",
    "bias": "host_s ms x y z bias stepper state flags raw raw_nA mean_nA",
    "scan": "chunk_end_s row col Z_command ADC current_nA",
    "iv": "sweep index bias_code sample_mV adc nA chunk_end_s",
}


def decode(data, report):
    """Strict framing, no resync or dropping residual bytes."""
    offset = 0
    while offset < len(data):
        if data[offset:offset+2] != b"\xaa\x55" or offset+7 > len(data):
            raise ValueError(f"bad header or truncated frame at byte {offset}")
        n = data[offset+2]
        end = offset+n+5
        if not 2 <= n <= 240 or end > len(data):
            raise ValueError(f"bad length or incomplete frame at byte {offset}")
        crc = binascii.crc_hqx(data[offset+2:end-2], 0xffff)
        if crc != int.from_bytes(data[end-2:end], "little"):
            report["crc_errors"] += 1
            raise ValueError(f"CRC mismatch at byte {offset}, replay stopped")
        report["rx_frames"] += 1
        yield Evt(data[offset+3]), data[offset+4], data[offset+5:end-2]
        offset = end


def plan(kind, m):
    """Reconstruct exact allowed byte strings without running acquisition code."""
    rate = m["rate"] if kind == "fixed" else 97
    if rate not in (79, 87, 93, 97):
        raise ValueError("unsupported stream rate")
    ping, on, off = {"fixed": (71, 72, 73), "stationary": (71, 72, 75),
                     "bias": (10, 11, 13)}[kind]
    tx = [(Cmd.PING, ping, b""), (Cmd.SET_STREAM, on, struct.pack("<BH", 2, rate))]
    if kind == "stationary":
        nx, ny, groups = PROFILES[m["profile"]]
        tx.append((Cmd.SCAN_START, 73, struct.pack("<7H", DAC[0], DAC[0], nx,
                                                   DAC[1], DAC[1], ny, groups)))
    if kind == "bias":
        for idx, (a, b) in enumerate(IV[m["profile"]]):
            tx.append((Cmd.IV_START, 21+idx, struct.pack("<4H", a, b, 8, 20)))
    tx.append((Cmd.SET_STREAM, off, struct.pack("<BH", 0, 50)))
    return tx


def replay(folder):
    kind = folder.name.split("_")[0]
    errors = []
    out = dict(run=folder.name, kind=kind, errors=errors, rx_frames=0, crc_errors=0,
               sequence_gaps=0, adc_anomalies=0, at_or_above_2nA=0, csv={}, hashes={})

    def check(ok, issue):
        if not ok and issue not in errors:
            errors.append(issue)

    def rows(name, layout, expected, extra=0):
        items = csv.reader(io.StringIO(files[name].decode("utf-8")))
        header = next(items)
        check(header == HEADERS[layout].split(), f"{name} header")
        host_idx = -1 if layout == "iv" else 0
        host = -1
        bad = []
        count = 0
        for i, row in enumerate(items):
            count += 1
            timestamp = float(row.pop(host_idx))
            check(math.isfinite(timestamp) and timestamp >= max(0, host), f"{name} host times")
            host = timestamp
            if i >= len(expected) or row != [str(x) if x is not None else "" for x in expected[i]]:
                bad.append(i+2)
        gap = len(expected)-count
        out["csv"][name] = dict(rows=count, rx_rows=len(expected), mismatch_rows=len(bad),
                                first_mismatches=bad[:4], rx_minus_csv=gap)
        check(0 <= gap <= extra, f"{name} row count")
        check(not bad, f"{name} values or order")
        return count

    try:
        manifest = (folder/"session.json").read_bytes()
        m = json.loads(manifest)
        out.update(session_sha256=sha256(manifest).hexdigest(), capture_result=m.get("result"),
                   capture_error=m.get("error"), start=m.get("start"), end=m.get("end"),
                   profile=m.get("profile"), rate_hz=m.get("rate", 97))
        check(m.get("result") == "recorded" and not m.get("error") and m.get("end"),
              "capture incomplete, aborted or failed")
        names = {"fixed": ["rx.bin", "current.csv"], "stationary": ["rx.bin", "monitor.csv", "current.csv"],
                 "bias": ["rx.bin", "monitor.csv", "iv.csv"]}[kind]
        check(set(m.get("hashes", {})) == set(names), "missing or unexpected manifest hash entries")
        files = {name: (folder/name).read_bytes() for name in names}
        for name, blob in files.items():
            digest = sha256(blob).hexdigest()
            same = digest == m.get("hashes", {}).get(name)
            out["hashes"][name] = dict(sha256=digest, match=same)
            check(same, f"{name} SHA-256")
        check(m["serial"] == "334634513333", "serial in session")
        if kind == "fixed":
            check(m["settings"] == dict(preamp_mohm=100, use_h2_cal=True, current_offset_na=0),
                  "conversion settings")
            check(1 <= m["duration_request"] <= 60, "duration")
        else:
            check((m["preamp_MOhm"], m["h2_cal"], m["offset_nA"], m["range_index"],
                   m["stepper"]) == (100, True, 0, 3, STEPPER), "settings or stepper")
        sweeps = []
        if kind == "stationary":
            nx, ny, samples = PROFILES[m["profile"]]
            check(m["shape"] == [nx, ny] and m["samples"] == samples and
                  tuple(m["fixed_codes"]) == DAC, "stationary metadata")
        elif kind == "bias":
            sweeps = IV[m["profile"]]
            check(m["sweeps"] == [list(s) for s in sweeps] and m["groups"] == 20 and
                  m["step_codes"] == 8 and tuple(m["fixed_xyz"]) == DAC[:3] and
                  m["original_bias"] == DAC[3], "IV metadata")
        tx = plan(kind, m)
        actual = m["commands"] if kind == "fixed" else [row[2] for row in m["tx"]]
        out["tx_count"] = len(actual)
        out["tx_matches_complete_allowlist"] = actual == [build_frame(*x).hex() for x in tx]
        check(out["tx_matches_complete_allowlist"], "TX mismatch, missing command or abort")
        if kind != "fixed":
            check([row[1] for row in m["tx"]] == [op.name for op, _, _ in tx], "TX names")
        out["stop_logged"] = any(bytes.fromhex(x)[3:4] == bytes([Cmd.STOP]) for x in actual)
        checks = [(seq, bytes([op, 0])) for op, seq, _ in tx[1:]]
        packets = list(decode(files["rx.bin"], out))
        out["rx_bytes"] = len(files["rx.bin"])
        out["events"] = Counter(e.name for e, _, _ in packets)
        check(m.get("crc") == out["crc_errors"], "manifest CRC count")
        check(packets[0][:2] == (Evt.PONG, tx[0][1]) and out["events"]["PONG"] == 1, "PONG")
        pong = PongInfo.parse(packets[0][2])
        out.update(firmware=pong.version_text, uptime_ms=pong.uptime_ms)
        check((pong.major, pong.minor, pong.pinout) == (1, 9, 2) and
              (m.get("fw"), m.get("uptime_ms")) == (pong.version_text, pong.uptime_ms), "firmware/uptime")
        acks = [(s, p) for e, s, p in packets if e == Evt.ACK]
        out["acks"] = [s for s, _ in acks]
        out["off_ack"] = packets[-1] == (Evt.ACK, *checks[-1])
        check(acks == checks and out["off_ack"] and packets[1] == (Evt.ACK, *checks[0]),
              "unexpected ACK, missing ACK or bad status")
        if kind == "fixed":
            check(m.get("stream_ack") and m.get("off_ack"), "manifest ACKs")
        else:
            check(m.get("acks") == sorted(out["acks"]), "manifest ACKs")

        def current(code, idx=3):
            val = CV.adc_code_to_current_na(code, idx)
            if not 0 < code < 65535:
                out["adc_anomalies"] += 1
            out["at_or_above_2nA"] += int(abs(val) >= 2)
            return val

        telemetry, monitor, points = [], [], []
        z_codes = set()
        done = idle = index = 0
        active = False
        zblock = None
        ev_seq = 0
        idle_counts = []
        for event, seq, payload in packets[1:]:
            if event == Evt.ACK:
                if payload[0] in (Cmd.SCAN_START, Cmd.IV_START):
                    check(not active and idle >= (97 if done == 0 else 32), "preflight or active state")
                    idle_counts.append(idle)
                    active, idle = True, 0
                    if kind == "bias":
                        a, b = sweeps[done]
                        codes = list(range(a, b, 8 if b > a else -8)) + [b]
                continue
            if seq != ev_seq:
                out["sequence_gaps"] += 1
            ev_seq = (seq+1) % 256
            if event == Evt.TELEMETRY:
                t = TelemetrySample.parse(payload)
                telemetry.append(t)
                z_codes.add(t.dac[2])
                ok = t.valid and t.q16 is not None
                if not ok:
                    out["adc_anomalies"] += 1
                    check(False, f"bad telemetry at {t.ms} ms {t.fault_summary}")
                check(t.wave_mode == 0 and t.range_idx == 3 and t.stepper_pos == STEPPER and
                      t.dac[:3] == DAC[:3], "wave, range, motor or XYZ mismatch")
                if not active:
                    check(t.state == 0 and t.dac == DAC, "nonidle or bias not restored")
                    idle += 1
                elif kind == "stationary":
                    check(t.state in (0, 5) and t.dac == DAC, "stationary state or DAC")
                elif kind == "bias":
                    check(t.state in (0, 6) and t.dac[3] in codes, "IV state or bias")
                raw, mean = (current(t.raw, t.range_idx), current(t.measured_code, t.range_idx)) if ok else (None, None)
                base = [t.ms, *t.dac, t.stepper_pos]
                if kind == "fixed":
                    base += [t.range_idx, t.state, t.raw, t.measured_code, raw, mean, t.flags, int(ok)]
                elif kind == "stationary":
                    base += [t.state, t.raw, raw, mean, t.flags]
                else:
                    base += [t.state, t.flags, t.raw, raw, mean]
                monitor.append(base)
            elif event == Evt.SCAN_LINE and kind == "stationary" and active:
                r, c, n, ch = struct.unpack_from("<HHBB", payload)
                vals = struct.unpack(f"<{n}H", payload[6:])
                if r == 65535:
                    check((c, n, ch) == (0, 0, 0) and len(points) == nx*ny and zblock is None,
                          "incomplete raster or invalid end")
                    active, done = False, done+1
                    continue
                rr, cc = divmod(len(points), ny)
                check((r, c, n, ch) == (rr, cc, min(64, ny-cc), int(zblock is not None)),
                      "raster chunk order, size or channel")
                if ch == 0:
                    z_codes.update(vals)
                    zblock = vals
                else:
                    for j, code in enumerate(vals):
                        points.append([r, c+j, zblock[j], code, current(code)])
                    zblock = None
            elif event == Evt.IV_CHUNK and kind == "bias" and active:
                offset, count = struct.unpack_from("<HB", payload)
                check(offset == index and len(payload) == 3+4*count and
                      count == min(32, len(codes)-index), "IV chunk offset, count or size")
                for bias, code in struct.iter_unpack("<HH", payload[3:]):
                    check(bias == codes[index], "IV bias order")
                    points.append([done, index, bias, CV.dac_code_to_sample_bias_mv(bias), code, current(code)])
                    index += 1
                if count == 0:
                    active, done, index = False, done+1, 0
            else:
                check(False, f"unexpected event {event.name}")
        check(not out["sequence_gaps"], "asynchronous sequence discontinuity")
        check(not out["adc_anomalies"] and not out["at_or_above_2nA"], "ADC or current anomaly")
        check(not active and done == (1 if kind == "stationary" else len(sweeps)), "end markers")
        t = telemetry[-1]
        gaps = [b.ms-a.ms for a, b in zip(telemetry, telemetry[1:])]
        check(bool(gaps) and min(gaps) > 0 and max(gaps) <= 2*1000/out["rate_hz"], "telemetry timing")
        out.update(telemetry=len(telemetry), gap_ms=[min(gaps), max(gaps)],
                   observed_z_codes=sorted(z_codes), observed_motor=sorted({s.stepper_pos for s in telemetry}),
                   observed_bias_minmax=[min(s.dac[3] for s in telemetry), max(s.dac[3] for s in telemetry)],
                   flags=Counter(s.flags for s in telemetry), states=Counter(s.state for s in telemetry),
                   final=dict(ms=t.ms, state=t.state, dac=t.dac, motor=t.stepper_pos, flags=t.flags,
                              raw=t.raw, mean_code=t.measured_code, valid=t.valid))
        check(z_codes == {DAC[2]}, "Z changed")
        check(t.valid and t.dac == DAC and t.state == 0 and t.stepper_pos == STEPPER, "final state")
        if kind == "fixed":
            count = rows("current.csv", kind, monitor, extra=1)
            check(m["frames"] == count and m["first"][1:] == monitor[0] and
                  m["last"][1:] == monitor[count-1], "fixed metadata")
            target = m["duration_request"] * out["rate_hz"]
            check(abs(count-target) <= 1, "unexpected telemetry count")
            if len(monitor) > count:
                out["rx_only_tail_ms"] = [r[0] for r in monitor[count:]]
                check(len(monitor) == target+1 and packets[-2][0] == Evt.TELEMETRY, "unexpected extra RX")
        else:
            rows("monitor.csv", kind, monitor)
            out.update(points=len(points), end_markers=done, idle_pre=idle_counts, idle_post=idle)
            check(len(points) == m.get("points") and idle == m.get("postflight") and
                  idle >= (40 if kind == "stationary" else 48), "points or postflight")
            if kind == "stationary":
                rows("current.csv", "scan", points)
                check(idle_counts == [m["preflight"]], "stationary preflight")
            else:
                rows("iv.csv", "iv", points)
            key = "extrema_nA" if kind == "stationary" else "range_nA"
            check(m[key] == [min(p[-1] for p in points), max(p[-1] for p in points)], "current extrema")
    except Exception as ex:
        errors.append(f"{type(ex).__name__}: {ex}")
    out["ok"] = not errors
    return out


def main():
    runs = [replay(p) for p in (HERE/"runs").iterdir() if p.is_dir()]
    runs.sort(key=lambda r: r.get("start") or "")
    totals = dict(sessions=len(runs), passed=sum(r["ok"] for r in runs),
                  checked_files=sum(len(r["hashes"]) for r in runs),
                  csv_rows=sum(c["rows"] for r in runs for c in r["csv"].values()),
                  tail_frames=sum(len(r.get("rx_only_tail_ms", [])) for r in runs),
                  stationary_points=sum(r.get("points", 0) for r in runs if r["kind"] == "stationary"),
                  iv_points=sum(r.get("points", 0) for r in runs if r["kind"] == "bias"))
    for key in ("rx_frames", "crc_errors", "sequence_gaps", "telemetry", "adc_anomalies", "at_or_above_2nA"):
        totals[key] = sum(r.get(key, 0) for r in runs)
    report = dict(totals=totals, limits=[
        "Local consistency only. The unsigned manifest, payloads, CSVs and TX logs can be replaced together.",
        "Manifest SHA-256 is a new fingerprint. Only the listed payload hashes have a saved comparison value.",
        "TX bytes come from the host log. PONG and ACKs are checked, not an independent recording of host writes.",
        "Host timestamps have only monotonicity checks. The receiver may retain a final sample while waiting for stream-off ACK.",
        "Telemetry is sampled. DAC and motor codes do not measure displacement. These runs have no spatial extent.",
        "An error can stop replay of that run early; totals for failed runs are incomplete."
    ], runs=runs)
    (HERE/"replay.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(totals))
    for r in runs:
        print(r["run"], r["errors"] or "OK", r.get("rx_only_tail_ms", ""))
    return int(not runs or totals["passed"] != len(runs))


if __name__ == "__main__":
    sys.exit(main())
