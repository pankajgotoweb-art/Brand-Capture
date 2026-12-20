# Brand Capture

Brand Capture is a Windows desktop tool that searches Amazon by brand or keyword, captures products and their variations (child ASINs) with pricing and delivery details, and exports the results to Excel.

<img src="assets/icon_256.png" width="96">

## Features

- Multi-keyword Amazon search across Amazon.in, Amazon.com, Amazon.ae and Amazon.sa
- Product and variation (child ASIN) capture with pricing and delivery
- ASIN list mode: paste ASINs or product links, or import an Excel/CSV with `ASIN` and/or `Links` columns, and capture title, price, stock, delivery date, delivery charge and pincode for each product (only that page, no variations) into one `amazon_scraped_data_<time>.xlsx` workbook with the same columns as the original script: ASIN, Original_URL, Current_URL, Title, Price, Stock_Status, Delivery_Time, Delivery_Price, Pincode, Scraped_At, Error
- Per-keyword Excel workbooks
- Pause, resume and stop controls
- CAPTCHA hand-off: solve the challenge in the browser, then continue
- Responsive, resizable UI (drag the section dividers; View → Reset layout)
- Clean dashboard: live metric cards, stage chips, a progress gauge and pill-tab logs
- Light mode, dark mode, or follow Windows (System); switch in the header or Ctrl+Shift+T
- Scrolling the settings panel never changes a dropdown, slider or number box by accident
- Backdrop art behind the log panel: the default Kitsu operator, any image of your own (Settings → Appearance), or none
- View → Reduce motion; animations pause automatically while the window is minimised or being resized
- Keyboard shortcuts (Help → Keyboard shortcuts), tray notification when a run finishes, and progress shown in the window title
- Single instance, crash log and per-run logs in `%LOCALAPPDATA%\BrandCapture\logs`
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
