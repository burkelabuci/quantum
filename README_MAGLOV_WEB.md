# MagLOV local web interface

This interface runs only on `127.0.0.1`. It accepts a TIFF stack and optional
AIN1 CSV, processes them in a temporary folder, and deletes the uploaded files
after analysis. It does not upload laboratory data to a remote service.

## Run

```powershell
py -m pip install -r requirements-web.txt
py maglov_web.py
```

Open `http://127.0.0.1:5000`.

The scale defaults to the existing 0.214 um/pixel calibration at 960 pixels
wide and rescales automatically with image width. If the image uses a different
objective or camera configuration, enter the exact um/pixel value before
analysis.
