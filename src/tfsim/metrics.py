"""Comparison metrics for two sets of terminal signals on a common time axis.

Primary metric (as specified for the study): the maximum absolute difference over the evaluation window,
normalised by the maximum absolute value of the PDE reference in the same window and signal group. Raw and
zero phase band limited (3.5 kHz) results are reported separately. Near zero normalisation of individual
samples is avoided on purpose.
Signal layout: rows VLa VLb VLc ILa ILb ILc VRa VRb VRc IRa IRb IRc, currents into the line.
"""
import numpy as np
from scipy.signal import butter, sosfiltfilt

V_ROWS, I_ROWS = [0, 1, 2, 6, 7, 8], [3, 4, 5, 9, 10, 11]
NAMES = ["VLa", "VLb", "VLc", "ILa", "ILb", "ILc", "VRa", "VRb", "VRc", "IRa", "IRb", "IRc"]


def zero_phase_filter(x, dt, fc=3500.0):
    return sosfiltfilt(butter(4, fc / (0.5 / dt), output="sos"), x, axis=1)


def window(n, dt, start=0.5e-3, trim=0.5e-3):
    return int(round(start / dt)), n - int(round(trim / dt))


def compare(test, ref, dt, fc=None, start=0.5e-3, trim=0.5e-3):
    """test and ref have shape (12, n), same dt. Returns a dict of metrics (dimensionless, relative to the
    PDE reference peak) plus the absolute values."""
    n = min(test.shape[1], ref.shape[1])
    a, b = test[:, :n], ref[:, :n]
    if fc:
        a, b = zero_phase_filter(a, dt, fc), zero_phase_filter(b, dt, fc)
    i0, i1 = window(n, dt, start, trim)
    d, r = a[:, i0:i1] - b[:, i0:i1], b[:, i0:i1]
    out = {}
    for g, rows in (("v", V_ROWS), ("i", I_ROWS)):
        peak = float(np.max(np.abs(r[rows])))
        out[g + "_maxabs"] = float(np.max(np.abs(d[rows])))
        out[g + "_peak_ref"] = peak
        out[g + "_max_rel"] = out[g + "_maxabs"] / peak
        out[g + "_rms"] = float(np.sqrt(np.mean(d[rows] ** 2)))
        out[g + "_nrms"] = out[g + "_rms"] / float(np.sqrt(np.mean(r[rows] ** 2)))
        out[g + "_max_phase_abs"] = {NAMES[k]: float(np.max(np.abs(d[k]))) for k in rows}
    return out


def prefault_mismatch(test, ref, dt, t_incept, margin=0.5e-3):
    """Largest difference before the inception instant, relative to the reference peak (voltage, current)."""
    k1 = int((t_incept - margin) / dt)
    if k1 < 10:
        return {"v": float("nan"), "i": float("nan")}
    d = np.abs(test[:, :k1] - ref[:, :k1])
    return {"v": float(d[V_ROWS].max() / np.abs(ref[V_ROWS, :k1]).max()),
            "i": float(d[I_ROWS].max() / np.abs(ref[I_ROWS, :k1]).max())}


def resample_linear(sig, t_in, t_out):
    return np.vstack([np.interp(t_out, t_in, s) for s in sig])
