# Tile-wise MFE map of a CCD TIFF stack.
#
# Pops up a file picker for a multi-frame TIFF, divides the whole
# image into 5 x 5 um tiles, and for every tile computes the mean
# intensity time series, removes photobleaching, and computes
# the digital Fourier transform of deltaF (F minus the bleaching
# fit, in counts). The main output is an image map of the DFT
# amplitude of deltaF at the modulation
# frequency (0.05 Hz) for every tile. It also computes a raw
# magnet-on minus magnet-off analysis (counts and percent) for
# every tile and for the full image. The normalized DFT/LSQ
# analysis does not need the magnet state; the raw on-off
# analysis uses the AIN1 record when one is supplied, otherwise
# it falls back to the 10 s on / 10 s off timing parameters
# below (check the phase offset if you use the fallback).
#
# test comment 12/12/2026 4:34 PM PST
# Usage:
#   python tile_mfe_map_dF.py [stack.tif] [ain1.csv]
# With no argument, a file-picker window pops up for the TIFF,
# then (for the raw on-off analysis) an optional picker for the
# AIN1 CSV. Cancelling the AIN1 picker uses the timing fallback.
#
# Saves next to the TIFF (set SAVE_EXTRA_FIGURES = False to
# keep only the inspector figure and the CSV):
#   <stem>_dF_tile_inspector.png   the inspector figure: original /
#                                  mapping / merged on top, raw,
#                                  deltaF, DFT of deltaF below
#   (all outputs carry the _dF suffix so they do not overwrite
#    the deltaF/F version's outputs; other names below likewise)
#   <stem>_mean_image.png          original image (mean projection
#                                  of all frames) with tile grid
#   <stem>_original_mapping_merged.png
#                                  original image, DFT amplitude
#                                  mapping, and merged overlay,
#                                  all at the same full-image size
#   <stem>_tile_amplitude_map.png  DFT amplitude at 0.05 Hz per tile
#   <stem>_tile_raw_onoff_map.png  raw on mean, raw off mean,
#                                  raw on-off (counts and %),
#                                  bleach-adjusted raw step
#   <stem>_raw_onoff_image.png     full-resolution mean-on image,
#                                  mean-off image, on-off counts
#                                  and on-off % images
#   <stem>_tile_maps.png           original image, mean intensity,
#                                  raw on-off maps, DFT amplitude,
#                                  LSQ amplitude, LSQ phase, SNR,
#                                  exact-peak frequency maps
#   <stem>_tile_mfe.csv            one row per tile: position (px
#                                  and um), mean intensity, raw
#                                  on/off means and differences,
#                                  DFT amplitude at 0.05 Hz, exact
#                                  peak frequency/amplitude, LSQ
#                                  amplitude +/- SE, phase, implied
#                                  square-wave step, SNR, scatter
#
# Interactive tile inspector: after the analysis an interactive
# window opens with three same-size images on top: the original
# image (mean projection, tile grid drawn on it), the DFT
# amplitude mapping upsampled to the full image pixel grid, and
# the merged overlay of the mapping on the original. Click any
# tile on any of the three images and the lower panels show that
# tile's MFE analysis: raw trace with bleaching fit, magnet-on
# shading and raw on/off means, deltaF trace (F minus the
# bleaching fit, in counts), and the DFT spectrum of deltaF
# with the exact peak and 0.05 Hz LSQ amplitude
# marked. The selected tile's numbers (including the raw
# on-off difference) print to the console, not onto the
# figure. The
# selected tile is outlined in red on both images. Press "s" to
# save the current tile's detail figure as
# <stem>_tile_<tx>_<ty>_detail.png. The tile with the largest
# DFT amplitude is selected at the start.
#
# Bleaching: by default the two time constants are fitted once on
# the whole-frame trace and shared by all tiles (per-tile tau fits
# are unstable for dim tiles); each tile then gets its own offset
# and amplitudes by linear least squares. Set BLEACH_METHOD =
# "per_tile" for a full double-exponential fit in every tile
# (slower). Transient frames are excluded from the fits.
#
# Needs: numpy, matplotlib, scipy; tifffile is used if installed,
# otherwise Pillow reads the multipage TIFF.

import csv
import os
import sys

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from scipy.optimize import curve_fit

# --- parameters (change these at the top, nowhere else) ---
UM_PER_PX = 0.214               # measured 2026-12-12 from the resolution
                                # chart (7 periods x 10 um over 327 px)
                                # with the 40x objective (AIS Plan Fluor,
                                # NA 0.60), at CALIBRATION_IMAGE_WIDTH_PX
                                # below. This calibration is for 40x
                                # only: with a different magnification
                                # the scale is different and must be
                                # calibrated separately (e.g. with the
                                # resolution chart at that objective),
                                # then UM_PER_PX changed here.
CALIBRATION_MAGNIFICATION = 40  # objective magnification UM_PER_PX was
                                # calibrated at; a different objective
                                # needs its own calibration
CALIBRATION_IMAGE_WIDTH_PX = 960  # image width (px) the scale above was
                                # measured at (2x2-binned Retiga R3);
                                # other widths rescale automatically,
                                # e.g. 1920 px unbinned -> 0.107 um/px
TILE_UM = 5.0                   # tile size (um, square tiles)
TILE_STRIDE_UM = None           # tile step (um); None = TILE_UM
                                # (non-overlapping). A smaller stride
                                # (e.g. 1.0 or 2.5) gives overlapping
                                # sliding tiles: denser sampling and a
                                # smoother map, but neighbouring tiles
                                # share pixels, so the independent
                                # resolution is still about TILE_UM.
                                # Smaller TILE_UM improves resolution
                                # at the cost of noisier tiles
                                # (fewer pixels averaged per tile).
MERGED_MAP_ALPHA = 0.85         # max opacity of the merged overlay
FRAME_INTERVAL_S = 1.0          # seconds between frames (1 Hz triggering)
EXCLUDE_FRAMES = [0]            # 0-based frames always excluded (0 = startup)
EXCLUDE_TRANSIENT_FRAMES = []   # extra frames to exclude from the fits
AUTO_CLIP_SIGMA = 4.0           # auto-exclude fit residuals beyond this many sigma
AUTO_CLIP_MIN_PERCENT = 2.0     # ...and beyond this % of the fit value
BLEACH_METHOD = "shared_tau"    # "shared_tau" (fast, robust) or "per_tile"
FFT_PAD_FACTOR = 3              # frequency bins = this x the number of time samples
DFT_ZOOM_MAX_HZ = 0.12          # upper limit of the tile spectrum zoom panel
FIXED_DETAIL_AXES = True        # True: bottom detail panels keep the same
                                # axis limits for every tile (computed once
                                # from all tiles), so clicking tiles does
                                # not rescale the axes. False: rescale
                                # each panel to the clicked tile.
DFT_WINDOW = "hann"             # "hann" or "none" (window before the DFT)
TARGET_FREQUENCY_HZ = 0.05      # known modulation frequency (20 s period)
DOMINANT_FREQ_GATE = False      # False (default): the amplitude map plots
                                # every tile's DFT amplitude at
                                # TARGET_FREQUENCY_HZ (magnet switching
                                # frequency). True would darken tiles
                                # whose dominant frequency is elsewhere.
DOMINANT_FREQ_TOLERANCE_HZ = None  # match tolerance; None = one frequency
                                # resolution element, 1 / record duration
RAW_ON_OFF = True               # also compute raw magnet-on minus magnet-off
AIN1_PATH = ""                  # AIN1 CSV for magnet state; "" = CLI/picker
ASK_FOR_AIN1 = True             # pop an AIN1 picker if no AIN1 path is given
AIN1_THRESHOLD_V = 2.5          # AIN1 above this (V) counts as magnet on
MAGNET_ON_S = 10.0              # timing fallback: magnet-on duration (s)
MAGNET_OFF_S = 10.0             # timing fallback: magnet-off duration (s)
MAGNET_PHASE_OFFSET_S = 0.0     # timing fallback: start time of an on block.
                                # 0.0 assumes frame 0 starts an on block.
                                # The magnet is NOT synced to the camera
                                # start (Dec 9, 2026 AIN1 first switches
                                # at 1.8-10.8 s), so for real runs use
                                # the AIN1 file; if you must use timing,
                                # set this from the AIN1 transitions
                                # (negative if the run starts mid-block:
                                # switches at 5.8/15.8 s starting ON
                                # means offset = 5.8 - 10 = -4.2)
EXCLUDE_MAGNET_TRANSITION_FRAMES = 0  # exclude this many frames around
                                # each magnet switch from raw on-off
FIT_HARMONICS = (1, 3, 5)       # odd harmonics of the square-wave response
LSQ_TREND_ORDER = 1             # trend terms in the known-frequency fit (0, 1, or 2)
NOISE_BAND_HZ = (0.10, 0.30)    # band for the per-tile noise floor (SNR)
NOISE_EXCLUDE_HZ = (0.15, 0.25)  # harmonics excluded from the noise band
NOISE_EXCLUDE_HALF_WIDTH_HZ = 0.01
SHOW_PLOT = True                # pop up the inspector window at the end
SAVE_INSPECTOR_FIGURE = True    # save the inspector figure (original /
                                # mapping / merged + raw, deltaF,
                                # deltaF, DFT of deltaF) as <stem>_dF_tile_inspector.png
SAVE_EXTRA_FIGURES = True       # also save the other figures (mean image,
                                # trio, amplitude map, raw maps, panel);
                                # False = only the inspector figure
SAVE_CSV = True                 # save the per-tile results CSV
OUTPUT_SUFFIX = "_dF"           # appended to output names (deltaF version)
FIGURE_DPI = 200


# ------------------------------------------------------------------- TIFF input

def pick_file(title):
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    path = filedialog.askopenfilename(
        title=title, filetypes=[("TIFF", "*.tif *.tiff"), ("All files", "*.*")])
    root.destroy()
    return path


def pick_csv_file(title):
    """CSV picker; returns "" if cancelled or no GUI is available."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        path = filedialog.askopenfilename(
            title=title, filetypes=[("CSV", "*.csv"), ("All files", "*.*")])
        root.destroy()
        return path
    except Exception:
        return ""


# ------------------------------------------------------------------- magnet state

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


def magnet_state_from_ain1(path, n_frames, frame_times):
    """
    Boolean magnet-on array (length n_frames) from an AIN1 CSV.
    AIN1 above AIN1_THRESHOLD_V is magnet on. Equal-length files
    are paired by row (as in the Dec 9 analyses); otherwise each
    frame takes the nearest AIN1 sample in time when a time
    column exists, else rows are truncated/padded.
    """
    header, columns = read_csv_columns(path)
    ain1 = find_column(header, columns, "ain1")
    if ain1 is None:
        ain1 = find_column(header, columns, "ain")
    if ain1 is None:
        raise ValueError(f"No AIN1 column found in {path} (header: {header})")
    ain1_time = find_column(header, columns, "time")
    if len(ain1) == n_frames:
        values = ain1
        pairing = "paired by row"
    elif ain1_time is not None and np.isfinite(ain1_time).all():
        order = np.argsort(ain1_time)
        sorted_time = ain1_time[order]
        sorted_ain1 = ain1[order]
        idx = np.searchsorted(sorted_time, frame_times)
        idx = np.clip(idx, 0, len(sorted_time) - 1)
        prev = np.clip(idx - 1, 0, len(sorted_time) - 1)
        choose_prev = (np.abs(frame_times - sorted_time[prev])
                       <= np.abs(frame_times - sorted_time[idx]))
        nearest = np.where(choose_prev, prev, idx)
        values = sorted_ain1[nearest]
        pairing = "nearest AIN1 sample in time"
    else:
        values = np.empty(n_frames)
        take = min(n_frames, len(ain1))
        values[:take] = ain1[:take]
        if take < n_frames:
            values[take:] = ain1[-1]
        pairing = "paired by row (truncated/padded)"
    state = values > AIN1_THRESHOLD_V
    return state, f"AIN1 file {path} ({pairing}, threshold {AIN1_THRESHOLD_V} V)"


def magnet_state_from_timing(frame_times):
    """Magnet-on array from the 10 s on / 10 s off timing fallback."""
    period = MAGNET_ON_S + MAGNET_OFF_S
    phase = (frame_times - MAGNET_PHASE_OFFSET_S) % period
    return phase < MAGNET_ON_S


def get_magnet_state(n_frames, frame_times, ain1_arg="",
                     *, use_configured_path=True, ask_for_file=True):
    """
    Returns (state, valid_mask, source_text). state is True for
    magnet-on frames; valid_mask excludes switch-transition
    frames when EXCLUDE_MAGNET_TRANSITION_FRAMES > 0. Returns
    (None, None, "") when RAW_ON_OFF is False.
    """
    if not RAW_ON_OFF:
        return None, None, ""
    path = ain1_arg or (AIN1_PATH if use_configured_path else "")
    if not path and ASK_FOR_AIN1 and ask_for_file:
        path = pick_csv_file("Select the AIN1 CSV (cancel = timing fallback)")
    if path:
        state, source = magnet_state_from_ain1(path, n_frames, frame_times)
    else:
        state = magnet_state_from_timing(frame_times)
        source = (f"timing fallback ({MAGNET_ON_S:g} s on / "
                  f"{MAGNET_OFF_S:g} s off, phase offset "
                  f"{MAGNET_PHASE_OFFSET_S:g} s; no AIN1 file)")
    valid = np.ones(n_frames, dtype=bool)
    radius = int(EXCLUDE_MAGNET_TRANSITION_FRAMES)
    if radius > 0 and n_frames > 1:
        transitions = np.where(state[1:] != state[:-1])[0] + 1
        for t_idx in transitions:
            lo = max(0, t_idx - radius)
            hi = min(n_frames, t_idx + radius)
            valid[lo:hi] = False
    return state, valid, source


def iter_frames(tif_path):
    """Yield frames of a TIFF stack one at a time as 2D float arrays."""
    try:
        import tifffile
        with tifffile.TiffFile(tif_path) as tif:
            for page in tif.pages:
                frame = page.asarray()
                if frame.ndim == 3:            # colour page: average channels
                    frame = frame[:, :, :3].mean(axis=2)
                yield frame.astype(np.float64)
        return
    except ImportError:
        pass
    from PIL import Image
    with Image.open(tif_path) as img:
        n_frames = getattr(img, "n_frames", 1)
        for i in range(n_frames):
            img.seek(i)
            frame = np.asarray(img)
            if frame.ndim == 3:
                frame = frame[:, :, :3].mean(axis=2)
            yield frame.astype(np.float64)


def tile_starts(length, tile_px, stride_px):
    """Centered tile start positions along one image axis."""
    if length < tile_px:
        return np.array([0])
    n_tiles = 1 + (length - tile_px) // stride_px
    span = (n_tiles - 1) * stride_px + tile_px
    offset = (length - span) // 2
    return offset + np.arange(n_tiles) * stride_px


def tile_grid(shape, tile_px, stride_px):
    """
    Tile grid for an image shape. Returns a dict with tile counts,
    start positions (px) along each axis, stride, and shape.
    Stride = tile size gives the usual non-overlapping grid;
    a smaller stride gives overlapping sliding tiles.
    """
    height, width = shape
    x_starts = tile_starts(width, tile_px, stride_px)
    y_starts = tile_starts(height, tile_px, stride_px)
    return {"n_x": len(x_starts), "n_y": len(y_starts),
            "x_starts": x_starts, "y_starts": y_starts,
            "stride_px": int(stride_px), "shape": shape}


def tile_time_series(tif_path, tile_px, stride_px):
    """
    Mean intensity of every tile in every frame, plus the mean
    projection (original image averaged over all frames). Tile
    means are computed with an integral image, so overlapping
    tiles (stride < tile size) cost the same as non-overlapping
    ones. Returns (series, grid, mean_image): series has shape
    (n_frames, n_y, n_x).
    """
    series_list = []
    grid = None
    image_sum = None
    for frame in iter_frames(tif_path):
        if grid is None:
            grid = tile_grid(frame.shape, tile_px, stride_px)
            image_sum = np.zeros(frame.shape, dtype=np.float64)
        image_sum += frame
        integral = np.zeros((frame.shape[0] + 1, frame.shape[1] + 1))
        integral[1:, 1:] = np.cumsum(np.cumsum(frame, axis=0), axis=1)
        x0 = grid["x_starts"]
        y0 = grid["y_starts"]
        x1 = np.minimum(x0 + tile_px, frame.shape[1])
        y1 = np.minimum(y0 + tile_px, frame.shape[0])
        sums = (integral[np.ix_(y1, x1)] - integral[np.ix_(y0, x1)]
                - integral[np.ix_(y1, x0)] + integral[np.ix_(y0, x0)])
        areas = (y1 - y0)[:, None] * (x1 - x0)[None, :]
        series_list.append(sums / areas)
    if not series_list:
        raise ValueError(f"No frames read from {tif_path}")
    return np.array(series_list), grid, image_sum / len(series_list)


# ------------------------------------------------------------------- bleaching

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


def clip_mask(x, y, fit_y, base_mask):
    """Base mask minus transient residuals (>sigma AND >min percent)."""
    mask = base_mask.copy()
    residuals = y - fit_y
    used_resid = residuals[mask]
    mad = np.median(np.abs(used_resid - np.median(used_resid)))
    sigma = 1.4826 * mad if mad > 0 else np.std(used_resid)
    bad = (np.abs(residuals) > AUTO_CLIP_SIGMA * sigma) & \
          (np.abs(residuals) > AUTO_CLIP_MIN_PERCENT / 100.0 * fit_y)
    mask[bad] = False
    return mask


def normalize_tiles(x, series, base_mask):
    """
    Bleaching-correct every tile series.
    series: (n_frames, n_y, n_x). Returns (normalized, fit_mask,
    bleach_taus) with the same shapes; fit_mask is per tile and
    bleach_taus = (tau1, tau2) from the whole-frame trace.
    """
    n_frames, n_y, n_x = series.shape
    flat = series.reshape(n_frames, -1)
    normalized = np.empty_like(flat)
    fit_mask = np.zeros_like(flat, dtype=bool)
    whole = flat.mean(axis=1)
    popt_whole = fit_bleaching(x, whole, base_mask)
    _, _, tau1, _, tau2 = popt_whole
    bleach_taus = (float(tau1), float(tau2))

    if BLEACH_METHOD == "shared_tau":
        print(f"Shared bleaching time constants from whole-frame trace: "
              f"tau1 = {tau1:.2f} s, tau2 = {tau2:.2f} s")
        design = np.column_stack([np.ones_like(x),
                                  np.exp(-x / tau1), np.exp(-x / tau2)])
        for j in range(flat.shape[1]):
            y = flat[:, j]
            beta, _, _, _ = np.linalg.lstsq(design[base_mask], y[base_mask],
                                            rcond=None)
            fit_y = design @ beta
            mask = clip_mask(x, y, fit_y, base_mask)
            if mask.sum() >= 5 and not np.array_equal(mask, base_mask):
                beta, _, _, _ = np.linalg.lstsq(design[mask], y[mask],
                                                rcond=None)
                fit_y = design @ beta
            fit_y = np.where(fit_y > 0, fit_y, np.nan)
            normalized[:, j] = y / fit_y
            fit_mask[:, j] = mask
    elif BLEACH_METHOD == "per_tile":
        for j in range(flat.shape[1]):
            y = flat[:, j]
            try:
                popt = fit_bleaching(x, y, base_mask)
                fit_y = double_exp(x, *popt)
                mask = clip_mask(x, y, fit_y, base_mask)
                if mask.sum() >= 10 and not np.array_equal(mask, base_mask):
                    popt = fit_bleaching(x, y, mask)
                    fit_y = double_exp(x, *popt)
            except Exception:
                fit_y = np.full_like(y, np.nan)
                mask = base_mask.copy()
            fit_y = np.where(fit_y > 0, fit_y, np.nan)
            normalized[:, j] = y / fit_y
            fit_mask[:, j] = mask
    else:
        raise ValueError(f"Unknown BLEACH_METHOD: {BLEACH_METHOD}")

    return (normalized.reshape(n_frames, n_y, n_x),
            fit_mask.reshape(n_frames, n_y, n_x),
            bleach_taus)


# ------------------------------------------------------------------- DFT + LSQ

def prepare_delta_f(x, series, normalized, fit_mask):
    """
    Uniform deltaF series for every tile, in counts: deltaF is
    the raw tile mean minus its bleaching-fit baseline
    (fit = series / normalized). Start at the first base-used
    frame, interpolate each tile's clipped frames.
    Returns (delta_f, dt) with delta_f shape (n_samples, n_tiles).
    Note: deltaF amplitude scales with tile brightness -- the
    same % MFE in a brighter tile gives a larger counts
    amplitude. SNR and phase are unaffected by the scaling.
    """
    n_frames, n_y, n_x = normalized.shape
    with np.errstate(divide="ignore", invalid="ignore"):
        fit_all = np.where(normalized != 0, series / normalized, np.nan)
    flat = (series - fit_all).reshape(n_frames, -1)
    masks = fit_mask.reshape(n_frames, -1)
    start = int(np.where(masks.any(axis=1))[0][0])
    idx = np.arange(start, n_frames)
    delta = flat[idx]
    for j in range(delta.shape[1]):
        good = masks[idx, j] & np.isfinite(delta[:, j])
        if good.sum() >= 2 and not good.all():
            delta[:, j] = np.interp(idx, idx[good], delta[good, j])
    delta = np.where(np.isfinite(delta), delta, 0.0)
    dt = float(np.median(np.diff(x[idx])))
    return delta, dt


def compute_dft_all(delta, dt):
    """
    Amplitude spectra for all tiles at once (FFT over time axis).
    Returns (freqs, amplitude) with amplitude shape (n_bins, n_tiles),
    in counts: a pure sine of amplitude A counts reads A counts.
    """
    n = delta.shape[0]
    series = delta - delta.mean(axis=0, keepdims=True)
    if DFT_WINDOW == "hann":
        window = np.hanning(n)
    elif DFT_WINDOW == "none":
        window = np.ones(n)
    else:
        raise ValueError(f"Unknown DFT_WINDOW: {DFT_WINDOW}")
    n_padded = FFT_PAD_FACTOR * n
    spectrum = np.fft.rfft(series * window[:, None], n=n_padded, axis=0)
    freqs = np.fft.rfftfreq(n_padded, d=dt)
    amplitude = 2.0 * np.abs(spectrum) / window.sum()
    amplitude[0] /= 2.0
    if n_padded % 2 == 0:
        amplitude[-1] /= 2.0
    return freqs, amplitude


def amplitude_at(freqs, amplitude, target_hz):
    """Amplitude spectrum interpolated at exactly target_hz, per tile."""
    i = int(np.searchsorted(freqs, target_hz))
    i = max(1, min(i, len(freqs) - 1))
    f0, f1 = freqs[i - 1], freqs[i]
    weight = (target_hz - f0) / (f1 - f0) if f1 > f0 else 0.0
    return amplitude[i - 1] * (1 - weight) + amplitude[i] * weight


def exact_peaks(freqs, amplitude):
    """Largest non-DC peak per tile with parabolic refinement."""
    peak_idx = 1 + np.argmax(amplitude[1:], axis=0)
    n_bins = len(freqs)
    peak_freq = np.empty(amplitude.shape[1])
    peak_amp = np.empty(amplitude.shape[1])
    df = freqs[1] - freqs[0]
    for j, i in enumerate(peak_idx):
        if 0 < i < n_bins - 1:
            a0, a1, a2 = amplitude[i - 1, j], amplitude[i, j], amplitude[i + 1, j]
            denom = a0 - 2 * a1 + a2
            shift = 0.5 * (a0 - a2) / denom if denom != 0 else 0.0
            peak_freq[j] = freqs[i] + shift * df
            peak_amp[j] = a1 - 0.25 * (a0 - a2) * shift
        else:
            peak_freq[j] = freqs[i]
            peak_amp[j] = amplitude[i, j]
    return peak_freq, peak_amp


def noise_floor(freqs, amplitude):
    """Median amplitude in the noise band, harmonics excluded, per tile."""
    lo, hi = NOISE_BAND_HZ
    band = (freqs >= lo) & (freqs <= hi)
    for f_ex in NOISE_EXCLUDE_HZ:
        band &= np.abs(freqs - f_ex) > NOISE_EXCLUDE_HALF_WIDTH_HZ
    return np.median(amplitude[band], axis=0)


def fit_known_frequency_all(x, delta):
    """
    Least-squares amplitude at TARGET_FREQUENCY_HZ for all tiles.
    delta: (n_samples, n_tiles) uniform series starting at x[0]
    offset handled by caller passing matching times. Returns
    (amplitude counts, se counts, phase deg, square step counts).
    """
    t = x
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
    pinv = np.linalg.pinv(design)
    beta = pinv @ delta                      # (n_terms, n_tiles)
    residuals = delta - design @ beta
    dof = len(t) - design.shape[1]
    sigma2 = (residuals ** 2).sum(axis=0) / dof
    xtx_inv = np.linalg.inv(design.T @ design)
    i0 = names.index("cos1")
    a_cos, a_sin = beta[i0], beta[i0 + 1]
    amplitude = np.hypot(a_cos, a_sin)
    var_amp = (a_cos ** 2 * xtx_inv[i0, i0]
               + a_sin ** 2 * xtx_inv[i0 + 1, i0 + 1]
               + 2 * a_cos * a_sin * xtx_inv[i0, i0 + 1]) \
        / np.where(amplitude > 0, amplitude ** 2, 1.0)
    se = np.sqrt(sigma2 * np.where(amplitude > 0, var_amp, xtx_inv[i0, i0]))
    phase = np.degrees(np.arctan2(a_sin, a_cos))
    return (amplitude, se, phase, amplitude * np.pi / 2.0)


# ------------------------------------------------------------------- raw on-off

def raw_onoff_tiles(x, series, fit_mask, magnet_state, magnet_valid,
                    bleach_taus):
    """
    Raw magnet-on minus magnet-off per tile, in counts and %.
    Uses the per-tile fit_mask frames (startup/transients already
    excluded) intersected with magnet_valid. Two estimates:
    simple on-mean minus off-mean, and a bleach-adjusted raw
    step from y ~ bleach basis + magnet regressor (+0.5 on,
    -0.5 off), whose magnet coefficient is the on-off difference
    in raw counts with the bleaching trend accounted for. The
    adjusted percent divides by the mean fitted bleach baseline.
    Returns a dict of flat per-tile arrays.
    """
    n_frames, n_y, n_x = series.shape
    flat = series.reshape(n_frames, -1)
    masks = fit_mask.reshape(n_frames, -1)
    used = masks & magnet_valid[:, None] & np.isfinite(flat)
    on_mask = used & magnet_state[:, None]
    off_mask = used & (~magnet_state[:, None])
    n_on = on_mask.sum(axis=0)
    n_off = off_mask.sum(axis=0)

    def masked_mean(mask):
        counts = mask.sum(axis=0)
        sums = np.where(mask, flat, 0.0).sum(axis=0)
        return np.where(counts > 0, sums / np.where(counts > 0, counts, 1),
                        np.nan), counts

    on_mean, _ = masked_mean(on_mask)
    off_mean, _ = masked_mean(off_mask)
    diff_counts = on_mean - off_mean
    diff_percent = np.where(off_mean > 0,
                            100.0 * diff_counts / np.where(off_mean > 0,
                                                           off_mean, 1),
                            np.nan)

    def masked_var(mask, mean):
        counts = mask.sum(axis=0)
        ss = np.where(mask, (flat - mean[None, :]) ** 2, 0.0).sum(axis=0)
        return np.where(counts > 1, ss / np.where(counts > 1, counts - 1, 1),
                        np.nan)

    var_on = masked_var(on_mask, on_mean)
    var_off = masked_var(off_mask, off_mean)
    diff_se = np.sqrt(var_on / np.where(n_on > 0, n_on, np.nan)
                      + var_off / np.where(n_off > 0, n_off, np.nan))

    tau1, tau2 = bleach_taus
    magnet_regressor = np.where(magnet_state, 0.5, -0.5)
    design = np.column_stack([np.ones_like(x), np.exp(-x / tau1),
                              np.exp(-x / tau2), magnet_regressor])
    step_counts = np.full(flat.shape[1], np.nan)
    step_se = np.full(flat.shape[1], np.nan)
    step_percent = np.full(flat.shape[1], np.nan)
    for j in range(flat.shape[1]):
        use = used[:, j]
        if use.sum() < design.shape[1] + 2 or n_on[j] == 0 or n_off[j] == 0:
            continue
        design_use = design[use]
        y_use = flat[use, j]
        beta, _, _, _ = np.linalg.lstsq(design_use, y_use, rcond=None)
        residuals = y_use - design_use @ beta
        dof = len(y_use) - design.shape[1]
        if dof <= 0:
            continue
        sigma2 = float(residuals @ residuals) / dof
        try:
            xtx_inv = np.linalg.inv(design_use.T @ design_use)
        except np.linalg.LinAlgError:
            continue
        baseline = design_use[:, :3] @ beta[:3]
        denom = float(np.mean(baseline))
        step_counts[j] = beta[3]
        step_se[j] = float(np.sqrt(sigma2 * xtx_inv[3, 3]))
        if denom > 0:
            step_percent[j] = 100.0 * beta[3] / denom

    return {"raw_on_mean": on_mean, "raw_off_mean": off_mean,
            "raw_diff_counts": diff_counts,
            "raw_diff_percent": diff_percent,
            "raw_diff_se_counts": diff_se,
            "raw_step_counts": step_counts,
            "raw_step_se_counts": step_se,
            "raw_step_percent": step_percent,
            "n_on": n_on.astype(float), "n_off": n_off.astype(float)}


def raw_onoff_images(tif_path, magnet_state, frame_valid):
    """
    Full-resolution mean-on and mean-off images (second pass over
    the TIFF). frame_valid selects frames globally (base mask and
    magnet-transition exclusion). Returns (on_mean, off_mean).
    """
    on_sum = None
    off_sum = None
    n_on = 0
    n_off = 0
    for i, frame in enumerate(iter_frames(tif_path)):
        if i >= len(magnet_state) or not frame_valid[i]:
            continue
        if on_sum is None:
            on_sum = np.zeros(frame.shape, dtype=np.float64)
            off_sum = np.zeros(frame.shape, dtype=np.float64)
        if magnet_state[i]:
            on_sum += frame
            n_on += 1
        else:
            off_sum += frame
            n_off += 1
    if on_sum is None or n_on == 0 or n_off == 0:
        return None, None
    return on_sum / n_on, off_sum / n_off


# ------------------------------------------------------------------- outputs

def tile_extent_um(grid, tile_px, um_per_px):
    """Extent (um) covered by the tile grid."""
    x_min = grid["x_starts"][0] * um_per_px
    x_max = (grid["x_starts"][-1] + tile_px) * um_per_px
    y_min = grid["y_starts"][0] * um_per_px
    y_max = (grid["y_starts"][-1] + tile_px) * um_per_px
    return [x_min, x_max, y_max, y_min]


def full_extent_um(shape, um_per_px):
    """Extent (um) of the whole image; used so every image and
    map is displayed at exactly the same size and scale."""
    height, width = shape
    return [0, width * um_per_px, height * um_per_px, 0]


def upsample_tile_map(tile_map, grid, tile_px, shape):
    """
    Paint a per-tile map onto the full image pixel grid: every
    pixel gets the value of the tile covering it (averaged where
    overlapping tiles cover a pixel). Pixels outside the tile
    grid stay NaN. This makes the mapping align pixel-for-pixel
    with the original image at the same displayed size; it does
    not add information beyond the tile values.
    """
    height, width = shape
    total = np.zeros((height, width))
    count = np.zeros((height, width))
    for ty, y0 in enumerate(grid["y_starts"]):
        y1 = min(y0 + tile_px, height)
        for tx, x0 in enumerate(grid["x_starts"]):
            x1 = min(x0 + tile_px, width)
            value = tile_map[ty, tx]
            if np.isfinite(value):
                total[y0:y1, x0:x1] += value
                count[y0:y1, x0:x1] += 1
    return np.where(count > 0, total / np.where(count > 0, count, 1), np.nan)


def make_display_maps(results, grid, tile_px, shape):
    """Full-resolution display versions of every per-tile map."""
    display = {}
    for key, value in results.items():
        if isinstance(value, np.ndarray) and value.shape == (grid["n_y"],
                                                              grid["n_x"]):
            display[key] = upsample_tile_map(value, grid, tile_px, shape)
        else:
            display[key] = value
    return display


def show_map(ax, data, extent, title, cmap="viridis", vmin=None, vmax=None,
             colorbar_label=""):
    img = ax.imshow(data, cmap=cmap, origin="upper", extent=extent,
                    vmin=vmin, vmax=vmax, interpolation="nearest",
                    aspect="equal")
    ax.set_title(title, fontsize=10)
    ax.set_xlabel("x (um)")
    ax.set_ylabel("y (um)")
    cbar = ax.figure.colorbar(img, ax=ax, shrink=0.85)
    cbar.set_label(colorbar_label, fontsize=8)
    return img


def draw_tile_grid(ax, grid, tile_px, um_per_px):
    """Tile grid lines on an image shown with the um extent."""
    x_lines = list(grid["x_starts"]) + [grid["x_starts"][-1] + tile_px]
    y_lines = list(grid["y_starts"]) + [grid["y_starts"][-1] + tile_px]
    alpha = 0.5 if len(x_lines) <= 60 else 0.2
    for x_px in x_lines:
        ax.axvline(x_px * um_per_px, color="0.7", lw=0.3, alpha=alpha)
    for y_px in y_lines:
        ax.axhline(y_px * um_per_px, color="0.7", lw=0.3, alpha=alpha)


def save_mean_image(stem_path, mean_image, grid, tile_px, um_per_px):
    """Original image (mean projection) with the tile grid on it."""
    height, width = mean_image.shape
    extent = [0, width * um_per_px, height * um_per_px, 0]
    fig, ax = plt.subplots(figsize=(10, 7.5))
    img = ax.imshow(mean_image, cmap="gray", origin="upper",
                    extent=extent, interpolation="nearest", aspect="equal")
    draw_tile_grid(ax, grid, tile_px, um_per_px)
    ax.set_title(f"Original image (mean projection) with "
                 f"{TILE_UM:g} um tile grid")
    ax.set_xlabel("x (um)")
    ax.set_ylabel("y (um)")
    fig.colorbar(img, ax=ax, shrink=0.85, label="Mean intensity (counts)")
    fig.tight_layout()
    fig.savefig(f"{stem_path}_mean_image.png", dpi=FIGURE_DPI)


def symmetric_limit(data, percentile=99):
    """Symmetric +/- display limit for diverging (signed) maps."""
    if not np.isfinite(data).any():
        return None
    limit = np.nanpercentile(np.abs(data), percentile)
    return float(limit) if limit > 0 else None


def save_raw_onoff_map(stem_path, results, extent):
    """Tile raw on/off means and on-minus-off maps."""
    fig, axes = plt.subplots(2, 3, figsize=(17, 10))
    diff_limit = symmetric_limit(results["raw_diff_counts"])
    pct_limit = symmetric_limit(results["raw_diff_percent"])
    step_limit = symmetric_limit(results["raw_step_percent"])
    panels = [
        ("raw_on_mean", "Raw mean, magnet ON", "gray", None, None, "counts"),
        ("raw_off_mean", "Raw mean, magnet OFF", "gray", None, None, "counts"),
        ("raw_diff_counts", "Raw ON - OFF", "RdBu_r",
         -diff_limit if diff_limit else None, diff_limit, "counts"),
        ("raw_diff_percent", "Raw ON - OFF (% of OFF)", "RdBu_r",
         -pct_limit if pct_limit else None, pct_limit, "%"),
        ("raw_step_counts", "Bleach-adjusted raw step", "RdBu_r",
         -symmetric_limit(results["raw_step_counts"])
         if symmetric_limit(results["raw_step_counts"]) else None,
         symmetric_limit(results["raw_step_counts"]), "counts"),
        ("raw_step_percent", "Bleach-adjusted raw step (%)", "RdBu_r",
         -step_limit if step_limit else None, step_limit, "%"),
    ]
    for ax, (key, title, cmap, vmin, vmax, label) in zip(axes.flat, panels):
        data = results[key]
        if vmax is None and vmin is None and np.isfinite(data).any():
            vmax = np.nanpercentile(data, 99)
        show_map(ax, data, extent, title, cmap=cmap, vmin=vmin, vmax=vmax,
                 colorbar_label=label)
    fig.suptitle("Raw magnet ON minus OFF per tile (counts and %)")
    fig.tight_layout()
    fig.savefig(f"{stem_path}_tile_raw_onoff_map.png", dpi=FIGURE_DPI)


def save_raw_onoff_image(stem_path, on_mean, off_mean, um_per_px):
    """Full-resolution mean-on / mean-off / on-off images."""
    height, width = on_mean.shape
    extent = [0, width * um_per_px, height * um_per_px, 0]
    diff = on_mean - off_mean
    with np.errstate(divide="ignore", invalid="ignore"):
        diff_percent = np.where(off_mean > 0,
                                100.0 * diff / np.where(off_mean > 0,
                                                        off_mean, 1),
                                np.nan)
    fig, axes = plt.subplots(2, 2, figsize=(14, 11))
    panels = [
        (on_mean, "Mean image, magnet ON", "gray", None, None, "counts"),
        (off_mean, "Mean image, magnet OFF", "gray", None, None, "counts"),
        (diff, "ON - OFF", "RdBu_r", None, None, "counts"),
        (diff_percent, "ON - OFF (% of OFF)", "RdBu_r", None, None, "%"),
    ]
    for ax, (data, title, cmap, vmin, vmax, label) in zip(axes.flat, panels):
        if cmap == "RdBu_r":
            limit = symmetric_limit(data, percentile=99.5)
            vmin, vmax = (-limit, limit) if limit else (None, None)
        elif np.isfinite(data).any():
            vmax = np.nanpercentile(data, 99.5)
        show_map(ax, data, extent, title, cmap=cmap, vmin=vmin, vmax=vmax,
                 colorbar_label=label)
    fig.suptitle("Raw magnet ON minus OFF (full-resolution images)")
    fig.tight_layout()
    fig.savefig(f"{stem_path}_raw_onoff_image.png", dpi=FIGURE_DPI)


def draw_merged(ax, mean_image, amp_map_full, extent, um_per_px,
                grid=None, tile_px=None):
    """
    Merged view: DFT amplitude mapping overlaid on the original
    image. Overlay opacity grows with amplitude, so strong tiles
    are opaque and weak tiles let the original show through.
    Returns the overlay image (for its colorbar).
    """
    gray_vmax = np.nanpercentile(mean_image, 99.5)
    ax.imshow(mean_image, cmap="gray", origin="upper", extent=extent,
              vmin=0, vmax=gray_vmax, interpolation="nearest",
              aspect="equal")
    vmax = np.nanpercentile(amp_map_full, 99) \
        if np.isfinite(amp_map_full).any() else None
    if vmax:
        alpha = np.clip(np.nan_to_num(amp_map_full) / vmax, 0, 1) ** 0.5
        alpha = alpha * MERGED_MAP_ALPHA
        alpha = np.where(np.isfinite(amp_map_full), alpha, 0.0)
    else:
        alpha = MERGED_MAP_ALPHA
    overlay = ax.imshow(amp_map_full, cmap="viridis", origin="upper",
                        extent=extent, vmin=0, vmax=vmax,
                        interpolation="nearest", aspect="equal",
                        alpha=alpha)
    if grid is not None and tile_px is not None:
        draw_tile_grid(ax, grid, tile_px, um_per_px)
    return overlay


def save_trio_figure(stem_path, mean_image, amp_map_full, grid,
                     tile_px, um_per_px):
    """
    Original image, DFT amplitude mapping, and merged overlay in
    three same-size panels at the full-image scale.
    """
    extent = full_extent_um(mean_image.shape, um_per_px)
    fig, axes = plt.subplots(1, 3, figsize=(24, 8))
    gray_vmax = np.nanpercentile(mean_image, 99.5)
    img0 = axes[0].imshow(mean_image, cmap="gray", origin="upper",
                          extent=extent, vmin=0, vmax=gray_vmax,
                          interpolation="nearest", aspect="equal")
    draw_tile_grid(axes[0], grid, tile_px, um_per_px)
    axes[0].set_title("Original image (mean projection)", fontsize=12)
    axes[0].set_xlabel("x (um)")
    axes[0].set_ylabel("y (um)")
    fig.colorbar(img0, ax=axes[0], shrink=0.85, label="counts")

    vmax = np.nanpercentile(amp_map_full, 99) \
        if np.isfinite(amp_map_full).any() else None
    show_map(axes[1], amp_map_full, extent,
             f"Mapping: DFT amplitude of deltaF at {TARGET_FREQUENCY_HZ} Hz",
             vmin=0, vmax=vmax, colorbar_label="Amplitude (counts)")

    overlay = draw_merged(axes[2], mean_image, amp_map_full, extent,
                          um_per_px)
    axes[2].set_title("Merged: mapping on original", fontsize=12)
    axes[2].set_xlabel("x (um)")
    axes[2].set_ylabel("y (um)")
    fig.colorbar(overlay, ax=axes[2], shrink=0.85,
                 label="Amplitude (counts)")
    fig.suptitle(f"Original / mapping / merged "
                 f"({TILE_UM:g} um tiles, same scale)")
    fig.tight_layout()
    fig.savefig(f"{stem_path}_original_mapping_merged.png", dpi=FIGURE_DPI)


def save_amplitude_map(stem_path, amp_map, extent):
    fig, ax = plt.subplots(figsize=(12, 9))
    vmax = np.nanpercentile(amp_map, 99) if np.isfinite(amp_map).any() else None
    show_map(ax, amp_map, extent,
             f"DFT amplitude of deltaF at {TARGET_FREQUENCY_HZ} Hz per "
             f"{TILE_UM:g} um tile (counts)",
             vmin=0, vmax=vmax, colorbar_label="Amplitude (counts)")
    fig.tight_layout()
    fig.savefig(f"{stem_path}_tile_amplitude_map.png", dpi=FIGURE_DPI)


def save_maps_panel(stem_path, maps, extent, mean_image, grid,
                    tile_px, um_per_px):
    fig, axes = plt.subplots(3, 4, figsize=(22, 15))
    # Original image first, full resolution with the tile grid.
    ax_img = axes.flat[0]
    height, width = mean_image.shape
    img = ax_img.imshow(mean_image, cmap="gray", origin="upper",
                        extent=[0, width * um_per_px,
                                height * um_per_px, 0],
                        interpolation="nearest", aspect="equal")
    draw_tile_grid(ax_img, grid, tile_px, um_per_px)
    ax_img.set_title("Original image (mean projection)", fontsize=10)
    ax_img.set_xlabel("x (um)")
    ax_img.set_ylabel("y (um)")
    fig.colorbar(img, ax=ax_img, shrink=0.85, label="counts")
    panels = [
        ("mean_intensity", "Tile mean intensity", "gray", None, None, "counts"),
        ("raw_diff_counts", "Raw ON - OFF", "RdBu_r", "sym", "sym", "counts"),
        ("raw_diff_percent", "Raw ON - OFF (% of OFF)", "RdBu_r",
         "sym", "sym", "%"),
        ("raw_step_percent", "Bleach-adjusted raw step (%)", "RdBu_r",
         "sym", "sym", "%"),
        ("dft_amp_gated", f"DFT amplitude at 0.05 Hz",
         "viridis", 0, None, "counts"),
        ("lsq_amp", f"LSQ amplitude at {TARGET_FREQUENCY_HZ} Hz",
         "viridis", 0, None, "counts"),
        ("lsq_phase", "LSQ phase", "hsv", -180, 180, "degrees"),
        ("snr", "SNR (DFT amp / noise floor)", "magma", 0, None, "x"),
        ("peak_freq", "Exact peak frequency", "viridis", 0, DFT_ZOOM_MAX_HZ, "Hz"),
        ("peak_amp", "Exact peak amplitude", "viridis", 0, None, "counts"),
        ("scatter", "deltaF scatter", "magma", 0, None, "counts"),
    ]
    for ax, (key, title, cmap, vmin, vmax, label) in zip(axes.flat[1:], panels):
        data = maps[key]
        if vmin == "sym":
            limit = symmetric_limit(data)
            vmin, vmax = (-limit, limit) if limit else (None, None)
        elif vmax is None and np.isfinite(data).any():
            vmax = np.nanpercentile(data, 99)
        show_map(ax, data, extent, title, cmap=cmap, vmin=vmin, vmax=vmax,
                 colorbar_label=label)
    fig.suptitle(f"Tile MFE maps ({TILE_UM:g} um tiles)")
    fig.tight_layout()
    fig.savefig(f"{stem_path}_tile_maps.png", dpi=FIGURE_DPI)


def save_tile_csv(stem_path, grid, tile_px, um_per_px, results):
    n_x, n_y = grid["n_x"], grid["n_y"]
    with open(f"{stem_path}_tile_mfe.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tile_x", "tile_y", "x_center_um", "y_center_um",
                    "mean_intensity", "n_on", "n_off",
                    "raw_on_mean_counts", "raw_off_mean_counts",
                    "raw_diff_counts", "raw_diff_se_counts",
                    "raw_diff_percent_off",
                    "raw_step_adj_counts", "raw_step_adj_se_counts",
                    "raw_step_adj_percent",
                    "dft_amp_target_counts", "dft_amp_gated_counts", "dominant_match",
                    "peak_freq_hz", "peak_amp_counts",
                    "lsq_amp_counts", "lsq_se_counts", "lsq_phase_deg",
                    "square_step_counts", "snr", "scatter_counts"])
        for ty in range(n_y):
            for tx in range(n_x):
                j = ty * n_x + tx
                w.writerow([
                    tx, ty,
                    f"{(grid['x_starts'][tx] + tile_px / 2) * um_per_px:.2f}",
                    f"{(grid['y_starts'][ty] + tile_px / 2) * um_per_px:.2f}",
                    f"{results['mean_intensity'].flat[j]:.3f}",
                    f"{results['n_on'].flat[j]:.0f}",
                    f"{results['n_off'].flat[j]:.0f}",
                    f"{results['raw_on_mean'].flat[j]:.3f}",
                    f"{results['raw_off_mean'].flat[j]:.3f}",
                    f"{results['raw_diff_counts'].flat[j]:.4f}",
                    f"{results['raw_diff_se_counts'].flat[j]:.4f}",
                    f"{results['raw_diff_percent'].flat[j]:.4f}",
                    f"{results['raw_step_counts'].flat[j]:.4f}",
                    f"{results['raw_step_se_counts'].flat[j]:.4f}",
                    f"{results['raw_step_percent'].flat[j]:.4f}",
                    f"{results['dft_amp'].flat[j]:.4f}",
                    f"{results['dft_amp_gated'].flat[j]:.4f}",
                    f"{results['dominant_match'].flat[j]:.0f}",
                    f"{results['peak_freq'].flat[j]:.5f}",
                    f"{results['peak_amp'].flat[j]:.4f}",
                    f"{results['lsq_amp'].flat[j]:.4f}",
                    f"{results['lsq_se'].flat[j]:.4f}",
                    f"{results['lsq_phase'].flat[j]:.1f}",
                    f"{results['square_step'].flat[j]:.4f}",
                    f"{results['snr'].flat[j]:.3f}",
                    f"{results['scatter'].flat[j]:.4f}",
                ])


# ------------------------------------------------------------------- tile inspector

def tile_from_click(x_um, y_um, grid, tile_px, um_per_px):
    """
    Tile indices (tx, ty) for a click at (x_um, y_um): the tile
    whose center is nearest the click, or None outside the grid.
    Works for overlapping tiles (stride < tile size) too.
    """
    x_px = x_um / um_per_px
    y_px = y_um / um_per_px
    x_centers = grid["x_starts"] + tile_px / 2
    y_centers = grid["y_starts"] + tile_px / 2
    if not (grid["x_starts"][0] <= x_px < grid["x_starts"][-1] + tile_px
            and grid["y_starts"][0] <= y_px < grid["y_starts"][-1] + tile_px):
        return None
    tx = int(np.argmin(np.abs(x_centers - x_px)))
    ty = int(np.argmin(np.abs(y_centers - y_px)))
    return tx, ty


def shade_magnet_on(ax, x, magnet_state):
    """Shade magnet-on intervals on a time axis."""
    if magnet_state is None or len(x) == 0:
        return
    dt = float(np.median(np.diff(x))) if len(x) > 1 else 1.0
    start = None
    labeled = False
    for i, on in enumerate(magnet_state):
        if on and start is None:
            start = x[i] - dt / 2
        if start is not None and (not on or i == len(x) - 1):
            end = x[i] + dt / 2 if on and i == len(x) - 1 else x[i] - dt / 2
            ax.axvspan(start, end, color="orange", alpha=0.12,
                       label="magnet on" if not labeled else None)
            labeled = True
            start = None


def make_tile_inspector(stem_path, x, series, normalized, fit_mask,
                        freqs, amplitude, results, grid, tile_px,
                        um_per_px, extent, mean_image,
                        magnet_state=None, magnet_source=""):
    """
    Interactive figure: original image and amplitude map (both
    clickable) plus per-tile MFE/DFT detail panels. Returns
    (figure, show_tile) where show_tile(tx, ty) updates the
    detail panels.
    """
    # Free "s" from matplotlib's default Save Figure dialog
    # binding so it only saves the tile detail (Ctrl+S still
    # opens the dialog).
    if "s" in plt.rcParams["keymap.save"]:
        plt.rcParams["keymap.save"].remove("s")
    n_x, n_y = grid["n_x"], grid["n_y"]
    tile_um = tile_px * um_per_px
    with np.errstate(divide="ignore", invalid="ignore"):
        fit_all = np.where(normalized != 0, series / normalized, np.nan)

    # Top row: original / mapping / merged at the same big size.
    # Bottom row: raw trace, deltaF (counts), DFT spectrum of
    # deltaF. A 12-column grid lets the three images and the
    # three detail panels span 4 columns each.
    fig = plt.figure(figsize=(22, 12.5))
    gs = fig.add_gridspec(2, 12, height_ratios=[1.15, 1.0])
    ax_img = fig.add_subplot(gs[0, 0:4])
    ax_map = fig.add_subplot(gs[0, 4:8])
    ax_merged = fig.add_subplot(gs[0, 8:12])
    ax_raw = fig.add_subplot(gs[1, 0:4])
    ax_delta_f = fig.add_subplot(gs[1, 4:8])
    ax_dft = fig.add_subplot(gs[1, 8:12])

    full_extent = full_extent_um(mean_image.shape, um_per_px)
    gray_vmax = np.nanpercentile(mean_image, 99.5)
    img0 = ax_img.imshow(mean_image, cmap="gray", origin="upper",
                         extent=full_extent, vmin=0, vmax=gray_vmax,
                         interpolation="nearest", aspect="equal")
    draw_tile_grid(ax_img, grid, tile_px, um_per_px)
    ax_img.set_title("Original image (mean projection)\n"
                     "click a tile to inspect it", fontsize=11)
    ax_img.set_xlabel("x (um)")
    ax_img.set_ylabel("y (um)")
    fig.colorbar(img0, ax=ax_img, shrink=0.85, label="counts")
    highlight_img = Rectangle((0, 0), tile_um, tile_um, fill=False,
                              edgecolor="red", lw=2)
    ax_img.add_patch(highlight_img)

    amp_map_full = upsample_tile_map(results["dft_amp_gated"], grid, tile_px,
                                     mean_image.shape)
    vmax = np.nanpercentile(amp_map_full, 99) \
        if np.isfinite(amp_map_full).any() else None
    img = ax_map.imshow(amp_map_full, cmap="viridis", origin="upper",
                        extent=full_extent, vmin=0, vmax=vmax,
                        interpolation="nearest", aspect="equal")
    ax_map.set_title(f"Mapping: DFT amplitude of deltaF at {TARGET_FREQUENCY_HZ} Hz\n"
                     f"click a tile to inspect it", fontsize=11)
    ax_map.set_xlabel("x (um)")
    ax_map.set_ylabel("y (um)")
    fig.colorbar(img, ax=ax_map, shrink=0.85, label="Amplitude (counts)")
    highlight = Rectangle((0, 0), tile_um, tile_um, fill=False,
                          edgecolor="red", lw=2)
    ax_map.add_patch(highlight)

    overlay = draw_merged(ax_merged, mean_image, amp_map_full,
                          full_extent, um_per_px)
    ax_merged.set_title("Merged: mapping on original\n"
                        "click a tile to inspect it", fontsize=11)
    ax_merged.set_xlabel("x (um)")
    ax_merged.set_ylabel("y (um)")
    fig.colorbar(overlay, ax=ax_merged, shrink=0.85,
                 label="Amplitude (counts)")
    highlight_merged = Rectangle((0, 0), tile_um, tile_um, fill=False,
                                 edgecolor="red", lw=2)
    ax_merged.add_patch(highlight_merged)
    # Fixed detail-panel axis limits, computed once from all
    # tiles so clicking different tiles does not rescale axes.
    fixed_ylim = {}
    if FIXED_DETAIL_AXES:
        def _lim(values, pad_frac=0.1, min_pad=0.0):
            # Robust fixed limits (0.5-99.5 percentile of all
            # tiles): one extreme tile must not set the scale
            # for every tile (a single 12-count drift spectrum
            # otherwise crushes all other spectra to flat).
            lo, hi = np.nanpercentile(values, [0.5, 99.5])
            pad = max(pad_frac * (hi - lo), min_pad)
            return (lo - pad, hi + pad)
        # Raw panel: top fixed at the highest intensity in the
        # whole stack (all frames, so even an excluded startup
        # frame cannot clip at either edge).
        raw_lo = float(np.nanmin(series))
        raw_hi = float(np.nanmax(series))
        raw_pad = 0.02 * (raw_hi - raw_lo)
        fixed_ylim["raw"] = (raw_lo - raw_pad, raw_hi + raw_pad)
        fixed_ylim["delta_f"] = _lim((series - fit_all)[fit_mask],
                                     min_pad=0.5)
        # Scale band excludes <0.02 Hz: a low-frequency drift
        # peak there (e.g. 12 counts at 0.005 Hz) must not set
        # the spectrum scale for every tile.
        zoom = (freqs >= 0.02) & (freqs <= DFT_ZOOM_MAX_HZ)
        if not zoom.any():
            zoom = freqs <= DFT_ZOOM_MAX_HZ
        tile_zoom_max = np.nanmax(amplitude[zoom, :], axis=0)
        fixed_ylim["dft"] = (0.0, float(
            np.nanpercentile(tile_zoom_max, 99.5)) * 1.05)
        print("Fixed detail axes (same for every tile): "
              f"raw {fixed_ylim['raw'][0]:.1f}..{fixed_ylim['raw'][1]:.1f} "
              f"counts, deltaF {fixed_ylim['delta_f'][0]:.2f}.."
              f"{fixed_ylim['delta_f'][1]:.2f} counts, "
              f"DFT 0..{fixed_ylim['dft'][1]:.2f} counts")
    state = {"tile": None}

    def show_tile(tx, ty):
        state["tile"] = (tx, ty)
        xy = (grid["x_starts"][tx] * um_per_px,
              grid["y_starts"][ty] * um_per_px)
        highlight.set_xy(xy)
        highlight_img.set_xy(xy)
        highlight_merged.set_xy(xy)
        y_raw = series[:, ty, tx]
        y_fit = fit_all[:, ty, tx]
        mask = fit_mask[:, ty, tx]
        j = ty * n_x + tx

        ax_raw.clear()
        shade_magnet_on(ax_raw, x, magnet_state)
        ax_raw.plot(x, y_raw, "o-", ms=3, lw=0.8, color="C0",
                    label="tile mean (raw)")
        ax_raw.plot(x, y_fit, "-", lw=1.2, color="C3",
                    label="bleaching fit")
        if magnet_state is not None:
            ax_raw.axhline(results["raw_on_mean"][ty, tx], color="C1",
                           ls="--", lw=1.2,
                           label=f"raw ON mean "
                                 f"{results['raw_on_mean'][ty, tx]:.1f}")
            ax_raw.axhline(results["raw_off_mean"][ty, tx], color="0.35",
                           ls=":", lw=1.2,
                           label=f"raw OFF mean "
                                 f"{results['raw_off_mean'][ty, tx]:.1f}")
        ax_raw.plot(x[~mask], y_raw[~mask], "x", ms=7, color="C3",
                    label="excluded")
        ax_raw.set_xlabel("Time (s)")
        ax_raw.set_ylabel("Mean intensity (counts)")
        ax_raw.set_title(
            f"Tile ({tx}, {ty})  x {grid['x_starts'][tx] * um_per_px:.0f}-"
            f"{(grid['x_starts'][tx] + tile_px) * um_per_px:.0f} um, "
            f"y {grid['y_starts'][ty] * um_per_px:.0f}-"
            f"{(grid['y_starts'][ty] + tile_px) * um_per_px:.0f} um")
        ax_raw.set_xlim(x[0], x[-1])
        if FIXED_DETAIL_AXES:
            ax_raw.set_ylim(*fixed_ylim["raw"])
        ax_raw.grid(alpha=0.3)
        ax_raw.legend(fontsize=8)

        # deltaF in counts: raw fluorescence minus the bleaching
        # fit baseline. The DFT below is taken on this deltaF.
        ax_delta_f.clear()
        shade_magnet_on(ax_delta_f, x, magnet_state)
        delta_f = y_raw - y_fit
        ax_delta_f.plot(x, delta_f, "o-", ms=3, lw=0.8, color="C4",
                        label="deltaF = F - fit")
        ax_delta_f.plot(x[~mask], delta_f[~mask], "x", ms=7,
                        color="C3", label="excluded")
        ax_delta_f.axhline(0.0, color="k", lw=1)
        delta_f_title = "deltaF (counts)"
        if magnet_state is not None:
            on_used = mask & magnet_state
            off_used = mask & (~magnet_state)
            if on_used.any() and off_used.any():
                delta_f_on = float(np.nanmean(delta_f[on_used]))
                delta_f_off = float(np.nanmean(delta_f[off_used]))
                ax_delta_f.axhline(delta_f_on, color="C1", ls="--",
                                   lw=1.2,
                                   label=f"ON mean {delta_f_on:.2f}")
                ax_delta_f.axhline(delta_f_off, color="0.35", ls=":",
                                   lw=1.2,
                                   label=f"OFF mean {delta_f_off:.2f}")
                delta_f_title = (f"deltaF (counts), ON-OFF "
                                 f"{delta_f_on - delta_f_off:.2f}")
        ax_delta_f.set_xlim(x[0], x[-1])
        if FIXED_DETAIL_AXES:
            ax_delta_f.set_ylim(*fixed_ylim["delta_f"])
        else:
            used_delta_f = delta_f[mask]
            if len(used_delta_f):
                lo, hi = np.nanpercentile(used_delta_f, [0.5, 99.5])
                pad = max(0.2 * (hi - lo), 0.5)
                ax_delta_f.set_ylim(lo - pad, hi + pad)
        ax_delta_f.set_xlabel("Time (s)")
        ax_delta_f.set_ylabel("deltaF (counts)")
        ax_delta_f.set_title(delta_f_title)
        ax_delta_f.grid(alpha=0.3)
        ax_delta_f.legend(fontsize=8)

        ax_dft.clear()
        spec = amplitude[:, j]
        ax_dft.plot(freqs, spec, "-", lw=1.0, color="C0")
        ax_dft.fill_between(freqs, spec, color="C0", alpha=0.15)
        peak_f = results["peak_freq"][ty, tx]
        peak_a = results["peak_amp"][ty, tx]
        ax_dft.plot([peak_f], [peak_a], "o", color="C3", ms=6,
                    label=f"peak {peak_f:.4f} Hz, {peak_a:.3f} counts")
        ax_dft.plot([TARGET_FREQUENCY_HZ], [results["lsq_amp"][ty, tx]],
                    "s", color="C2", ms=6,
                    label=f"LSQ {results['lsq_amp'][ty, tx]:.3f} "
                          f"+/- {results['lsq_se'][ty, tx]:.3f} counts")
        ax_dft.axvline(TARGET_FREQUENCY_HZ, color="0.4", ls="--", lw=1.0)
        ax_dft.set_xlim(0, DFT_ZOOM_MAX_HZ)
        if FIXED_DETAIL_AXES:
            ax_dft.set_ylim(*fixed_ylim["dft"])
        ax_dft.set_xlabel("Frequency (Hz)")
        ax_dft.set_ylabel("Amplitude (counts)")
        ax_dft.set_title("DFT spectrum of deltaF (zoom)", fontsize=10)
        ax_dft.grid(alpha=0.3)
        ax_dft.legend(fontsize=7)

        clipped = [int(i) for i in np.where(~mask)[0]]
        raw_text = ""
        if magnet_state is not None:
            if "timing fallback" in magnet_source:
                magnet_text = ("; magnet: TIMING FALLBACK "
                               "(verify MAGNET_PHASE_OFFSET_S)")
            else:
                magnet_text = "; magnet: AIN1 file"
            raw_text = (
                f"\nRaw ON-OFF {results['raw_diff_counts'][ty, tx]:.2f} "
                f"+/- {results['raw_diff_se_counts'][ty, tx]:.2f} counts "
                f"({results['raw_diff_percent'][ty, tx]:.3f}% of OFF; "
                f"n_on {results['n_on'][ty, tx]:.0f}, "
                f"n_off {results['n_off'][ty, tx]:.0f}); "
                f"bleach-adjusted raw step "
                f"{results['raw_step_counts'][ty, tx]:.2f} "
                f"+/- {results['raw_step_se_counts'][ty, tx]:.2f} counts "
                f"({results['raw_step_percent'][ty, tx]:.3f}%)"
                f"{magnet_text}")
        # No summary text on the figure; the numbers print to the
        # console instead (and are in the CSV).
        gate_text = ("gate off: map shows the amplitude at "
                     f"{TARGET_FREQUENCY_HZ} Hz"
                     if not DOMINANT_FREQ_GATE else
                     "dominant frequency matches "
                     f"{TARGET_FREQUENCY_HZ} Hz: shown on map"
                     if results["dominant_match"][ty, tx]
                     else f"dominant frequency {peak_f:.4f} Hz != "
                          f"{TARGET_FREQUENCY_HZ} Hz: gated out (dark on map)")
        print(
            f"Tile ({tx}, {ty}): DFT amp of deltaF at {TARGET_FREQUENCY_HZ} Hz "
            f"{results['dft_amp'][ty, tx]:.3f} counts, exact peak "
            f"{peak_a:.3f} counts at {peak_f:.4f} Hz, LSQ "
            f"{results['lsq_amp'][ty, tx]:.3f} +/- "
            f"{results['lsq_se'][ty, tx]:.3f} counts (phase "
            f"{results['lsq_phase'][ty, tx]:.0f} deg, step "
            f"{results['square_step'][ty, tx]:.3f} counts), SNR "
            f"{results['snr'][ty, tx]:.1f}, deltaF scatter "
            f"{results['scatter'][ty, tx]:.3f} counts, excluded {clipped}"
            f"{raw_text}\nDominant-frequency gate: {gate_text}")
        fig.tight_layout()
        fig.canvas.draw_idle()

    def on_click(event):
        # While the toolbar is in pan/zoom mode a click is a
        # view operation, not a tile selection.
        toolbar = getattr(event.canvas, "toolbar", None)
        if toolbar is not None and getattr(toolbar, "mode", None):
            return
        if event.inaxes not in (ax_map, ax_img, ax_merged) \
                or event.xdata is None:
            return
        tile = tile_from_click(event.xdata, event.ydata, grid,
                               tile_px, um_per_px)
        if tile is not None:
            show_tile(*tile)

    def on_key(event):
        if event.key == "s" and state["tile"] is not None:
            tx, ty = state["tile"]
            path = f"{stem_path}_tile_{tx}_{ty}_detail.png"
            fig.savefig(path, dpi=FIGURE_DPI)
            print(f"Saved tile detail: {path}")

    fig.canvas.mpl_connect("button_press_event", on_click)
    fig.canvas.mpl_connect("key_press_event", on_key)
    return fig, show_tile


# ------------------------------------------------------------------- analysis

def analyze_tiff(tif_path, ain1_arg="", *, um_per_px_override=None,
                 save_outputs=True, show_plot=SHOW_PLOT,
                 allow_desktop_magnet_input=True):
    """Run the full tile analysis and optionally save/show desktop outputs."""
    print(f"TIFF: {tif_path}")
    if ain1_arg:
        print(f"AIN1: {ain1_arg}")

    # Tile size from the calibration: image width is needed first,
    # so peek at the first frame's shape via a one-frame read.
    first_shape = None
    for frame in iter_frames(tif_path):
        first_shape = frame.shape
        break
    if um_per_px_override is None:
        um_per_px = (UM_PER_PX * CALIBRATION_IMAGE_WIDTH_PX
                     / first_shape[1])
    else:
        um_per_px = float(um_per_px_override)
        if not np.isfinite(um_per_px) or um_per_px <= 0:
            raise ValueError("um_per_px_override must be a positive number")
    tile_px = max(1, int(round(TILE_UM / um_per_px)))
    print(f"Frame size {first_shape[1]} x {first_shape[0]} px; "
          f"scale {um_per_px:.3f} um/px "
          + ("(manual override)"
             if um_per_px_override is not None else
             f"(calibration {UM_PER_PX} um/px at "
             f"{CALIBRATION_IMAGE_WIDTH_PX} px wide, "
             f"{CALIBRATION_MAGNIFICATION}x objective; a different "
             f"magnification needs its own calibration)"))
    print(f"Tile: {TILE_UM:g} um -> {tile_px} px "
          f"(actual {tile_px * um_per_px:.2f} um)")
    stride_um = TILE_UM if TILE_STRIDE_UM is None else TILE_STRIDE_UM
    stride_px = max(1, int(round(stride_um / um_per_px)))
    print(f"Tile stride: {stride_um:g} um -> {stride_px} px "
          f"(actual {stride_px * um_per_px:.2f} um"
          f"{'; overlapping tiles' if stride_px < tile_px else ''})")

    series, grid, mean_image = tile_time_series(tif_path, tile_px, stride_px)
    n_frames, n_y, n_x = series.shape
    print(f"Frames: {n_frames}; tiles: {n_x} x {n_y} = {n_x * n_y}")
    x = np.arange(n_frames) * FRAME_INTERVAL_S

    base_mask = np.ones(n_frames, dtype=bool)
    for i in EXCLUDE_FRAMES + EXCLUDE_TRANSIENT_FRAMES:
        if 0 <= i < n_frames:
            base_mask[i] = False

    normalized, fit_mask, bleach_taus = normalize_tiles(x, series, base_mask)
    mean_intensity = np.where(fit_mask, series, np.nan)
    mean_intensity = np.nanmean(mean_intensity, axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        fit_all = np.where(normalized != 0, series / normalized, np.nan)
    delta_f_all = series - fit_all
    scatter = np.nanstd(np.where(fit_mask, delta_f_all, np.nan),
                        axis=0, ddof=1)

    magnet_state, magnet_valid, magnet_source = get_magnet_state(
        n_frames, x, ain1_arg,
        use_configured_path=allow_desktop_magnet_input,
        ask_for_file=allow_desktop_magnet_input)
    raw_results = None
    if magnet_state is not None:
        print(f"Magnet state: {magnet_source}")
        if "timing fallback" in magnet_source:
            print("WARNING: timing fallback assumes frame 0 starts a "
                  "magnet-on block (MAGNET_PHASE_OFFSET_S = "
                  f"{MAGNET_PHASE_OFFSET_S:g} s). The magnet is not "
                  "synced to the camera start, so on real runs this "
                  "can mislabel up to half the frames and wash out "
                  "the raw ON-OFF. Use the AIN1 file, or set "
                  "MAGNET_PHASE_OFFSET_S from the AIN1 switch times "
                  "(negative if the run starts mid-block).")
        print(f"Magnet frames: {int(magnet_state.sum())} on, "
              f"{int((~magnet_state).sum())} off; "
              f"{int(magnet_valid.sum())} frames valid for raw on-off "
              f"before per-tile exclusions")
        raw_results = raw_onoff_tiles(x, series, fit_mask, magnet_state,
                                      magnet_valid, bleach_taus)

    delta, dt = prepare_delta_f(x, series, normalized, fit_mask)
    start = n_frames - delta.shape[0]
    delta_times = x[start:]
    print(f"DFT input: {delta.shape[0]} samples, dt = {dt:.4f} s, "
          f"zero-padded {FFT_PAD_FACTOR}x")

    freqs, amplitude = compute_dft_all(delta, dt)
    dft_amp = amplitude_at(freqs, amplitude, TARGET_FREQUENCY_HZ)
    peak_freq, peak_amp = exact_peaks(freqs, amplitude)
    # Dominant-frequency gate: the amplitude map must first check
    # that each tile's dominant frequency is the magnet frequency.
    # A tile whose largest peak sits elsewhere (e.g. low-frequency
    # drift at ~0.005 Hz) is not a 0.05 Hz response, so its map
    # amplitude is set to 0 (dark), however large its interpolated
    # 0.05 Hz amplitude is. The raw amplitude stays in the CSV.
    record_duration_s = delta.shape[0] * dt
    freq_tolerance = (DOMINANT_FREQ_TOLERANCE_HZ
                      if DOMINANT_FREQ_TOLERANCE_HZ is not None
                      else 1.0 / record_duration_s)
    dominant_match = np.abs(peak_freq - TARGET_FREQUENCY_HZ) <= freq_tolerance
    dft_amp_gated = np.where(dominant_match, dft_amp, 0.0) \
        if DOMINANT_FREQ_GATE else dft_amp.copy()
    print(f"Dominant-frequency gate: tolerance +/-{freq_tolerance:.4f} Hz "
          f"around {TARGET_FREQUENCY_HZ} Hz (record {record_duration_s:.0f} s); "
          f"{int(dominant_match.sum())} of {len(dominant_match)} tiles have "
          f"their dominant peak at the magnet frequency"
          + ("" if DOMINANT_FREQ_GATE else " (gate OFF: map ungated)"))
    floor = noise_floor(freqs, amplitude)
    snr = dft_amp / np.where(floor > 0, floor, np.nan)
    lsq_amp, lsq_se, lsq_phase, square_step = fit_known_frequency_all(
        delta_times, delta)

    def as_map(values):
        return values.reshape(n_y, n_x)

    if raw_results is None:
        nan_tiles = np.full(n_y * n_x, np.nan)
        raw_results = {key: nan_tiles for key in (
            "raw_on_mean", "raw_off_mean", "raw_diff_counts",
            "raw_diff_percent", "raw_diff_se_counts", "raw_step_counts",
            "raw_step_se_counts", "raw_step_percent", "n_on", "n_off")}

    results = {
        "mean_intensity": mean_intensity,
        "raw_on_mean": as_map(raw_results["raw_on_mean"]),
        "raw_off_mean": as_map(raw_results["raw_off_mean"]),
        "raw_diff_counts": as_map(raw_results["raw_diff_counts"]),
        "raw_diff_percent": as_map(raw_results["raw_diff_percent"]),
        "raw_diff_se_counts": as_map(raw_results["raw_diff_se_counts"]),
        "raw_step_counts": as_map(raw_results["raw_step_counts"]),
        "raw_step_se_counts": as_map(raw_results["raw_step_se_counts"]),
        "raw_step_percent": as_map(raw_results["raw_step_percent"]),
        "n_on": as_map(raw_results["n_on"]),
        "n_off": as_map(raw_results["n_off"]),
        "dft_amp": as_map(dft_amp),
        "dft_amp_gated": as_map(dft_amp_gated),
        "dominant_match": as_map(dominant_match.astype(float)),
        "freq_tolerance": freq_tolerance,
        "peak_freq": as_map(peak_freq),
        "peak_amp": as_map(peak_amp),
        "lsq_amp": as_map(lsq_amp),
        "lsq_se": as_map(lsq_se),
        "lsq_phase": as_map(lsq_phase),
        "square_step": as_map(square_step),
        "snr": as_map(snr),
        "scatter": scatter,
    }
    print(f"DFT amplitude of deltaF at {TARGET_FREQUENCY_HZ} Hz: median "
          f"{np.nanmedian(dft_amp):.3f} counts, 90th percentile "
          f"{np.nanpercentile(dft_amp, 90):.3f} counts, max "
          f"{np.nanmax(dft_amp):.3f} counts")
    print(f"Tiles with SNR > 3: {int((snr > 3).sum())} of {len(snr)}")
    if magnet_state is not None:
        print(f"Raw ON-OFF: median {np.nanmedian(raw_results['raw_diff_counts']):.2f} "
              f"counts ({np.nanmedian(raw_results['raw_diff_percent']):.3f}% of OFF); "
              f"bleach-adjusted raw step median "
              f"{np.nanmedian(raw_results['raw_step_percent']):.3f}%, "
              f"90th percentile {np.nanpercentile(raw_results['raw_step_percent'], 90):.3f}%")

    # Display maps are upsampled to the full image pixel grid and
    # shown at the full-image extent, so the original image, the
    # mapping, and the merged overlay are all the same size and
    # scale. The CSV keeps the per-tile values.
    extent = full_extent_um(mean_image.shape, um_per_px)
    out_dir = os.path.dirname(os.path.abspath(tif_path))
    stem = os.path.splitext(os.path.basename(tif_path))[0]
    stem_path = os.path.join(out_dir, stem + OUTPUT_SUFFIX)
    saved = []
    if save_outputs and SAVE_EXTRA_FIGURES:
        display_maps = make_display_maps(results, grid, tile_px,
                                         mean_image.shape)
        save_mean_image(stem_path, mean_image, grid, tile_px, um_per_px)
        save_trio_figure(stem_path, mean_image, display_maps["dft_amp_gated"],
                         grid, tile_px, um_per_px)
        save_amplitude_map(stem_path, display_maps["dft_amp_gated"], extent)
        saved += [f"{stem_path}_mean_image.png",
                  f"{stem_path}_original_mapping_merged.png",
                  f"{stem_path}_tile_amplitude_map.png"]
        if magnet_state is not None:
            save_raw_onoff_map(stem_path, display_maps, extent)
            saved.append(f"{stem_path}_tile_raw_onoff_map.png")
            frame_valid = base_mask & magnet_valid
            on_image, off_image = raw_onoff_images(tif_path, magnet_state,
                                                   frame_valid)
            if on_image is not None:
                save_raw_onoff_image(stem_path, on_image, off_image,
                                     um_per_px)
                saved.append(f"{stem_path}_raw_onoff_image.png")
        save_maps_panel(stem_path, display_maps, extent, mean_image, grid,
                        tile_px, um_per_px)
        saved.append(f"{stem_path}_tile_maps.png")
    if save_outputs and SAVE_CSV:
        save_tile_csv(stem_path, grid, tile_px, um_per_px, results)
        saved.append(f"{stem_path}_tile_mfe.csv")
    if save_outputs and (show_plot or SAVE_INSPECTOR_FIGURE):
        fig, show_tile = make_tile_inspector(
            stem_path, x, series, normalized, fit_mask, freqs,
            amplitude, results, grid, tile_px, um_per_px, extent,
            mean_image, magnet_state=magnet_state,
            magnet_source=magnet_source)
        gated = results["dft_amp_gated"]
        best = int(np.nanargmax(gated)) if np.nanmax(gated) > 0 \
            else int(np.nanargmax(results["dft_amp"]))
        show_tile(best % n_x, best // n_x)
        if SAVE_INSPECTOR_FIGURE:
            inspector_path = f"{stem_path}_tile_inspector.png"
            fig.savefig(inspector_path, dpi=FIGURE_DPI)
            saved.append(inspector_path)
    if saved:
        print("Saved:\n  " + "\n  ".join(saved))
    if save_outputs and show_plot:
        print("Tile inspector open: click a tile on the map to see "
              "its MFE and DFT analysis; press s to save the tile "
              "detail figure.")
        plt.show()
    plt.close("all")
    return {
        "x": x,
        "series": series,
        "normalized": normalized,
        "fit_mask": fit_mask,
        "freqs": freqs,
        "amplitude": amplitude,
        "results": results,
        "grid": grid,
        "tile_px": tile_px,
        "um_per_px": um_per_px,
        "extent": extent,
        "mean_image": mean_image,
        "magnet_state": magnet_state,
        "magnet_source": magnet_source,
        "fit_all": fit_all,
    }


# ------------------------------------------------------------------- main

def main():
    tif_path = sys.argv[1] if len(sys.argv) > 1 else pick_file(
        "Select the CCD TIFF stack")
    if not tif_path:
        print("No TIFF selected, stopping.")
        return
    ain1_arg = sys.argv[2] if len(sys.argv) > 2 else ""
    analyze_tiff(tif_path, ain1_arg)


if __name__ == "__main__":
    main()
