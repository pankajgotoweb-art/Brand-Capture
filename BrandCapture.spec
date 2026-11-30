# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for Brand Capture (onedir, windowed).
# Build:  pyinstaller BrandCapture.spec --noconfirm --clean --distpath dist\app
import os

from PyInstaller.utils.hooks import collect_all

ROOT = os.path.abspath(SPECPATH)
ICON = os.path.join(ROOT, "assets", "app_icon.ico")
VERSION_FILE = os.path.join(ROOT, "build", "version_info.txt")

datas = [(os.path.join(ROOT, "assets"), "assets")]
binaries = []
hiddenimports = ["app_updater", "app_version", "scraper_engine"]

# Packages that load data files / submodules dynamically.
for package in ("seleniumbase", "selenium", "openpyxl", "bs4", "lxml"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

# Qt modules the app does not use (PySide6 itself is handled by PyInstaller's hooks).
# QtSvg is intentionally kept.
UNUSED_QT = [
    "QtWebEngineCore", "QtWebEngineWidgets", "QtWebEngineQuick", "QtWebChannel", "QtWebView",
    "Qt3DCore", "Qt3DRender", "Qt3DInput", "Qt3DLogic", "Qt3DAnimation", "Qt3DExtras",
    "QtQuick", "QtQuick3D", "QtQuickControls2", "QtQuickWidgets", "QtQuickTemplates2",
    "QtQml", "QtQmlModels", "QtQmlWorkerScript",
    "QtMultimedia", "QtMultimediaWidgets", "QtSpatialAudio",
    "QtCharts", "QtDataVisualization", "QtGraphs",
    "QtPdf", "QtPdfWidgets", "QtSql", "QtTest", "QtBluetooth", "QtNfc",
    "QtPositioning", "QtSensors", "QtSerialPort", "QtWebSockets", "QtNetworkAuth",
    "QtRemoteObjects", "QtScxml", "QtTextToSpeech", "QtHttpServer",
    "QtDesigner", "QtUiTools", "QtHelp", "QtOpenGL", "QtOpenGLWidgets",
]
excludes = [
    "tkinter", "customtkinter", "matplotlib", "scipy", "cv2", "numpy",
] + [f"PySide6.{name}" for name in UNUSED_QT]

a = Analysis(
    [os.path.join(ROOT, "brand_capture_gui.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Brand Capture",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=ICON,
    version=VERSION_FILE if os.path.isfile(VERSION_FILE) else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Brand Capture",
)
