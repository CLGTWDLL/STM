"""Offline review of auto_image runs. Does not import any instrument controller.

Usage: python -B review.py   (reports are stored beside this file)
The script never opens a device or writes in the acquisition directory.
"""
import hashlib
import json
from pathlib import Path
import re
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
DIAG = HERE.parent
sys.path[:0] = [str(DIAG / 'atomic_check'), str(DIAG.parent / 'OpenSTM-H7')]
from candidate import analyze
from core.converter import HardwareConverter

REQUESTED_PA = 2000


def review_motion(args, stages):
    start = stages.get('preflight', {}).get('stepper_pos')
    prev = start
    details = []
    count = 0
    for step in stages.get('approach', {}).get('rounds', []):
        end = step.get('stepper_pos')
        delta = end - prev if None not in (end, prev) else None
        prog = step.get('prog') or {}
        expected = min(args['round_steps'], args['max_steps'] - count)
        verified = (step['status'] == 'idle' and prog.get('stage') == 9
                    and prog.get('reason') == 2 and expected > 0
                    and prog.get('done_steps') == prog.get('total_steps') == expected
                    and delta == args['direction'] * expected)
        details.append(dict(status=step['status'], counter=end, delta=delta,
                            budget_confirmed=verified, reason=prog.get('reason'),
                            reported_steps=prog.get('done_steps'), z=step.get('z')))
        prev = end
        if verified:
            count += expected
    return dict(start=start, last_round_counter=prev if details else None,
                steps_from_counter=None if start is None or prev is None or not details else prev - start,
                budget_steps_confirmed=count, rounds=details)


def review_frame(path, args, idx):
    wide = 'zoom' in path.name or 'wide' in path.name
    planned = (args['zoom_n'],) * 2 if wide else (args['nx'], args['ny'])
    partial = '_partial_' in path.name
    meta = json.loads((path / 'meta.json').read_text(encoding='utf-8'))
    shape = (meta['nx'], meta['ny'])
    if not (0 < shape[0] <= planned[0] and shape[1] == planned[1]) or (not partial and shape != planned):
        raise ValueError('inconsistent planned and saved frame sizes')
    span = abs(meta['x1'] - meta['x0'])
    data = [np.loadtxt(path / name, delimiter=',', ndmin=2)
            for name in ('ADC.csv', 'Current_nA.csv', 'Z.csv')]
    if not all(m.shape == shape and np.isfinite(m).all() for m in data):
        raise ValueError('nonfinite or missing pixels')
    adc, current, z = data
    if any((m.min() < 0 or m.max() > 65535 or np.any(m != np.rint(m))) for m in (adc, z)):
        raise ValueError('ADC or Z outside unsigned 16-bit format')
    cv = HardwareConverter()
    expected = cv.adc_code_to_current_na(adc, idx)
    error = float(np.max(abs(expected - current)))
    stats = dict(shape=shape, planned=planned, partial=partial,
                 bounds=[meta[k] for k in ('x0','x1','y0','y1')], max_adc_conversion_error_na=error,
                 conversion_matches_h2_100Mohm=error <= 5.01e-7,
                 median_na=float(np.median(current)), std_na=float(current.std()),
                 abs_peak_pixel_na=float(abs(current).max()),
                 pixels_at_or_above_requested_limit=int((abs(current) >= REQUESTED_PA / 1000).sum()),
                 z_at_or_outside_bounds=int(((z <= args['z_min']) | (z >= args['z_max'])).sum()))
    for channel, matrix in [('z', z), ('current', current)]:
        # Only apply the square-grid screening model when it is plausible in command space.
        if partial:
            stats[channel] = dict(candidate=False, reason='incomplete_frame_not_screened')
        elif shape[0] == shape[1] and span == abs(meta['y1'] - meta['y0']) and span >= max(shape) - 1:
            stats[channel] = analyze(matrix)
        else:
            stats[channel] = dict(candidate=False, reason='grid_mismatch_or_repeated_coordinates')
    return stats, (z, current)


def line_level(m):
    u = np.arange(m.shape[1], dtype=float)
    u -= u.mean()
    return m - m.mean(axis=1, keepdims=True) - np.outer(m @ u / (u @ u), u)


def pair_comparison(a, b, axis):
    # No shifts fitted to the data. Firmware uses integer division, so reversed
    # coordinates may differ by one DAC code from the corresponding forward ones.
    def level(m):
        y, x = np.indices(m.shape)
        design = np.column_stack([x.ravel(), y.ravel(), np.ones(m.size)])
        v = m.ravel()
        return v - design @ np.linalg.lstsq(design, v, rcond=None)[0]

    def corr(u, v):
        if np.std(u) < 1e-9 or np.std(v) < 1e-9:
            return None
        return float(np.corrcoef(u, v)[0, 1])

    rows = len(b[0])
    ret = dict(reversed_axis='XY'[axis], rows=rows)
    for name, f, r in zip(('z', 'current'), a, b):
        overlap = f[-rows:] if axis == 0 else f[:rows]
        aligned = np.flip(r, axis)
        ret[name] = dict(raw_r=corr(overlap.ravel(), aligned.ravel()),
                         plane_r=corr(level(overlap), level(aligned)),
                         line_r=corr(line_level(overlap).ravel(), line_level(aligned).ravel()))
    return ret


def review(folder):
    summary = folder / 'summary.json'
    if not summary.exists():
        return dict(run=folder.name, status='no_final_summary')
    data = json.loads(summary.read_text(encoding='utf-8'))
    args, stages = data['args'], data['stages']
    log = (folder / 'log.txt').read_text(encoding='utf-8')
    cmds = re.findall(r'(?:APPROACH_START|PID enabled): .*?limit=(\d+) pA', log)
    limits = [int(x) for x in cmds]
    files = [summary, folder / 'log.txt', *sorted(folder.rglob('*.csv')), *sorted(folder.rglob('meta.json'))]
    result = dict(run=folder.name, status='summary_saved', error=data.get('error'),
                  config_limit_pa=args['limit_pa'], logged_limits_pa=limits,
                  limit_matches_request=bool(limits) and set(limits + [args['limit_pa']]) == {REQUESTED_PA},
                  z_bounds=[args['z_min'], args['z_max']], setpoint_na=args['setpoint_na'],
                  motion=review_motion(args, stages),
                  pid_entry_reported=bool(stages.get('approach', {}).get('locked') or
                                          'TUNNELING LOCKED!' in log or 'PID LOCKED!' in log),
                  scan_interruptions={k:v for k,v in stages.items() if k.startswith('scan') and '_err_' in k},
                  baseline_na=stages.get('retracted_baseline', {}).get('i_flt_med_na'),
                  close_z_log=re.findall(r'Safe retract on close: Z -> (\d+)', log),
                  hashes={str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
                  frames={})
    arrays = {}
    for p in sorted(folder.glob('scan*')):
        if p.is_dir():
            try:
                stats, matrices = review_frame(p, args, stages['preflight']['range_idx'])
                result['frames'][p.name] = stats
                arrays[p.name] = matrices
            except (OSError, ValueError, KeyError) as err:
                result['frames'][p.name] = dict(error=str(err))
    result['comparisons'] = {}
    if 'scan1_fwd' in arrays:
        x0, x1, y0, y1 = result['frames']['scan1_fwd']['bounds']
        for key, mat in arrays.items():
            if not key.startswith('scan2_'):
                continue
            bounds = result['frames'][key]['bounds']
            if bounds == [x1,x0,y0,y1]:
                axis = 0
            elif bounds == [x0,x1,y1,y0]:
                axis = 1
            else:
                continue
            result['comparisons'][key] = pair_comparison(arrays['scan1_fwd'], mat, axis)
    return result


if __name__ == '__main__':
    records = []
    for folder in sorted((DIAG / 'auto_image' / 'runs').glob('run_*')):
        try:
            out = review(folder)
        except (ValueError, KeyError, OSError, TypeError) as exc:
            out = dict(run=folder.name, status='unverifiable', error=str(exc))
        records.append(out)
        m = out.get('motion', {})
        print(folder.name, out['status'], 'steps', m.get('start'), '->', m.get('last_round_counter'),
              'confirmed budget', m.get('budget_steps_confirmed'), 'pA', out.get('config_limit_pa'),
              'PID entry', out.get('pid_entry_reported'), 'frames', list(out.get('frames', {})),
              out.get('error') or '')
    report = dict(requested_pa=REQUESTED_PA, runs=records,
                  limitations=['Logged counters do not measure displacement.',
                               'Log entries are not independent verification of the trip circuit or Z travel.',
                               'Pixel averages may miss short spikes. No independent XY calibration.',
                               'A spectral candidate or PID entry cannot establish HOPG resolution.',
                               'Local hashes detect subsequent changes only.'])
    (HERE / 'review.json').write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False),
                                     encoding='utf-8')
