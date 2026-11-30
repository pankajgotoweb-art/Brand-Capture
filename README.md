# Brand Capture

Brand Capture is a Windows desktop tool that searches Amazon by brand or keyword, captures products and their variations (child ASINs) with pricing and delivery details, and exports the results to Excel.

<img src="assets/icon_256.png" width="96">

## Features

- Multi-keyword Amazon search across Amazon.in, Amazon.com, Amazon.ae and Amazon.sa
- Product and variation (child ASIN) capture with pricing and delivery
- Per-keyword Excel workbooks
- Pause, resume and stop controls
- CAPTCHA hand-off: solve the challenge in the browser, then continue
- Responsive, resizable UI with dark and light themes
- One-click Windows installer
- Automatic updates

## Install

1. Download `BrandCapture_Setup.exe` from the latest release at https://github.com/pankajgotoweb-art/Brand-Capture-Updates/releases/latest.
2. Run the installer. No admin rights are needed.

The app checks for updates daily. You can also use **Help → Check for updates**.

## Run from source

```
pip install -r requirements.txt
python brand_capture_gui.py
```

## Build the installer locally

Run `build_windows.bat`. It needs Python 3.12 and Inno Setup 6.

Output: `dist\installer\BrandCapture_Setup.exe`

## Releasing an update

See RELEASING.md.

## Project layout

| Path | Purpose |
| --- | --- |
| `brand_capture_gui.py` | UI |
| `scraper_engine.py` | Scraping engine |
| `app_updater.py` | Auto-update |
| `app_version.py` | Version number |
| `BrandCapture.spec` | PyInstaller build spec |
| `BrandCapture.iss` | Inno Setup installer script |
| `build_windows.bat` | Local build script |
| `.github/workflows/build-release.yml` | Release build workflow |
| `assets/` | Icons and installer images |

## Legal

Use this tool in accordance with Amazon's terms of service and applicable law.

---

© 2026 eComSARAL
