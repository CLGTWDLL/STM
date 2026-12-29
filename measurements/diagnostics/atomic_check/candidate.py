"""Offline screening for a triangular reciprocal lattice in one current matrix.

Input axes are [row, column] with *square pixel spacing*. Output vectors are
[fx, fy] in cycles per image along columns and rows. Sign is arbitrary up to
Friedel pairing. A candidate is neither material identification nor proof of
atomic resolution. Check actual DAC positions, calibrated distances, timing,
reversals and repeat scans separately. No hardware or file access.
"""

from itertools import combinations

import numpy as np
from scipy.ndimage import maximum_filter


# Conservative engineering screening criteria, not calibrated p-values.
LIMITS = dict(min_side=64, min_cycles_short_side=8, max_cycles_pixel=0.32,
              min_peak_background=24., min_peak_band_power=.006,
              max_angular_error_deg=9., max_length_ratio=1.18,
              max_closure_bins=1.5, min_relative_power=.08,
              max_axial_share=.65, axial_half_width_deg=8.,
              max_harmonic=9, alias_tolerance_bins=1.,
              min_quadrants=3, min_local_power=.012,
              min_local_amplitude_ratio=.35, min_phase_lock=.75)


def _center(a):
    """Remove one affine plane, not individual line means or FFT directions."""
    h, w = a.shape
    x = np.arange(w) - (w - 1) / 2
    y = np.arange(h) - (h - 1) / 2
    return (a - a.mean() - x * ((a.mean(0) @ x) / (x @ x))
            - y[:, None] * ((a.mean(1) @ y) / (y @ y)))


def _window(shape):
    return np.outer(*[np.hanning(n) for n in shape])


def _offset(left, middle, right):
    """Sub-bin refinement at a sampled maximum of the log-power spectrum."""
    denom = left - 2 * middle + right
    return float(.5 * (left - right) / denom) if denom < 0 else 0.


def _peaks(power, fx, fy, radius, band):
    h, w = power.shape
    mask = band & (power == maximum_filter(power, 5, mode='wrap'))
    # Count each conjugate pair exactly once.
    mask &= (fy > 0) | ((fy == 0) & (fx > 0))
    loc = np.argwhere(mask)
    logp = np.log(np.maximum(power, 1e-200))
    in_band = np.where(band, power, 0.)
    total = float(in_band.sum())
    peaks = []
    if not total:
        return peaks
    for y, x in sorted(loc, key=lambda ij: power[tuple(ij)], reverse=True)[:32]:
        share = float(2 * in_band[y-1:y+2, x-1:x+2].sum() / total)
        if share < LIMITS['min_peak_band_power']:
            continue
        ring = abs(radius - radius[y, x]) <= 2.5/min(h, w)
        bg = max(float(np.median(power[ring])), total * 1e-16)
        contrast = float(power[y, x] / bg)
        if contrast < LIMITS['min_peak_background']:
            continue
        dx = _offset(*logp[y, x-1:x+2])
        dy = _offset(*logp[y-1:y+2, x])
        k = np.array([x - w//2 + dx, y - h//2 + dy], dtype=float)
        if abs(k[1]) < 1e-10:
            k[1] = 0.
        if k[1] < 0 or (k[1] == 0 and k[0] < 0):
            k = -k
        peaks.append((k, share, contrast))
    return sorted(peaks, key=lambda p: -p[1])[:18]


def _harmonic_pair(k, dims):
    """Reject low-order common-generator relations after sampling folds.

    If u and v are two harmonics of one grating, n*u +/- m*v may be
    indistinguishable from zero modulo the two sampling frequencies.
    This conservative veto can also reject commensurate real lattices.
    """
    idx = np.arange(1, LIMITS['max_harmonic'] + 1)
    n, m = np.meshgrid(idx, idx)
    n, m = n[n != m][:, None], m[n != m][:, None]
    for u, v in combinations(k, 2):
        for sign in (-1, 1):
            d = n*u + sign*m*v
            d -= np.rint(d/dims)*dims
            if np.min(np.linalg.norm(d, axis=1)) < LIMITS['alias_tolerance_bins']:
                return True
    return False


def _patches(a, q):
    """Test three *fixed* directions in four disjoint fields without refitting."""
    h, w = a.shape
    y, x = np.indices(a.shape)
    carrier = np.exp(-2j*np.pi*(q[:, 0, None, None]*x + q[:, 1, None, None]*y))
    wt = _window(a.shape)
    reference = abs((carrier * (wt*a)).sum(axis=(1, 2)) / wt.sum())
    locks = []
    fractions = []
    for r in (slice(0, h//2), slice(h//2, h)):
        for c in (slice(0, w//2), slice(w//2, w)):
            patch = _center(a[r, c])
            win = _window(patch.shape)
            win /= win.sum()
            coeff = (carrier[:, r, c] * (win*patch)).sum(axis=(1, 2))
            frac = 2 * abs(coeff)**2 / max(float(np.sum(win*patch**2)), 1e-100)
            fractions.append(frac.tolist())
            threshold = max(LIMITS['min_local_power'], 8 * np.sum(win**2))
            if (np.all(frac >= threshold) and
                    np.all(abs(coeff) >= reference * LIMITS['min_local_amplitude_ratio'])):
                # Translation cancels in this phase combination for k1-k2+k3=0.
                locks.append(np.angle(coeff) @ [1, -1, 1])
    lock = float(abs(np.mean(np.exp(1j*np.asarray(locks))))) if locks else 0.
    return dict(quadrants=len(locks), phase_lock=lock, local_power=fractions)


def analyze(current: np.ndarray) -> dict:
    """Return JSON-safe diagnostics. Never interpret candidate as confirmation."""
    out = dict(candidate=False, reason='invalid_matrix', vectors=[],
               thresholds=LIMITS.copy(), scope='single_frame_spectrum_only')
    try:
        if np.iscomplexobj(current):
            return out
        a = np.asarray(current, dtype=float)
    except (TypeError, ValueError, OverflowError):
        return out
    if a.ndim != 2 or min(a.shape) < LIMITS['min_side'] or not np.isfinite(a).all():
        return out
    h, w = a.shape
    dims = np.array([w, h])
    out['shape'] = [h, w]
    # The OpenSTM exporter substitutes zeros on interrupted frames. Without
    # metadata we cannot distinguish a trailing blank row from a missing row.
    if not a[-1].any() and a[:-1].any():
        return {**out, 'reason': 'possible_zero_padding'}
    scale = float(abs(a).max())
    a = _center(a/scale if scale else a)
    if a.std() < 1e-12:
        return {**out, 'reason': 'no_resolved_variation'}
    a /= a.std()
    power = abs(np.fft.fftshift(np.fft.fft2(a*_window(a.shape))))**2
    fy, fx = np.meshgrid(np.fft.fftshift(np.fft.fftfreq(h)),
                         np.fft.fftshift(np.fft.fftfreq(w)), indexing='ij')
    radius = np.hypot(fx, fy)
    band = ((radius >= LIMITS['min_cycles_short_side']/min(h, w)) &
            (radius <= LIMITS['max_cycles_pixel']))
    peaks = _peaks(power, fx, fy, radius, band)
    out['peaks'] = [dict(vector=k.tolist(), band_power=share, contrast=c)
                    for k, share, c in peaks]
    if not peaks:
        return {**out, 'reason': 'no_prominent_pairs'}
    # Power on the strongest grating axis, including its collinear harmonics.
    v = peaks[0][0]/dims
    dev = abs(fx*v[1] - fy*v[0])
    tol = np.sin(np.deg2rad(LIMITS['axial_half_width_deg']))*np.linalg.norm(v)*radius
    out['axial_share'] = float(power[band & (dev <= tol)].sum()/power[band].sum())
    if out['axial_share'] > LIMITS['max_axial_share']:
        return {**out, 'reason': 'single_axis_dominates'}
    strong = [p for p in peaks if p[1] >= peaks[0][1]*LIMITS['min_relative_power']]
    if len(strong) < 3:
        return {**out, 'reason': 'fewer_than_three_independent_pairs'}
    out['reason'] = 'no_closed_triangular_triplet'
    for triple in combinations(strong, 3):
        k = np.array([p[0] for p in triple])
        q = k/dims
        length = np.linalg.norm(q, axis=1)
        ratio = float(length.max()/length.min())
        if ratio > LIMITS['max_length_ratio']:
            continue
        angles = np.degrees(np.arctan2(q[:, 1], q[:, 0])) % 180
        order = np.argsort(angles)
        angles = angles[order]
        gaps = np.diff(np.r_[angles, angles[0]+180])
        if max(abs(gaps-60)) > LIMITS['max_angular_error_deg']:
            continue
        k = k[order]
        closure = float(np.linalg.norm(k[0] - k[1] + k[2]))
        if closure > LIMITS['max_closure_bins']:
            continue
        if _harmonic_pair(k, dims):
            if 'quadrants' not in out:
                out['reason'] = 'harmonic_alias_possible'
            continue
        checks = _patches(a, k/dims)
        out.update(checks, angle_gaps_deg=gaps.tolist(), length_ratio=ratio,
                   closure_bins=closure)
        if (checks['quadrants'] < LIMITS['min_quadrants'] or
                checks['phase_lock'] < LIMITS['min_phase_lock']):
            out['reason'] = 'inconsistent_quadrants'
            continue
        out.update(candidate=True, reason='spectral_candidate_only',
                   vectors=k.tolist())
        break
    return out
