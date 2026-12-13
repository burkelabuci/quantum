# Plot all line profiles from the ImageJ macro CSV.
# Reads line_profiles.csv (rows = frames, columns = distance along line).
# Makes: (1) a heatmap / kymograph of all frames,
#         (2) all profiles, one line per frame, colored by frame,
#         (3) a 3D surface (PNG) + an interactive 3D surface (HTML),
#         (4) a filled contour plot with a distinct color per level.
# Usage: python plot_line_profiles.py [path/to/line_profiles.csv]
# If no path is given, a file picker opens.
# Saves the PNGs (and the 3D HTML) next to the CSV.
# Needs: numpy, matplotlib (plotly is optional, for the interactive 3D HTML).

import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")  # save PNGs, no display window needed
import matplotlib.pyplot as plt

# --- pick the CSV ---
if len(sys.argv) > 1:
    csv_path = sys.argv[1]
else:
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    csv_path = filedialog.askopenfilename(
        title="Select line_profiles.csv",
        filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
    root.destroy()
    if not csv_path:
        print("No file selected.")
        sys.exit(0)

out_dir = os.path.dirname(os.path.abspath(csv_path))
base = os.path.splitext(os.path.basename(csv_path))[0]

# --- read it: col 0 = frame number, rest = intensity along the line ---
data = np.genfromtxt(csv_path, delimiter=",", skip_header=1)
frames = data[:, 0].astype(int)
profiles = data[:, 1:]
n_frames, n_pts = profiles.shape
print(f"{n_frames} frames, {n_pts} points per profile")

# --- 1. heatmap / kymograph: rows = frames, cols = distance along line ---
fig, ax = plt.subplots(figsize=(10, 6))
im = ax.imshow(profiles, aspect="auto", cmap="viridis",
               extent=[0, n_pts - 1, n_frames, 1])
ax.set_xlabel("Distance along line (px)")
ax.set_ylabel("Frame")
ax.set_title(f"Line profiles, all {n_frames} frames")
cbar = fig.colorbar(im, ax=ax)
cbar.set_label("Gray value")
fig.tight_layout()
heatmap_path = os.path.join(out_dir, base + "_heatmap.png")
fig.savefig(heatmap_path, dpi=150)
plt.close(fig)

# --- 2. all profiles, one line per frame, colored by frame number ---
mean_profile = profiles.mean(axis=0)
x = np.arange(n_pts)
fig, ax = plt.subplots(figsize=(10, 5))
cmap = plt.get_cmap("viridis")
norm = plt.Normalize(frames[0], frames[-1])
for k in range(n_frames):
    ax.plot(x, profiles[k], color=cmap(norm(frames[k])),
            linewidth=0.7, alpha=0.7)
ax.plot(x, mean_profile, label="Mean of all frames",
        color="black", linewidth=2)
sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
sm.set_array([])
cbar = fig.colorbar(sm, ax=ax)
cbar.set_label("Frame")
ax.set_xlabel("Distance along line (px)")
ax.set_ylabel("Gray value")
ax.set_title(f"All {n_frames} line profiles")
ax.legend()
fig.tight_layout()
traces_path = os.path.join(out_dir, base + "_all_profiles.png")
fig.savefig(traces_path, dpi=150)
plt.close(fig)

# --- 3D view angles for the static PNG (change these for a new perspective) ---
VIEW_ELEV = 20
VIEW_AZIM = -60

# --- 3. 3D surface: x = distance, y = frame, z = gray value ---
from mpl_toolkits.mplot3d import Axes3D  # noqa: F401  (enables 3D plots)
step = 4  # stride the distance axis so the surface renders fast
xs = x[::step]
X, Y = np.meshgrid(xs, frames)
Z = profiles[:, ::step]
fig = plt.figure(figsize=(11, 7))
ax = fig.add_subplot(111, projection="3d")
surf = ax.plot_surface(X, Y, Z, cmap="viridis",
                       linewidth=0, antialiased=True)
ax.set_xlabel("Distance along line (px)")
ax.set_ylabel("Frame")
ax.set_zlabel("Gray value")
ax.set_title(f"Line profiles, all {n_frames} frames (3D)")
ax.view_init(elev=VIEW_ELEV, azim=VIEW_AZIM)
cbar = fig.colorbar(surf, ax=ax, shrink=0.6)
cbar.set_label("Gray value")
fig.tight_layout()
surf_path = os.path.join(out_dir, base + "_3d.png")
fig.savefig(surf_path, dpi=150)
plt.close(fig)

# --- 4. Interactive 3D surface (open in a browser, drag to rotate) ---
# Plotly is optional: without it, the script still makes all the PNGs.
try:
    import plotly.graph_objects as go
    has_plotly = True
except ImportError:
    has_plotly = False

html_path = None
if has_plotly:
    fig3d = go.Figure(data=[go.Surface(
        x=xs, y=frames, z=Z,
        colorscale="Viridis", colorbar=dict(title="Gray value"))])
    fig3d.update_layout(
        title=f"Line profiles, all {n_frames} frames (3D)",
        scene=dict(
            xaxis_title="Distance along line (px)",
            yaxis_title="Frame",
            zaxis_title="Gray value"))
    html_path = os.path.join(out_dir, base + "_3d.html")
    fig3d.write_html(html_path)

# --- 5. contour plot: filled contours, one distinct color per level ---
n_levels = 15
levels = np.linspace(profiles.min(), profiles.max(), n_levels + 1)
cmap = plt.get_cmap("turbo", n_levels)
norm = matplotlib.colors.BoundaryNorm(levels, ncolors=n_levels)
fig, ax = plt.subplots(figsize=(10, 6))
cont = ax.contourf(X, Y, Z, levels=levels, cmap=cmap, norm=norm)
ax.contour(X, Y, Z, levels=levels, colors="black",
           linewidths=0.4, alpha=0.5)
ax.set_xlabel("Distance along line (px)")
ax.set_ylabel("Frame")
ax.set_title(f"Line profiles, all {n_frames} frames (contour)")
cbar = fig.colorbar(cont, ax=ax, ticks=levels[::2])
cbar.set_label("Gray value")
fig.tight_layout()
contour_path = os.path.join(out_dir, base + "_contour.png")
fig.savefig(contour_path, dpi=150)
plt.close(fig)

print("Saved:")
print("  " + heatmap_path)
print("  " + traces_path)
print("  " + surf_path)
if html_path:
    print("  " + html_path)
else:
    print("  (no interactive 3D HTML: plotly is not installed; "
          "run: pip install plotly)")
print("  " + contour_path)