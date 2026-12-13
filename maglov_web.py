"""Local-only Plotly interface for the tile MFE analysis."""

import base64
import io
import json
import os
import shutil
import tempfile

import numpy as np
from flask import Flask, Response, render_template, request
from PIL import Image
from plotly.offline import get_plotlyjs
from plotly.utils import PlotlyJSONEncoder
from werkzeug.utils import secure_filename

import tile_mfe_map_dF_plotly_v2 as analysis
import tifffile


app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 ** 3


def _finite(data):
    return np.where(np.isfinite(data), data, None)


def _symmetric_limit(data, percentile=99):
    values = np.abs(np.asarray(data)[np.isfinite(data)])
    if values.size == 0:
        return None
    limit = float(np.percentile(values, percentile))
    return limit if limit > 0 else None


def _percentile_limit(data, percentile=99):
    values = np.asarray(data)[np.isfinite(data)]
    if values.size == 0:
        return None
    limit = float(np.percentile(values, percentile))
    return limit if limit > 0 else None


def _encode_movie_frames(tif_path, intensity_limit, max_dimension=480):
    frames = []
    with tifffile.TiffFile(tif_path) as tif:
        for page in tif.pages:
            frame = np.asarray(page.asarray(), dtype=np.float32)
            if frame.ndim == 3:
                frame = frame[:, :, :3].mean(axis=2)
            if frame.ndim != 2:
                raise ValueError(
                    f"Movie preview requires 2D TIFF frames; got {frame.shape}."
                )
            frame = np.nan_to_num(
                frame, copy=False, nan=0.0,
                posinf=intensity_limit, neginf=0.0,
            )
            frame = np.clip(frame * (255.0 / intensity_limit), 0, 255)
            image = Image.fromarray(frame.astype(np.uint8))
            image.thumbnail(
                (max_dimension, max_dimension), Image.Resampling.LANCZOS
            )
            encoded = io.BytesIO()
            image.save(encoded, format="JPEG", quality=78, optimize=True)
            frames.append(
                "data:image/jpeg;base64,"
                + base64.b64encode(encoded.getvalue()).decode("ascii")
            )
    if not frames:
        raise ValueError(f"No frames read from {tif_path}")
    return frames


def _movie_source_limit(tif_path, fallback_limit):
    intensity_limit = fallback_limit
    with tifffile.TiffFile(tif_path) as tif:
        for page in tif.pages:
            frame = np.asarray(page.asarray(), dtype=np.float32)
            if frame.ndim == 3:
                frame = frame[:, :, :3].mean(axis=2)
            if frame.ndim != 2:
                raise ValueError(
                    f"Movie preview requires 2D TIFF frames; got {frame.shape}."
                )
            values = frame[np.isfinite(frame)]
            if values.size:
                intensity_limit = max(
                    intensity_limit, float(np.percentile(values, 99.9))
                )
    return max(intensity_limit, 1.0)


def _base_layout(title, x_title, y_title, *, square=False):
    layout = {
        "title": {"text": title, "x": 0.5, "xanchor": "center"},
        "font": {"family": "Arial, sans-serif"},
        "margin": {"l": 70, "r": 30, "t": 70, "b": 65},
        "hovermode": "closest",
        "dragmode": "zoom",
        "xaxis": {
            "title": {"text": x_title},
            "fixedrange": False,
            "zeroline": False,
        },
        "yaxis": {
            "title": {"text": y_title},
            "fixedrange": False,
            "zeroline": False,
        },
    }
    if square:
        layout["yaxis"]["scaleanchor"] = "x"
        layout["yaxis"]["scaleratio"] = 1
    return layout


def _image_figure(title, data, extent, colorscale, *, zmin=None, zmax=None,
                  colorbar_title="", grid=None, tile_px=None, um_per_px=None,
                  overlay=None):
    height, width = data.shape
    x = np.linspace(extent[0], extent[1], width)
    y = np.linspace(extent[0], extent[2], height)
    trace = {
        "type": "heatmap",
        "x": x,
        "y": y,
        "z": _finite(data),
        "colorscale": colorscale,
        "zmin": zmin,
        "zmax": zmax,
        "colorbar": {"title": {"text": colorbar_title}},
        "hovertemplate": "x=%{x:.2f} um<br>y=%{y:.2f} um<br>value=%{z:.4g}<extra></extra>",
    }
    traces = [trace]
    if overlay is not None:
        overlay_data, overlay_min, overlay_max = overlay
        traces.append({
            "type": "heatmap",
            "x": x,
            "y": y,
            "z": _finite(overlay_data),
            "colorscale": "Viridis",
            "zmin": overlay_min,
            "zmax": overlay_max,
            "opacity": 0.35,
            "showscale": False,
            "hovertemplate": "x=%{x:.2f} um<br>y=%{y:.2f} um<br>value=%{z:.4g}<extra></extra>",
        })
    layout = _base_layout(title, "x (um)", "y (um)", square=True)
    layout["yaxis"]["autorange"] = "reversed"
    layout["xaxis"]["range"] = [extent[0], extent[1]]
    layout["yaxis"]["range"] = [extent[2], extent[3]]
    layout["shapes"] = []
    if grid is not None:
        x_lines = list(grid["x_starts"]) + [
            grid["x_starts"][-1] + tile_px
        ]
        y_lines = list(grid["y_starts"]) + [
            grid["y_starts"][-1] + tile_px
        ]
        layout["shapes"].extend(
            {"type": "line", "x0": value * um_per_px,
             "x1": value * um_per_px,
             "y0": extent[2], "y1": extent[3],
             "line": {"color": "rgba(255,255,255,.35)", "width": 1}}
            for value in x_lines
        )
        layout["shapes"].extend(
            {"type": "line", "x0": extent[0], "x1": extent[1],
             "y0": value * um_per_px,
             "y1": value * um_per_px,
             "line": {"color": "rgba(255,255,255,.35)", "width": 1}}
            for value in y_lines
        )
    return {"data": traces, "layout": layout}


def _line_figure(title, x_title, y_title, traces, *, shapes=None,
                 y_range=None, x_range=None):
    layout = _base_layout(title, x_title, y_title)
    layout["showlegend"] = True
    layout["legend"] = {"orientation": "h", "y": -0.25}
    layout["shapes"] = shapes or []
    if y_range is not None:
        layout["yaxis"]["range"] = list(y_range)
    if x_range is not None:
        layout["xaxis"]["range"] = list(x_range)
    return {"data": traces, "layout": layout}


def _magnet_shapes(x, magnet_state):
    if magnet_state is None:
        return []
    shapes = []
    start = None
    on = False
    for index, state in enumerate(magnet_state):
        if state and not on:
            start = x[index]
            on = True
        elif on and not state:
            shapes.append({
                "type": "rect",
                "x0": start,
                "x1": x[index],
                "y0": 0,
                "y1": 1,
                "xref": "x",
                "yref": "paper",
                "fillcolor": "rgba(255,165,0,.12)",
                "line": {"width": 0},
            })
            on = False
    if on:
        shapes.append({
            "type": "rect",
            "x0": start,
            "x1": x[-1],
            "y0": 0,
            "y1": 1,
            "xref": "x",
            "yref": "paper",
            "fillcolor": "rgba(255,165,0,.12)",
            "line": {"width": 0},
        })
    return shapes


def _build_charts(data, movie_frames, movie_source_limit,
                  movie_default_limit):
    results = data["results"]
    grid = data["grid"]
    tile_px = data["tile_px"]
    um_per_px = data["um_per_px"]
    extent = data["extent"]
    mean_image = data["mean_image"]
    display_maps = analysis.make_display_maps(
        results, grid, tile_px, mean_image.shape
    )
    target = analysis.TARGET_FREQUENCY_HZ

    dft_limit = _percentile_limit(display_maps["dft_amp_gated"])
    charts = {
        "original": _image_figure(
            "Original image (mean projection)<br>"
            "click a tile to inspect it",
            mean_image,
            extent,
            "Greys",
            zmin=0,
            zmax=float(np.nanpercentile(mean_image, 99)),
            colorbar_title="Mean intensity (counts)",
            grid=grid,
            tile_px=tile_px,
            um_per_px=um_per_px,
        ),
        "dft": _image_figure(
            f"Mapping: DFT amplitude of deltaF at {target:g} Hz<br>"
            "click a tile to inspect it",
            display_maps["dft_amp_gated"],
            extent,
            "Viridis",
            zmin=0,
            zmax=dft_limit,
            colorbar_title="Amplitude (counts)",
            grid=grid,
            tile_px=tile_px,
            um_per_px=um_per_px,
        ),
        "merged": _image_figure(
            "Merged: mapping on original<br>"
            "click a tile to inspect it",
            mean_image,
            extent,
            "Greys",
            zmin=0,
            zmax=float(np.nanpercentile(mean_image, 99.5)),
            colorbar_title="Mean intensity (counts)",
            grid=grid,
            tile_px=tile_px,
            um_per_px=um_per_px,
            overlay=(display_maps["dft_amp_gated"], 0, dft_limit),
        ),
    }

    gated = results["dft_amp_gated"]
    best = int(np.nanargmax(gated)) if np.nanmax(gated) > 0 \
        else int(np.nanargmax(results["dft_amp"]))
    tx, ty = best % grid["n_x"], best // grid["n_x"]
    j = ty * grid["n_x"] + tx
    x = data["x"]
    series = data["series"][:, ty, tx]
    fit = data["fit_all"][:, ty, tx]
    mask = data["fit_mask"][:, ty, tx]
    delta_f = series - fit
    shapes = _magnet_shapes(x, data["magnet_state"])

    charts["raw_trace"] = _line_figure(
        f"Tile ({tx}, {ty})",
        "Time (s)",
        "Mean intensity (counts)",
        [
            {"type": "scatter", "mode": "lines+markers",
             "x": x, "y": series, "name": "Tile mean",
             "line": {"width": 1}, "marker": {"size": 5}},
            {"type": "scatter", "mode": "lines",
             "x": x, "y": fit, "name": "Bleaching fit",
             "line": {"width": 2, "color": "#d62728"}},
            {"type": "scatter", "mode": "markers",
             "x": x[~mask], "y": series[~mask],
             "name": "Excluded", "marker": {"size": 8, "symbol": "x"}},
        ],
        shapes=shapes,
        x_range=[float(x[0]), float(x[-1])],
    )
    charts["delta_f"] = _line_figure(
        f"deltaF (counts), ON-OFF "
        f"{results['raw_diff_counts'][ty, tx]:.2f}",
        "Time (s)",
        "deltaF (counts)",
        [
            {"type": "scatter", "mode": "lines+markers",
             "x": x, "y": delta_f, "name": "deltaF",
             "line": {"width": 1}, "marker": {"size": 5}},
            {"type": "scatter", "mode": "markers",
             "x": x[~mask], "y": delta_f[~mask],
             "name": "Excluded", "marker": {"size": 8, "symbol": "x"}},
        ],
        shapes=shapes,
        x_range=[float(x[0]), float(x[-1])],
    )
    normalized = 100.0 * (data["normalized"][:, ty, tx] - 1.0)
    charts["normalized"] = _line_figure(
        "Normalized trace (MFE)",
        "Time (s)",
        "deltaF/F (%)",
        [
            {"type": "scatter", "mode": "lines+markers",
             "x": x, "y": normalized, "name": "Normalized trace",
             "line": {"width": 1}, "marker": {"size": 5,
                                              "color": "#2ca02c"}},
            {"type": "scatter", "mode": "markers",
             "x": x[~mask], "y": normalized[~mask],
             "name": "Excluded", "marker": {"size": 8, "symbol": "x"}},
        ],
        shapes=shapes,
        x_range=[float(x[0]), float(x[-1])],
    )
    spectrum = data["amplitude"][:, j]
    charts["spectrum"] = _line_figure(
        "DFT spectrum (zoom)",
        "Frequency (Hz)",
        "Amplitude (counts)",
        [
            {"type": "scatter", "mode": "lines",
             "x": data["freqs"], "y": spectrum,
             "fill": "tozeroy", "name": "DFT spectrum"},
            {"type": "scatter", "mode": "markers",
             "x": [results["peak_freq"][ty, tx]],
             "y": [results["peak_amp"][ty, tx]],
             "name": "Exact peak", "marker": {"size": 8, "color": "#d62728"}},
            {"type": "scatter", "mode": "markers",
             "x": [target], "y": [results["lsq_amp"][ty, tx]],
             "name": "LSQ at target",
             "marker": {"size": 8, "symbol": "square", "color": "#2ca02c"}},
        ],
        x_range=[0, analysis.DFT_ZOOM_MAX_HZ],
        y_range=[0, float(np.nanpercentile(
            spectrum[data["freqs"] <= analysis.DFT_ZOOM_MAX_HZ], 99.5) * 1.05)],
    )
    tile_data = {
        "selected": [tx, ty],
        "x": data["x"],
        "series": data["series"],
        "fit": data["fit_all"],
        "normalized": data["normalized"],
        "mask": data["fit_mask"],
        "freqs": data["freqs"],
        "amplitude": data["amplitude"],
        "x_starts": grid["x_starts"],
        "y_starts": grid["y_starts"],
        "tile_px": tile_px,
        "um_per_px": um_per_px,
        "n_x": grid["n_x"],
        "n_y": grid["n_y"],
        "magnet_state": data["magnet_state"],
        "magnet_state_estimated": "timing fallback" in data["magnet_source"],
        "peak_freq": results["peak_freq"],
        "peak_amp": results["peak_amp"],
        "lsq_amp": results["lsq_amp"],
        "lsq_se": results["lsq_se"],
        "raw_diff": results["raw_diff_counts"],
        "target": target,
    }
    return {
        "charts": charts,
        "tileData": tile_data,
        "movieFrames": movie_frames,
        "movieSourceLimit": movie_source_limit,
        "movieDefaultLimit": movie_default_limit,
    }


@app.get("/plotly.js")
def plotly_js():
    return Response(get_plotlyjs(), mimetype="application/javascript")


@app.get("/")
def index():
    return render_template("maglov.html", charts_json="{}", error="")


@app.post("/analyze")
def analyze():
    tif_file = request.files.get("tiff")
    if tif_file is None or not tif_file.filename:
        return render_template(
            "maglov.html", charts_json="{}", error="Choose a TIFF stack."
        ), 400

    upload_dir = tempfile.mkdtemp(prefix="maglov-upload-")
    try:
        tif_path = os.path.join(upload_dir, secure_filename(tif_file.filename))
        tif_file.save(tif_path)

        ain1_path = None
        ain1_file = request.files.get("ain1")
        if ain1_file is not None and ain1_file.filename:
            ain1_path = os.path.join(
                upload_dir, secure_filename(ain1_file.filename)
            )
            ain1_file.save(ain1_path)

        scale_text = request.form.get("um_per_px", "").strip()
        scale = float(scale_text) if scale_text else None
        if scale is not None and (not np.isfinite(scale) or scale <= 0):
            raise ValueError("Scale must be a positive number.")

        result = analysis.analyze_tiff(
            tif_path,
            ain1_path or "",
            um_per_px_override=scale,
            save_outputs=False,
            show_plot=False,
            allow_desktop_magnet_input=False,
        )
        movie_default_limit = max(
            float(np.nanpercentile(result["mean_image"], 99)), 1.0
        )
        movie_source_limit = _movie_source_limit(
            tif_path, movie_default_limit
        )
        movie_frames = _encode_movie_frames(tif_path, movie_source_limit)
        dashboard = _build_charts(
            result, movie_frames, movie_source_limit, movie_default_limit
        )
        charts_json = json.dumps(dashboard, cls=PlotlyJSONEncoder)
        return render_template(
            "maglov.html",
            charts_json=charts_json,
            error="",
            scale=f"{result['um_per_px']:.6g}",
            tile_size=f"{result['tile_px'] * result['um_per_px']:.3f}",
        )
    except Exception as exc:
        return render_template(
            "maglov.html",
            charts_json="{}",
            error=f"Analysis failed: {exc}",
        ), 400
    finally:
        shutil.rmtree(upload_dir, ignore_errors=True)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)
