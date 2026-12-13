# MagLOV local web interface

This interface runs only on `127.0.0.1`. It accepts a TIFF stack and optional
AIN1 CSV, processes them in a temporary folder, and deletes the uploaded files
after analysis. It does not upload laboratory data to a remote service.

## Run

Double-click `start_maglov.bat`. It starts the local server independently of
VS Code and does not open or request access to your browser.

For a manual setup:

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-web.txt
.venv\Scripts\python.exe maglov_web.py
```

Then open `http://127.0.0.1:5000` in Google Chrome.

All ten plots are arranged in a compact five-by-two dashboard. The scale
controls are hidden by default; use **Show scale controls** to reveal them.
In the **Original image** panel, choose **Play image series** to view the TIFF
frames with play/pause, frame-scrubbing, and fullscreen controls. A field
indicator follows the frame's magnet state (green is on, red is off), and
the selected playback speed can be 0.5x, 1x, 2x, or 3x. **Gray min** and
**Gray max** adjust the movie's grayscale dynamic range, and field transitions
play high and low tones. Without an AIN1 CSV, the field indicator uses the
timing fallback and is marked as an estimate. The browser receives downscaled
previews; the original upload is still removed after analysis.

The scale defaults to the existing 0.214 um/pixel calibration at 960 pixels
wide and rescales automatically with image width. If the image uses a different
objective or camera configuration, enter the exact um/pixel value before
analysis.
