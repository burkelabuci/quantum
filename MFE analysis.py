# Photobleaching removal, normalization, and Fourier analysis of
# an MFE trace.
#
# Fits an offset double-exponential bleaching curve to the Mean
# intensity trace and divides the data by the fit to normalize it.
# Transient frames (spikes/dips) are excluded from the fit itself,
# not just marked afterwards, so they cannot distort the baseline.
# Then it computes the digital Fourier transform of the normalized
# deltaF/F trace, zero-padded so the frequency grid has
# FFT_PAD_FACTOR (default 3) times as many bins as the time series
# has samples, i.e. 3x finer frequency spacing. A periodic MFE at
# the modulation frequency shows up as a peak in the amplitude
# spectrum. No magnet/AIN1 information is used or asked for.
#
# Usage:
#   python mfe_bleach_normalize.py [mfe.csv]
# With no argument, ONE file-picker window pops up for the CSV.
#
# Accepted CSV layouts (the Mean column is found by its header):
#   [inch],Mean                          (ImageJ export)
#   Point,Time (s),Mean,AIN1 (V)         (merged file; AIN1 ignored)
#
# Saves next to the CSV:
#   <stem>_normalized.csv    frame, x, Mean, fit, normalized,
#                            residual %, used_in_fit
#   <stem>_normalized_trace.png  normalized trace plot (also shown)
#   <stem>_dft.csv           frequency (Hz), amplitude (%), power
#   <stem>_dft_spectrum.png  DFT amplitude spectrum (also shown)
# Fit parameters, RMS, clipped frames, and the DFT peak are
# printed to the console.
#
# Needs: numpy, matplotlib, scipy

import csv
import os
import sys

import numpy as np
import matplotlib.pyplot as plt
from scipy.optimize import curve_fit

# --- parameters (change these at the top, nowhere else) ---
EXCLUDE_FRAMES = [0]            # 0-based frames always excluded (0 = startup)
EXCLUDE_TRANSIENT_FRAMES = []   # extra frames to exclude from the fit itself
AUTO_CLIP_SIGMA = 4.0           # auto-exclude fit residuals beyond this many sigma
AUTO_CLIP_MIN_PERCENT = 2.0     # ...and beyond this % of the fit value, so a
                                # slow ~1% sag is not clipped as a transient
MAX_CLIP_ITERATIONS = 3         # refit after clipping, at most this many times
FRAME_INTERVAL_S = 1.0          # frame spacing when the CSV has no time column
FFT_PAD_FACTOR = 3              # frequency bins = this x the number of time samples
PEAK_PAD_FACTOR = 30            # finer grid used only to locate the exact peak
PEAK_PROMINENCE_PERCENT = 0.05  # minimum prominence (%) for listing local peaks
DFT_ZOOM_MAX_HZ = 0.12         # upper limit of the zoomed spectrum panel
DFT_WINDOW = "hann"             # "hann" or "none" (window before the DFT)
DFT_DETREND_LINEAR = False      # also remove a linear trend before the DFT
MARK_FREQUENCY_HZ = 0.05        # reference line on the spectrum (None = no line)
TARGET_FREQUENCY_HZ = 0.05      # known modulation frequency (20 s period)
FIT_HARMONICS = (1, 3, 5)       # odd harmonics of the square-wave response
LSQ_TREND_ORDER = 1             # trend terms in the known-frequency fit (0, 1, or 2)
SHOW_PLOT = True                # pop up the plot windows at the end
FIGURE_DPI = 150


# ------------------------------------------------------------------- input

def pick_file(title):
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    path = filedialog.askopenfilename(
        title=title, filetypes=[("CSV", "*.csv"), ("All files", "*.*")])
    root.destroy()
    return path


def read_csv_columns(path):
    """Return (header_lowercase, dict of column name -> float array)."""
    with open(path, newline="") as f:
        rows = [row for row in csv.reader(f) if row]
    header = [c.strip().lower() for c in rows[0]]
    columns = {}
    for i, name in enumerate(header):
        values = []
        for row in rows[1:]:
            try:
                values.append(float(row[i]))
            except (ValueError, IndexError):
                values.append(np.nan)
        columns[name] = np.array(values)
    return header, columns


def find_column(header, columns, keyword):
    for name in header:
        if keyword in name:
            return columns[name]
    return None


def load_trace(path):
    """Return (x, x_label, mean) from an MFE CSV."""
    header, columns = read_csv_columns(path)
    mean = find_column(header, columns, "mean")
    if mean is None:
        raise ValueError(f"No Mean column found in {path} (header: {header})")
    time = find_column(header, columns, "time")
    if time is not None:
        return time, "Time (s)", mean
    return np.arange(len(mean)) * FRAME_INTERVAL_S, "Frame", mean


# ------------------------------------------------------------------- fitting

def double_exp(x, offset, amp1, tau1, amp2, tau2):
    return offset + amp1 * np.exp(-x / tau1) + amp2 * np.exp(-x / tau2)


def fit_bleaching(x, y, use_mask):
    """Offset double-exponential fit on the masked points only."""
    xu, yu = x[use_mask], y[use_mask]
    x_span = max(xu.max() - xu.min(), 1.0)
    offset0 = max(yu[-5:].mean() * 0.95, 0.0)
    amp0 = max((yu.max() - offset0) / 2.0, 1.0)
    p0 = [offset0, amp0, x_span / 50.0, amp0, x_span / 4.0]
    lower = [0.0, 0.0, x_span / 1000.0, 0.0, x_span / 1000.0]
    upper = [yu.max(), yu.max() * 2, x_span * 10, yu.max() * 2, x_span * 10]
    p0 = np.clip(p0, lower, upper)
    popt, _ = curve_fit(double_exp, xu, yu, p0=p0, bounds=(lower, upper),
                        maxfev=20000)
    return popt


def robust_sigma(residuals):
    mad = np.median(np.abs(residuals - np.median(residuals)))
    return 1.4826 * mad if mad > 0 else np.std(residuals)


def fit_with_clipping(x, y, base_mask):
    """
    Fit, auto-exclude transient residuals from the fit itself, and
    refit. A point is clipped only if it is beyond AUTO_CLIP_SIGMA
    AND beyond AUTO_CLIP_MIN_PERCENT of the fit value.
    Returns (popt, fit_mask, rms_before, rms_after, clipped).
    """
    mask = base_mask.copy()
    popt = fit_bleaching(x, y, mask)
    rms_before = np.sqrt(np.mean((y[mask] - double_exp(x[mask], *popt)) ** 2))
    clipped = []
    for _ in range(MAX_CLIP_ITERATIONS):
        fit_now = double_exp(x, *popt)
        residuals = y - fit_now
        sigma = robust_sigma(residuals[mask])
        new_clipped = [i for i in range(len(y))
                       if mask[i]
                       and abs(residuals[i]) > AUTO_CLIP_SIGMA * sigma
                       and abs(residuals[i]) > AUTO_CLIP_MIN_PERCENT / 100.0 * fit_now[i]]
        if not new_clipped:
            break
        for i in new_clipped:
            mask[i] = False
            clipped.append(i)
        popt = fit_bleaching(x, y, mask)
    rms_after = np.sqrt(np.mean((y[mask] - double_exp(x[mask], *popt)) ** 2))
    return popt, mask, rms_before, rms_after, sorted(clipped)


# ------------------------------------------------------------------- DFT

def prepare_dft_series(x, normalized, fit_mask):
    """
    Evenly sampled deltaF/F series for the DFT. The series starts at
    the first used frame; excluded/clipped frames inside the series
    are filled by linear interpolation between used neighbours, so
    the sampling stays uniform. Returns (delta_f_over_f, dt_seconds).
    """
    used = np.where(fit_mask)[0]
    start = used[0]
    idx = np.arange(start, len(normalized))
    delta = normalized[idx] - 1.0
    good = fit_mask[idx]
    if not good.all():
        delta = np.interp(idx, idx[good], delta[good])
    diffs = np.diff(x[idx])
    dt = float(np.median(diffs))
    return delta, dt


def compute_dft(delta, dt, pad_factor, window_name, detrend_linear):
    """
    Amplitude spectrum of deltaF/F. Zero-padded to pad_factor * N
    points, so the frequency spacing is pad_factor times finer than
    the unpadded DFT. Amplitudes are in percent: a pure sine of
    amplitude A% at an exact bin reads A%. Returns
    (freqs_hz, amplitude_percent, power_percent2).
    """
    n = len(delta)
    series = delta - delta.mean()
    if detrend_linear:
        t = np.arange(n)
        slope, intercept = np.polyfit(t, series, 1)
        series = series - (slope * t + intercept)
    if window_name == "hann":
        window = np.hanning(n)
    elif window_name == "none":
        window = np.ones(n)
    else:
        raise ValueError(f"Unknown DFT_WINDOW: {window_name}")
    n_padded = pad_factor * n
    spectrum = np.fft.rfft(series * window, n=n_padded)
    freqs = np.fft.rfftfreq(n_padded, d=dt)
    amplitude = 2.0 * np.abs(spectrum) / window.sum() * 100.0
    amplitude[0] /= 2.0                       # DC bin is not doubled
    if n_padded % 2 == 0:
        amplitude[-1] /= 2.0                  # Nyquist bin is not doubled
    power = amplitude ** 2 / 2.0              # mean-square power per bin
    return freqs, amplitude, power


def locate_exact_peak(delta, dt):
    """
    Locate the exact spectral peak on a finer frequency grid
    (PEAK_PAD_FACTOR x zero-padding), so the reported peak frequency
    is not limited to the coarse FFT_PAD_FACTOR bin spacing.
    Returns (peak_freq_hz, peak_amplitude_percent, local_peaks),
    where local_peaks is a list of (freq, amplitude) sorted by
    amplitude, largest first.
    """
    from scipy.signal import find_peaks
    freqs, amplitude, _ = compute_dft(
        delta, dt, PEAK_PAD_FACTOR, DFT_WINDOW, DFT_DETREND_LINEAR)
    peak_idx = 1 + int(np.argmax(amplitude[1:]))
    # Parabolic refinement around the fine-grid maximum.
    if 0 < peak_idx < len(amplitude) - 1:
        a0, a1, a2 = amplitude[peak_idx - 1], amplitude[peak_idx], amplitude[peak_idx + 1]
        denom = a0 - 2 * a1 + a2
        shift = 0.5 * (a0 - a2) / denom if denom != 0 else 0.0
        peak_freq = freqs[peak_idx] + shift * (freqs[1] - freqs[0])
        peak_amp = a1 - 0.25 * (a0 - a2) * shift
    else:
        peak_freq, peak_amp = freqs[peak_idx], amplitude[peak_idx]
    local_idx, _ = find_peaks(amplitude[1:],
                              prominence=PEAK_PROMINENCE_PERCENT)
    local_peaks = sorted(
        ((float(freqs[i + 1]), float(amplitude[i + 1])) for i in local_idx),
        key=lambda fa: -fa[1])
    return float(peak_freq), float(peak_amp), local_peaks


def fit_known_frequency(x, normalized, fit_mask):
    """
    Least-squares (lock-in) amplitude at the known modulation
    frequency. Fits deltaF/F with sine+cosine terms at
    TARGET_FREQUENCY_HZ and its odd harmonics (a square-wave
    response has odd harmonics), plus constant/trend terms, using
    only the used frames at their actual times (gaps are fine).
    This is more accurate than reading a DFT bin: the frequency is
    known exactly, the trend absorbs slow drift that would leak
    into the 0.05 Hz bin, and the harmonics absorb the square
    wave's non-sinusoidal shape. Returns a dict with the
    fundamental amplitude (% +/- SE), phase, F-test p-value for the
    fundamental terms, and the implied square-wave on-off step (%).
    The p-value assumes white residuals; slow drift makes it
    optimistic, so treat it as a guide, not proof.
    """
    from scipy import stats
    t = x[fit_mask]
    d = normalized[fit_mask] - 1.0
    t_centered = t - t.mean()
    columns = [np.ones_like(t)]
    names = ["const"]
    if LSQ_TREND_ORDER >= 1:
        columns.append(t_centered)
        names.append("linear")
    if LSQ_TREND_ORDER >= 2:
        columns.append(t_centered ** 2)
        names.append("quadratic")
    for h in FIT_HARMONICS:
        columns.append(np.cos(2 * np.pi * h * TARGET_FREQUENCY_HZ * t))
        names.append(f"cos{h}")
        columns.append(np.sin(2 * np.pi * h * TARGET_FREQUENCY_HZ * t))
        names.append(f"sin{h}")
    design = np.column_stack(columns)
    beta, _, _, _ = np.linalg.lstsq(design, d, rcond=None)
    residuals = d - design @ beta
    dof = len(d) - design.shape[1]
    sigma2 = float(residuals @ residuals) / dof
    cov = sigma2 * np.linalg.inv(design.T @ design)
    i0 = names.index("cos1")
    a_cos, a_sin = beta[i0], beta[i0 + 1]
    amplitude = float(np.hypot(a_cos, a_sin))
    if amplitude > 0:
        var_amp = (a_cos ** 2 * cov[i0, i0] + a_sin ** 2 * cov[i0 + 1, i0 + 1]
                   + 2 * a_cos * a_sin * cov[i0, i0 + 1]) / amplitude ** 2
        se_amp = float(np.sqrt(var_amp))
    else:
        se_amp = float(np.sqrt(cov[i0, i0]))
    phase_deg = float(np.degrees(np.arctan2(a_sin, a_cos)))
    keep = [i for i, name in enumerate(names) if name not in ("cos1", "sin1")]
    beta0, _, _, _ = np.linalg.lstsq(design[:, keep], d, rcond=None)
    resid0 = d - design[:, keep] @ beta0
    f_stat = ((float(resid0 @ resid0) - float(residuals @ residuals)) / 2.0) \
        / (float(residuals @ residuals) / dof)
    p_value = float(stats.f.sf(f_stat, 2, dof))
    return {"amplitude_percent": amplitude * 100.0,
            "se_percent": se_amp * 100.0,
            "phase_deg": phase_deg,
            "p_value": p_value,
            "square_step_percent": amplitude * 100.0 * np.pi / 2.0,
            "residual_percent": float(np.sqrt(sigma2)) * 100.0,
            "n_used": int(len(d))}


def report_known_frequency(result):
    return (f"Known-frequency fit at {TARGET_FREQUENCY_HZ} Hz "
            f"(harmonics {FIT_HARMONICS}, trend order {LSQ_TREND_ORDER}):\n"
            f"  fundamental amplitude: {result['amplitude_percent']:.3f}% "
            f"+/- {result['se_percent']:.3f}% SE, "
            f"phase {result['phase_deg']:.0f} deg, p = {result['p_value']:.3g}\n"
            f"  implied square-wave on-off step: "
            f"{result['square_step_percent']:.3f}% "
            f"(fundamental x pi/2)\n"
            f"  residual scatter: {result['residual_percent']:.3f}% "
            f"over {result['n_used']} used frames")


def report_dft_peak(freqs, amplitude, exact_peak):
    """Exact peak location, local peaks, amplitude at marked frequency."""
    peak_freq, peak_amp, local_peaks = exact_peak
    lines = [f"DFT: {len(freqs)} frequency bins up to {freqs[-1]:.3f} Hz, "
             f"spacing {freqs[1] - freqs[0]:.5f} Hz",
             f"  exact peak: {peak_amp:.3f}% at {peak_freq:.4f} Hz "
             f"(period {1.0 / peak_freq:.1f} s)"]
    if local_peaks:
        listed = ", ".join(f"{f:.4f} Hz ({a:.3f}%)" for f, a in local_peaks[:5])
        lines.append(f"  local peaks: {listed}")
    if MARK_FREQUENCY_HZ is not None:
        near = int(np.argmin(np.abs(freqs - MARK_FREQUENCY_HZ)))
        lines.append(f"  amplitude at {MARK_FREQUENCY_HZ} Hz: "
                     f"{amplitude[near]:.3f}% (bin {freqs[near]:.4f} Hz)")
    return "\n".join(lines)


# ------------------------------------------------------------------- outputs

def save_normalized_plot(stem_path, x, x_label, normalized, fit_mask):
    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.plot(x, normalized, "o-", ms=4, lw=1, color="C0")
    ax.plot(x[~fit_mask], normalized[~fit_mask], "x", ms=8, color="C3",
            label="Excluded from fit")
    ax.axhline(1.0, color="k", lw=1)
    ax.set_xlabel(x_label)
    ax.set_ylabel("Normalized intensity")
    ax.set_title("Bleaching-corrected (normalized) trace")
    ax.grid(alpha=0.3)
    if (~fit_mask).any():
        ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(f"{stem_path}_normalized_trace.png", dpi=FIGURE_DPI)


def save_dft_plot(stem_path, freqs, amplitude, exact_peak, known_result=None):
    peak_freq, peak_amp, _ = exact_peak
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.5),
                             gridspec_kw={"width_ratios": [1, 1]})
    for ax, x_max, title in [
            (axes[0], freqs[-1], "Full spectrum"),
            (axes[1], DFT_ZOOM_MAX_HZ, f"Zoom 0-{DFT_ZOOM_MAX_HZ} Hz")]:
        ax.plot(freqs, amplitude, "-", lw=1.2, color="C0")
        ax.fill_between(freqs, amplitude, color="C0", alpha=0.15)
        ax.plot([peak_freq], [peak_amp], "o", color="C3", ms=7,
                label=f"exact peak {peak_freq:.4f} Hz, {peak_amp:.3f}%")
        if known_result is not None:
            ax.plot([TARGET_FREQUENCY_HZ],
                    [known_result["amplitude_percent"]], "s", color="C2", ms=7,
                    label=f"LSQ at {TARGET_FREQUENCY_HZ} Hz: "
                          f"{known_result['amplitude_percent']:.3f}% "
                          f"+/- {known_result['se_percent']:.3f}%")
        ax.annotate(f"{peak_freq:.4f} Hz\n{peak_amp:.3f}%",
                    xy=(peak_freq, peak_amp),
                    xytext=(peak_freq + 0.35 * x_max, peak_amp * 0.85),
                    fontsize=9, color="C3",
                    arrowprops=dict(arrowstyle="->", color="C3"))
        if MARK_FREQUENCY_HZ is not None:
            ax.axvline(MARK_FREQUENCY_HZ, color="0.4", ls="--", lw=1.0,
                       label=f"{MARK_FREQUENCY_HZ} Hz")
        ax.set_xlim(0, x_max)
        ax.set_xlabel("Frequency (Hz)")
        ax.set_ylabel("Amplitude (% of F)")
        ax.set_title(title, fontsize=10)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)
    fig.suptitle(f"DFT amplitude spectrum of deltaF/F "
                 f"(zero-padded {FFT_PAD_FACTOR}x, {DFT_WINDOW} window)")
    fig.tight_layout()
    fig.savefig(f"{stem_path}_dft_spectrum.png", dpi=FIGURE_DPI)


def save_dft_csv(stem_path, freqs, amplitude, power):
    with open(f"{stem_path}_dft.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["frequency_hz", "amplitude_percent", "power_percent2"])
        for i in range(len(freqs)):
            w.writerow([f"{freqs[i]:.6f}", f"{amplitude[i]:.6f}",
                        f"{power[i]:.6f}"])


def save_csv(stem_path, x, y, fit_y, normalized, fit_mask):
    with open(f"{stem_path}_normalized.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["frame", "x", "Mean", "fit", "normalized",
                    "residual_percent", "used_in_fit"])
        for i in range(len(y)):
            w.writerow([i, f"{x[i]:.4f}", f"{y[i]:.3f}", f"{fit_y[i]:.3f}",
                        f"{normalized[i]:.6f}",
                        f"{(normalized[i] - 1) * 100:.4f}",
                        int(fit_mask[i])])


# ------------------------------------------------------------------- main

def main():
    mfe_path = sys.argv[1] if len(sys.argv) > 1 else pick_file(
        "Select the MFE CSV")
    if not mfe_path:
        print("No CSV selected, stopping.")
        return
    print(f"File: {mfe_path}")
    x, x_label, y = load_trace(mfe_path)
    n = len(y)

    base_mask = np.ones(n, dtype=bool)
    for i in EXCLUDE_FRAMES + EXCLUDE_TRANSIENT_FRAMES:
        if 0 <= i < n:
            base_mask[i] = False
    print(f"Frames: {n}; excluded up front: "
          f"{sorted(set(EXCLUDE_FRAMES + EXCLUDE_TRANSIENT_FRAMES))}")

    popt, fit_mask, rms_before, rms_after, clipped = fit_with_clipping(
        x, y, base_mask)
    offset, amp1, tau1, amp2, tau2 = popt
    fit_y = double_exp(x, *popt)
    normalized = y / fit_y
    scatter_percent = normalized[fit_mask].std(ddof=1) * 100.0
    print(f"Fit: offset {offset:.1f}, A1 {amp1:.1f} tau1 {tau1:.2f}, "
          f"A2 {amp2:.1f} tau2 {tau2:.2f} ({x_label} units)")
    print(f"RMS residual: {rms_before:.2f} before clipping, "
          f"{rms_after:.2f} after; auto-clipped frames: {clipped}")
    print(f"Normalized scatter (used frames): {scatter_percent:.3f}%")

    delta, dt = prepare_dft_series(x, normalized, fit_mask)
    freqs, amplitude, power = compute_dft(
        delta, dt, FFT_PAD_FACTOR, DFT_WINDOW, DFT_DETREND_LINEAR)
    print(f"DFT input: {len(delta)} samples, dt = {dt:.4f} s, "
          f"zero-padded to {FFT_PAD_FACTOR * len(delta)} points")
    exact_peak = locate_exact_peak(delta, dt)
    print(report_dft_peak(freqs, amplitude, exact_peak))
    known_result = fit_known_frequency(x, normalized, fit_mask)
    print(report_known_frequency(known_result))

    out_dir = os.path.dirname(os.path.abspath(mfe_path))
    stem = os.path.splitext(os.path.basename(mfe_path))[0]
    stem_path = os.path.join(out_dir, stem)
    save_csv(stem_path, x, y, fit_y, normalized, fit_mask)
    save_normalized_plot(stem_path, x, x_label, normalized, fit_mask)
    save_dft_csv(stem_path, freqs, amplitude, power)
    save_dft_plot(stem_path, freqs, amplitude, exact_peak, known_result)
    print(f"Saved:\n  {stem_path}_normalized.csv\n"
          f"  {stem_path}_normalized_trace.png\n"
          f"  {stem_path}_dft.csv\n"
          f"  {stem_path}_dft_spectrum.png")
    if SHOW_PLOT:
        plt.show()
    plt.close("all")


if __name__ == "__main__":
    main()