"""Brand Capture - PySide6 desktop UI for the Amazon scraping engine (eComSARAL)."""
from __future__ import annotations

import html
import json
import os
import subprocess
import sys
import threading
import time
import traceback
import weakref
from collections import deque
from datetime import datetime
from pathlib import Path
from string import Template
from typing import Any

from PySide6.QtCore import (
    QEasingCurve, QEvent, QObject, QPointF, QPropertyAnimation, QRect, QRectF, QRegularExpression, QSettings,
    QSize, Qt, QTimer, QVariantAnimation, Property, Signal,
)
from PySide6.QtGui import (
    QAction, QActionGroup, QBrush, QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QIcon, QKeySequence, QLinearGradient, QPainter,
    QPainterPath, QPalette, QPen, QPixmap, QRegularExpressionValidator, QTextOption,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame,
    QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QGridLayout, QListWidget, QListWidgetItem, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QProgressBar, QProgressDialog, QPushButton, QScrollArea, QScrollBar, QSizePolicy, QSlider, QSpinBox, QSplitter, QStackedLayout,
    QSplitterHandle, QSystemTrayIcon, QTabWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from app_version import APP_VERSION
from scraper_engine import (
    DEFAULT_BRAND_NAME, DEFAULT_FILTER_BY_BRAND, DEFAULT_HEADLESS, DEFAULT_MAX_PDP,
    DEFAULT_OUTPUT_DIR, DEFAULT_PAGES, DEFAULT_PLATFORM, DEFAULT_STRICT_BRAND_MATCH,
    DEFAULT_ZIP_CODE, PLATFORMS, AmazonScraper, parse_keywords, parse_asin_input, load_asin_file,
)

try:  # The updater ships alongside the app; the UI degrades gracefully without it.
    import app_updater
except Exception:  # pragma: no cover
    app_updater = None  # type: ignore[assignment]

APP_NAME = "Brand Capture"
PUBLISHER = "eComSARAL"
SETTINGS_FILE = Path.home() / ".amazon_scraper_ui.json"
STEPS = ["Location", "Search", "Product pages"]
STAGE_INDEX = {"Setting location": 0, "Searching products": 1, "Reading product pages": 2}
LOG_MAX_BLOCKS = 20000
DEFAULT_LEFT_WIDTH = 320
SINGLE_INSTANCE_NAME = "eComSARAL.BrandCapture.single"
THEME_MODES = ("System", "Dark", "Light")  # persisted values; shown to the user as the labels below
THEME_LABELS = {"System": "System", "Dark": "Dark mode", "Light": "Light mode"}
RUN_LOGS_KEEP = 30
CRASH_LOG_MAX = 1024 * 1024
CRASH_REPEAT_SECONDS = 5.0  # the same traceback is not logged / shown again within this window
BACKDROP_MAX_PX = 1600  # custom raster backdrops are decoded downscaled to at most this long side
# Backdrop image options (Appearance panel). Labels and stored values, in combo order.
BACKDROP_POSITIONS = [
    ("Bottom right", "bottom-right"), ("Bottom left", "bottom-left"), ("Bottom center", "bottom-center"),
    ("Top right", "top-right"), ("Top left", "top-left"), ("Top center", "top-center"),
    ("Center right", "center-right"), ("Center left", "center-left"), ("Center", "center"),
]
BACKDROP_FITS = [("Fit (keep shape)", "fit"), ("Fill area (crop)", "fill"), ("Stretch to area", "stretch")]
BACKDROP_AREAS = [("Activity log only", "log"), ("Whole log card", "card")]
BACKDROP_STYLE_DEFAULTS: dict[str, Any] = {
    "position": "bottom-right", "fit": "fit", "size": 100, "blur": 0, "gray": False, "flip": False, "area": "log",
}
FORCE_QUIT_AFTER_MS = 30000  # offer "Force quit" if a requested stop has not finished by then

# Global switch read by every paint/animation helper. Set from View -> Reduce motion.
REDUCE_MOTION = False


def resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, rel)


def anim_path(name: str) -> str:
    return resource_path(os.path.join("assets", "anim", name))


# =============================================================================
#                                   THEME
# =============================================================================
def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def tint(hex_color: str, alpha: float) -> str:
    r, g, b = _rgb(hex_color)
    return f"rgba({r},{g},{b},{int(round(255 * alpha))})"


def mix_color(a: str, b: str, t: float) -> QColor:
    """Linear blend of two '#RRGGBB' colours (t=0 -> a, t=1 -> b)."""
    ar, ag, ab = _rgb(a)
    br, bg, bb = _rgb(b)
    t = max(0.0, min(1.0, t))
    return QColor(round(ar + (br - ar) * t), round(ag + (bg - ag) * t), round(ab + (bb - ab) * t))


def build_palette(name: str) -> dict[str, str]:
    """'Light' mode and 'Dark' mode palettes. *_fg colours are the text-safe (>= WCAG AA) variants.

    accent = the interactive colour (focus ring, selected tab, checked states, primary button);
    grad_a/grad_b = the progress gradient (bar + gauge); hl_a/hl_b = the highlighted metric card gradient.
    """
    if name == "Light":
        p = {
            "bg": "#EEF3F6", "surface": "#FFFFFF", "raised": "#F4F7F9", "input": "#F4F7F9",
            "border": "#DCE5EB", "track": "#D6E8EE", "switch_off": "#C5D2DB",
            "soft": "#EDF2F5", "soft_dis": "#F3F6F8",
            "text": "#10263A", "muted": "#5B6B7B",
            "accent": "#0E7C86", "accent_hover": "#0B6970", "on_accent": "#FFFFFF",
            "accent_soft": "#DDF1F2",
            "btn": "#0E7C86", "btn_hover": "#0B6970",
            "blue": "#2F6FD0",
            "grad_a": "#0E6E8C", "grad_b": "#1FA37A",
            "hl_a": "#1C3B5A", "hl_b": "#24507A", "hl_sub": "#C9DBE8",
            "gauge_a": "#E3F3F4", "gauge_b": "#EAF5F8", "gauge_off": "#C9E3E8",
            "logo_bg": "#1C3B5A", "logo_fg": "#FFFFFF",
            "success": "#1E9E62", "warning": "#B7791F", "danger": "#C53048",
            "accent_fg": "#0B6970", "blue_fg": "#285FB3", "success_fg": "#156F45",
            "warning_fg": "#845716", "danger_fg": "#AD2A3F",
            "log_info": "#1E3448", "log_time": "#5B6B7B",
        }
    else:
        p = {
            "bg": "#0A111B", "surface": "#142636", "raised": "#1A2E40", "input": "#1A2E40",
            "border": "#23394C", "track": "#2A3F52", "switch_off": "#31485D",
            "soft": "#1D3347", "soft_dis": "#172A3B",
            "text": "#E6EFF5", "muted": "#93A6B8",
            "accent": "#5FD4DB", "accent_hover": "#7FE3E8", "on_accent": "#0B1B26",
            "accent_soft": "#173E4A",
            "btn": "#5FD4DB", "btn_hover": "#7FE3E8",
            "blue": "#5B8DEF",
            "grad_a": "#4FD1E0", "grad_b": "#7EE0A6",
            "hl_a": "#17405C", "hl_b": "#1D6A86", "hl_sub": "#CFE3EE",
            "gauge_a": "#16394A", "gauge_b": "#143242", "gauge_off": "#2A4A5A",
            "logo_bg": "#1B3550", "logo_fg": "#5FD4DB",
            "success": "#4ED397", "warning": "#F6AC36", "danger": "#EF8A98",
            "accent_fg": "#5FD4DB", "blue_fg": "#96B6F5", "success_fg": "#4ED397",
            "warning_fg": "#F6AC36", "danger_fg": "#EF8A98",
            "log_info": "#D5E2EC", "log_time": "#8FA3B6",
        }
    p["name"] = "Light" if name == "Light" else "Dark"
    p["hover"] = tint(p["text"], 0.06)
    p["dim"] = tint(p["muted"], 0.55)
    p["dim_hex"] = mix_color(p["muted"], p["surface"], 0.5).name()
    p["success_soft"] = tint(p["success"], 0.13)
    p["warning_soft"] = tint(p["warning"], 0.13)
    p["danger_soft"] = tint(p["danger"], 0.13)
    p["accent_line"] = tint(p["accent"], 0.45)
    p["success_line"] = tint(p["success"], 0.35)
    p["warning_line"] = tint(p["warning"], 0.35)
    p["danger_line"] = tint(p["danger"], 0.35)
    # Stylesheet-only surface colours. Dark mode uses translucent "glass" over the painted glow background
    # (AuroraBackground); light mode keeps the solid colours it always had.
    if p["name"] == "Dark":
        p.update({
            "glass": "rgba(16,26,40,168)", "glass_border": "rgba(255,255,255,26)",
            "glass_tile": "rgba(255,255,255,11)", "glass_input": "rgba(4,10,18,110)",
            "glass_header": "rgba(8,14,24,120)", "glass_status": "rgba(6,10,18,150)",
        })
    else:
        p.update({
            "glass": p["surface"], "glass_border": p["border"], "glass_tile": p["raised"],
            "glass_input": p["surface"], "glass_header": p["surface"], "glass_status": p["bg"],
        })
    return p


PAL: dict[str, str] = build_palette("Light")

QSS_TEMPLATE = Template("""
QMainWindow, QDialog, QMessageBox, QProgressDialog { background: $bg; }
QWidget { color: $text; }
QToolTip { background: $surface; color: $text; border: 1px solid $border; padding: 5px 9px; border-radius: 8px; }
QLabel { background: transparent; }

QMenu { background: $surface; border: 1px solid $border; padding: 6px; border-radius: 10px; }
QMenu::item { padding: 7px 30px 7px 14px; border-radius: 6px; margin: 1px 0; }
QMenu::item:selected { background: $accent_soft; color: $accent_fg; }
QMenu::item:disabled { color: $dim; }
QMenu::separator { height: 1px; background: $border; margin: 5px 8px; }

QFrame#header { background: $glass_header; border: none; border-bottom: 1px solid $glass_border; }
QFrame#updateBanner { background: $accent_soft; border: none; border-top: 1px solid $accent_line; }
QLabel#updateText { color: $text; font-weight: 600; }
QLabel#logoTile { background: $logo_bg; border-radius: 10px; }
QLabel#appName { font-size: 14pt; font-weight: 700; }
QLabel#appVersion { background: $soft; color: $muted; border-radius: 8px; padding: 3px 9px; font-size: 8pt; font-weight: 600; }
QLabel#pageTitle { font-size: 24pt; font-weight: 700; }
QLabel#subtitle { color: $muted; font-size: 10pt; }
QLabel#muted, QLabel#hint { color: $muted; }
QLabel#hint { font-size: 9pt; }
QLabel#fieldError { color: $danger_fg; font-size: 9pt; }
QLabel#fieldLabel { color: $text; font-size: 10pt; font-weight: 500; }
QLabel#section { color: $muted; font-size: 8pt; font-weight: 700; }
QLabel#panelTitle { font-size: 13pt; font-weight: 600; }
QLabel#cardTitle { font-size: 14pt; font-weight: 600; }
QLabel#sliderValue { color: $accent_fg; font-weight: 600; }
QFrame#hline { background: $border; max-height: 1px; min-height: 1px; border: none; }
QFrame#vline { background: $border; max-width: 1px; min-width: 1px; border: none; }

QFrame#card, QFrame#toolbar { background: $glass; border: 1px solid $glass_border; border-radius: 16px; }
QFrame#statCard, QFrame#fileRow { background: $raised; border: 1px solid $border; border-radius: 10px; }
QFrame#infoBox { background: $raised; border: 1px solid $border; border-radius: 10px; }
QLabel#infoTitle { font-size: 9pt; font-weight: 600; }
QFrame#metricCard { background: transparent; border: none; }
QLabel#metricTitle { color: $muted; font-size: 8pt; font-weight: 600; }
QLabel#metricValue { font-size: 26pt; font-weight: 600; }
QLabel#metricSub { color: $muted; font-size: 9pt; }
QFrame#metricCard[tight="true"] QLabel#metricTitle { font-size: 7.5pt; }
QFrame#metricCard[compact="true"] QLabel#metricValue { font-size: 20pt; }
QFrame#metricCard[hl="true"] QLabel#metricTitle, QFrame#metricCard[hl="true"] QLabel#metricSub { color: $hl_sub; }
QFrame#metricCard[hl="true"] QLabel#metricValue { color: #FFFFFF; }
QCheckBox { font-weight: 500; }
QLabel#iconTile { background: $accent_soft; border-radius: 10px; }
QLabel#iconTile[kind="hl"] { background: rgba(255,255,255,40); }
QLabel#rowTitle { font-weight: 600; }
QLabel#wordmark { color: $muted; font-weight: 700; font-size: 8pt; }
QLabel#emptyTitle { font-size: 11pt; font-weight: 600; }
QLabel#emptyText { color: $muted; font-size: 9pt; }
QLabel#statusText { font-size: 9pt; font-weight: 600; }
QLabel#statusText[state="idle"], QLabel#statusText[state="ok"] { color: $success_fg; }
QLabel#statusText[state="running"] { color: $accent_fg; }
QLabel#statusText[state="warn"] { color: $warning_fg; }
QLabel#statusText[state="error"] { color: $danger_fg; }

QFrame#settingsCard { background: $glass; border: 1px solid $glass_border; border-radius: 18px; }
QFrame#settingsGroup { background: $glass_tile; border: 1px solid $glass_border; border-radius: 14px; }
QScrollArea#settingsArea, QScrollArea#summaryScroll, QScrollArea#rightScroll { background: transparent; border: none; }
QScrollArea#settingsArea > QWidget > QWidget, QScrollArea#summaryScroll > QWidget > QWidget, QScrollArea#rightScroll > QWidget > QWidget { background: transparent; }
QWidget#settingsInner, QWidget#summaryInner { background: transparent; }
QFrame#logPane { background: transparent; border: 1px solid $border; border-radius: 12px; }

QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QSpinBox {
    background: $glass_input; border: 1px solid $glass_border; border-radius: 8px; padding: 7px 12px;
    selection-background-color: $btn; selection-color: $on_accent;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus { border: 1px solid $accent; }
QLineEdit[invalid="true"], QLineEdit[invalid="true"]:focus { border: 1px solid $danger; }
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled { color: $dim; background: $soft_dis; }
QPlainTextEdit#logView, QPlainTextEdit#logView:focus { background: transparent; border: none; border-radius: 12px; padding: 8px 12px; }
QLineEdit#logFilter { padding: 7px 12px; }
QComboBox { font-weight: 500; border-radius: 10px; padding: 8px 12px; }
QComboBox:hover { background: $raised; border-color: $accent_line; }
QComboBox[open="true"] { border: 1px solid $accent; }
QComboBox::drop-down { border: none; width: 34px; subcontrol-origin: padding; subcontrol-position: center right; }
QComboBox::down-arrow { image: url($chevrons); width: 14px; height: 14px; }
QFrame#comboPopup { background: $surface; border: 1px solid $border; border-radius: 14px; }
QListWidget#comboList { background: transparent; border: none; outline: 0; padding: 0; }
QListWidget#comboList::item {
    background: $raised; color: $text; border: 1px solid transparent; border-radius: 10px;
    padding: 8px 12px; margin: 2px 0;
}
QListWidget#comboList::item:hover { background: $hover; border-color: $border; }
QListWidget#comboList::item:selected { background: $accent_soft; color: $accent_fg; border-color: $accent_line; }
QLineEdit#comboSearch { background: $raised; border: 1px solid transparent; border-radius: 10px; padding: 8px 10px; }
QLineEdit#comboSearch:focus { border: 1px solid $accent_line; }
QComboBox QAbstractItemView {
    background: $surface; border: 1px solid $border; selection-background-color: $accent_soft;
    selection-color: $accent_fg; outline: 0; padding: 4px;
}
QSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 22px; border: none; background: transparent; margin: 3px 3px 0 0; }
QSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 22px; border: none; background: transparent; margin: 0 3px 3px 0; }
QSpinBox::up-button:hover, QSpinBox::down-button:hover { background: $hover; border-radius: 5px; }
QSpinBox::up-arrow { image: url($chevron_up); width: 10px; height: 10px; }
QSpinBox::down-arrow { image: url($chevron); width: 10px; height: 10px; }

QPushButton {
    background: $surface; border: 1px solid $border; border-radius: 8px; padding: 7px 14px; color: $text; font-weight: 500;
}
QPushButton:hover { border-color: $accent_line; background: $raised; }
QPushButton:pressed { background: $accent_soft; }
QPushButton:disabled { color: $dim; background: $soft_dis; border-color: $border; }
QPushButton:checked { background: $accent_soft; border-color: $accent_line; color: $accent_fg; }
QPushButton:focus { border-color: $accent; }
QPushButton#primary, QPushButton#primary:hover, QPushButton#primary:pressed, QPushButton#primary:checked {
    background: transparent; border: 1px solid transparent; color: $on_accent; font-weight: 600; padding: 7px 16px;
}
QPushButton#primary:disabled { background: transparent; border-color: transparent; color: $dim; }
QPushButton#soft, QPushButton#danger { background: $soft; border: 1px solid transparent; color: $text; padding: 7px 14px; }
QPushButton#soft:hover, QPushButton#danger:hover { background: $accent_soft; color: $accent_fg; }
QPushButton#danger:hover { background: $danger_soft; color: $danger_fg; }
QPushButton#soft:disabled, QPushButton#danger:disabled { background: $soft_dis; color: $dim; border-color: transparent; }
QPushButton#outline { background: $surface; border: 1px solid $border; color: $text; }
QPushButton#outline:hover { background: $raised; border-color: $accent_line; }
QPushButton#outline:checked { background: $accent_soft; border-color: $accent_line; color: $accent_fg; }
QPushButton#outline:disabled { background: transparent; color: $dim; }
QPushButton#small { padding: 5px 12px; font-size: 9pt; }
QPushButton#filterChip { padding: 5px 12px; font-size: 9pt; border-radius: 8px; background: transparent; border: 1px solid transparent; color: $muted; }
QPushButton#filterChip:hover { color: $text; background: $hover; }
QPushButton#filterChip:checked { background: $accent_soft; border-color: transparent; color: $accent_fg; font-weight: 600; }
QPushButton#filterChip:disabled { color: $dim; background: transparent; }
QPushButton#bannerBtn { padding: 3px 12px; font-size: 9pt; }
QPushButton#bannerClose { background: transparent; border: none; padding: 2px 8px; color: $muted; font-size: 11pt; }
QPushButton#bannerClose:hover { color: $text; background: $hover; }
QPushButton#navBtn { background: transparent; border: none; padding: 8px 15px; color: $text; font-weight: 500; }
QPushButton#navBtn:hover, QPushButton#navBtn:open { background: $accent_soft; color: $accent_fg; }
QPushButton#navBtn::menu-indicator { image: none; width: 0; }
QPushButton#themeDrop { background: $surface; border: 1px solid $border; padding: 7px 34px 7px 12px; color: $text; font-weight: 500; }
QPushButton#themeDrop:hover, QPushButton#themeDrop:open { background: $raised; border-color: $accent_line; }
QPushButton#themeDrop::menu-indicator { image: url($chevron); subcontrol-origin: padding; subcontrol-position: center right; right: 11px; width: 12px; height: 12px; }

QTabWidget::pane { border: none; background: transparent; top: 0; }
QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: $muted; padding: 7px 14px; border: none; border-radius: 8px; margin: 0 6px 0 0; font-weight: 500; }
QTabBar::tab:selected { background: $accent_soft; color: $accent_fg; font-weight: 600; }
QTabBar::tab:hover:!selected { color: $text; background: $hover; }

QLabel#kwChip { background: $accent_soft; color: $accent_fg; border-radius: 8px; padding: 2px 10px; font-size: 9pt; font-weight: 600; }
QLabel#kwChip[state="empty"] { background: $danger_soft; color: $danger_fg; }

QLabel#statusChip { background: $soft; color: $muted; border-radius: 7px; padding: 2px 10px; font-size: 9pt; font-weight: 600; }
QLabel#statusChip[state="running"] { background: $accent_soft; color: $accent_fg; }
QLabel#statusChip[state="ok"] { background: $success_soft; color: $success_fg; }
QLabel#statusChip[state="warn"] { background: $warning_soft; color: $warning_fg; }
QLabel#statusChip[state="error"] { background: $danger_soft; color: $danger_fg; }

QLabel#badge { background: $soft; color: $muted; border-radius: 15px; padding: 5px 16px 5px 28px; font-weight: 600; }
QLabel#badge[state="idle"], QLabel#badge[state="ok"] { background: $success_soft; color: $success_fg; }
QLabel#badge[state="running"] { background: $accent_soft; color: $accent_fg; }
QLabel#badge[state="warn"] { background: $warning_soft; color: $warning_fg; }
QLabel#badge[state="error"] { background: $danger_soft; color: $danger_fg; }

QFrame#banner { border-radius: 12px; border: 1px solid $border; background: $raised; }
QFrame#banner[tone="ok"] { background: $success_soft; border-color: $success_line; }
QFrame#banner[tone="warn"] { background: $warning_soft; border-color: $warning_line; }
QFrame#banner[tone="error"] { background: $danger_soft; border-color: $danger_line; }
QLabel#bannerTitle { font-size: 12pt; font-weight: 600; }
QLabel#bannerTitle[tone="ok"] { color: $success_fg; }
QLabel#bannerTitle[tone="warn"] { color: $warning_fg; }
QLabel#bannerTitle[tone="error"] { color: $danger_fg; }

QProgressBar { background: $track; border: none; border-radius: 7px; min-height: 14px; max-height: 14px; }
QProgressBar::chunk { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 $grad_a, stop:1 $grad_b); border-radius: 7px; }

QSlider::groove:horizontal { height: 4px; background: $track; border-radius: 2px; }
QSlider::sub-page:horizontal { background: $accent; border-radius: 2px; }
QSlider::handle:horizontal { background: $surface; border: 2px solid $accent; width: 10px; height: 10px; margin: -6px 0; border-radius: 7px; }
QSlider::handle:horizontal:hover { background: $accent_soft; }
QSlider:disabled { }
QSlider::sub-page:horizontal:disabled { background: $switch_off; }
QSlider::handle:horizontal:disabled { border-color: $switch_off; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $track; border-radius: 3px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background: $muted; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $track; border-radius: 3px; min-width: 32px; }
QScrollBar::handle:horizontal:hover { background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }


QStatusBar { background: $glass_status; border-top: 1px solid $glass_border; }
QStatusBar::item { border: none; }
QStatusBar QLabel { color: $muted; font-size: 9pt; }
""")


# -----------------------------------------------------------------------------
# Icons: small Lucide-style stroke icons as inline SVG, rendered once per (name, colour, size) and re-tinted on
# every theme change through the binding registry below.
# -----------------------------------------------------------------------------
_ICONS: dict[str, tuple[str, bool]] = {  # name -> (svg body, filled)
    "play": ('<polygon points="6 3 20 12 6 21 6 3"/>', True),
    "play-outline": ('<polygon points="6 3 20 12 6 21 6 3"/>', False),
    "pause": ('<line x1="8" y1="5" x2="8" y2="19"/><line x1="16" y1="5" x2="16" y2="19"/>', False),
    "stop": ('<rect x="6" y="6" width="12" height="12" rx="2"/>', False),
    "folder": ('<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.93a2 2 0 0 1-1.66-.9l-.82-1.2A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2Z"/>', False),
    "sliders": ('<line x1="21" x2="14" y1="4" y2="4"/><line x1="10" x2="3" y1="4" y2="4"/><line x1="21" x2="12" y1="12" y2="12"/>'
                '<line x1="8" x2="3" y1="12" y2="12"/><line x1="21" x2="16" y1="20" y2="20"/><line x1="12" x2="3" y1="20" y2="20"/>'
                '<line x1="14" x2="14" y1="2" y2="6"/><line x1="8" x2="8" y1="10" y2="14"/><line x1="16" x2="16" y1="18" y2="22"/>', False),
    "cube": ('<path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/>'
             '<path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>', False),
    "layers": ('<path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/>'
               '<path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/>', False),
    "shield-check": ('<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72'
                     'a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="m9 12 2 2 4-4"/>', False),
    "clock": ('<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>', False),
    "map-pin": ('<path d="M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0"/>'
                '<circle cx="12" cy="10" r="3"/>', False),
    "search": ('<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>', False),
    "file-text": ('<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>'
                  '<path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>', False),
    "check": ('<path d="M20 6 9 17l-5-5"/>', False),
    "terminal": ('<path d="m7 11 2-2-2-2"/><path d="M11 13h4"/><rect width="18" height="18" x="3" y="3" rx="2" ry="2"/>', False),
    "copy": ('<rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>', False),
    "download": ('<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/>', False),
    "trash": ('<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>'
              '<line x1="10" x2="10" y1="11" y2="17"/><line x1="14" x2="14" y1="11" y2="17"/>', False),
    "sun": ('<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/>'
            '<path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/>'
            '<path d="m19.07 4.93-1.41 1.41"/>', False),
    "moon": ('<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>', False),
    "monitor": ('<rect width="20" height="14" x="2" y="3" rx="2"/><line x1="8" x2="16" y1="21" y2="21"/><line x1="12" x2="12" y1="17" y2="21"/>', False),
    "scan": ('<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/>'
             '<path d="M7 21H5a2 2 0 0 1-2-2v-2"/><rect x="9" y="9" width="6" height="6" rx="1.2"/>', False),
}
_ICON_CACHE: dict[tuple, QPixmap] = {}
_ICON_BINDINGS: list[tuple[Any, str, str, int]] = []  # (weakref to widget/action, icon name, tone, logical size)


def tone_color(tone: str) -> str:
    return {
        "text": PAL["text"], "muted": PAL["muted"], "accent": PAL["accent_fg"], "on_accent": PAL["on_accent"],
        "success": PAL["success_fg"], "danger": PAL["danger_fg"], "warning": PAL["warning_fg"],
        "white": "#FFFFFF", "dim": PAL["dim_hex"], "logo": PAL["logo_fg"],
    }.get(tone, tone)


def icon_pixmap(name: str, color: str, size: int = 16, stroke: float = 2.0, gap: int = 0) -> QPixmap:
    """Square icon; `gap` adds transparent space on the right (QSS cannot set the icon-to-text spacing of buttons)."""
    screen = QGuiApplication.primaryScreen()
    dpr = max(2.0, screen.devicePixelRatio() if screen is not None else 2.0)
    key = (name, color, size, stroke, dpr, gap)
    pm = _ICON_CACHE.get(key)
    if pm is None:
        body, filled = _ICONS[name]
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="{color if filled else "none"}" '
               f'stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
        renderer = QSvgRenderer(svg.encode("utf-8"))
        px = int(round(size * dpr))
        pm = QPixmap(int(round((size + gap) * dpr)), px)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        renderer.render(p, QRectF(0, 0, px, px))
        p.end()
        pm.setDevicePixelRatio(dpr)
        _ICON_CACHE[key] = pm
    return pm


BTN_ICON_GAP = 7


def make_icon(name: str, tone: str = "text", size: int = 16, gap: int = 0) -> QIcon:
    icon = QIcon()
    icon.addPixmap(icon_pixmap(name, tone_color(tone), size, gap=gap), QIcon.Normal)
    icon.addPixmap(icon_pixmap(name, PAL["dim_hex"], size, gap=gap), QIcon.Disabled)
    return icon


def _apply_icon(obj: Any, name: str, tone: str, size: int) -> None:
    if isinstance(obj, QLabel):
        obj.setPixmap(icon_pixmap(name, tone_color(tone), size))
    elif isinstance(obj, QAbstractButton):
        gap = BTN_ICON_GAP if obj.text() else 0  # icon-only buttons stay centred
        obj.setIcon(make_icon(name, tone, size, gap))
        obj.setIconSize(QSize(size + gap, size))
    else:  # QAction
        obj.setIcon(make_icon(name, tone, size))


def bind_icon(obj: Any, name: str, tone: str = "text", size: int = 16) -> None:
    """Give a label / button / action a themed icon that is re-tinted whenever the theme changes."""
    _ICON_BINDINGS[:] = [b for b in _ICON_BINDINGS if b[0]() is not obj and b[0]() is not None]
    _ICON_BINDINGS.append((weakref.ref(obj), name, tone, size))
    _apply_icon(obj, name, tone, size)


def refresh_icons() -> None:
    alive = []
    for ref, name, tone, size in _ICON_BINDINGS:
        obj = ref()
        if obj is None:
            continue
        try:
            _apply_icon(obj, name, tone, size)
        except RuntimeError:  # C++ object already deleted
            continue
        alive.append((ref, name, tone, size))
    _ICON_BINDINGS[:] = alive


def _chevron_path(up: bool = False) -> str:
    """Render a small chevron PNG for combo/spin arrows (QSS needs an image file)."""
    import tempfile
    path = Path(tempfile.gettempdir()) / f"brandcapture_chevron_{PAL['name']}_{'up' if up else 'down'}_v3.png"
    try:
        pm = QPixmap(24, 24)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(PAL["muted"]), 2.6)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        a, b = (15, 9) if up else (9, 15)
        p.drawLine(6, a, 12, b)
        p.drawLine(12, b, 18, a)
        p.end()
        pm.save(str(path), "PNG")
    except Exception:
        pass
    return path.as_posix()


def _chevrons_path() -> str:
    """Up-and-down chevrons PNG for dropdown boxes (shows the box opens a list)."""
    import tempfile
    path = Path(tempfile.gettempdir()) / f"brandcapture_chevrons_{PAL['name']}_v1.png"
    try:
        pm = QPixmap(28, 28)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(PAL["muted"]), 2.4)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.drawPolyline([QPointF(9, 11), QPointF(14, 6), QPointF(19, 11)])
        p.drawPolyline([QPointF(9, 17), QPointF(14, 22), QPointF(19, 17)])
        p.end()
        pm.save(str(path), "PNG")
    except Exception:
        pass
    return path.as_posix()


def build_qss() -> str:
    return QSS_TEMPLATE.substitute(dict(
        PAL, chevron=_chevron_path(False), chevron_up=_chevron_path(True), chevrons=_chevrons_path()))


def build_qpalette() -> QPalette:
    p = QPalette()
    c = QColor
    p.setColor(QPalette.Window, c(PAL["bg"]))
    p.setColor(QPalette.WindowText, c(PAL["text"]))
    p.setColor(QPalette.Base, c(PAL["input"]))
    p.setColor(QPalette.AlternateBase, c(PAL["raised"]))
    p.setColor(QPalette.Text, c(PAL["text"]))
    p.setColor(QPalette.Button, c(PAL["raised"]))
    p.setColor(QPalette.ButtonText, c(PAL["text"]))
    p.setColor(QPalette.ToolTipBase, c(PAL["surface"]))
    p.setColor(QPalette.ToolTipText, c(PAL["text"]))
    p.setColor(QPalette.Highlight, c(PAL["btn"]))
    p.setColor(QPalette.HighlightedText, c(PAL["on_accent"]))
    p.setColor(QPalette.PlaceholderText, c(PAL["muted"]))
    p.setColor(QPalette.Link, c(PAL["accent_fg"]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, c(PAL["muted"]))
    return p


def system_is_dark() -> bool:
    """Follow Windows via Qt >= 6.5 colour-scheme hints; unknown -> dark (the app's historic default)."""
    try:
        return QGuiApplication.styleHints().colorScheme() != Qt.ColorScheme.Light
    except Exception:
        return True


def set_prop(widget: QWidget, name: str, value: Any) -> None:
    """Set a dynamic property and re-polish only when it actually changed."""
    if widget.property(name) == value:
        return
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def set_prop_deep(widget: QWidget, name: str, value: Any) -> None:
    """Like set_prop, but also re-polishes the children (needed for `Parent[prop="x"] Child` selectors)."""
    if widget.property(name) == value:
        return
    widget.setProperty(name, value)
    for w in [widget, *widget.findChildren(QWidget)]:
        w.style().unpolish(w)
        w.style().polish(w)


def apply_dark_titlebar(widget: QWidget, dark: bool) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = int(widget.winId())
        value = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):
            res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), ctypes.c_uint(attr), ctypes.byref(value), ctypes.sizeof(value))
            if res == 0:
                break
    except Exception:
        pass


# =============================================================================
#                              SMALL CUSTOM WIDGETS
# =============================================================================
class ElidedLabel(QLabel):
    """Single-line label that elides instead of forcing the layout wider."""

    def __init__(self, text: str = "", mode: Qt.TextElideMode = Qt.ElideRight, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._mode = mode
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setWordWrap(False)

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)
        self.setToolTip(text if text else "")
        self.update()

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(0, super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.fontMetrics().horizontalAdvance(self.text()), super().sizeHint().height())

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setPen(self.palette().color(QPalette.WindowText))
        p.setFont(self.font())
        rect = self.contentsRect()
        text = QFontMetrics(self.font()).elidedText(self.text(), self._mode, rect.width())
        p.drawText(rect, int(self.alignment()), text)


class ToggleSwitch(QCheckBox):
    """Pill toggle: label on the left (wraps instead of widening the layout), switch on the right."""

    TRACK_W, TRACK_H, GAP, PAD = 38, 22, 12, 4

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        self.setFocusPolicy(Qt.StrongFocus)

    def hitButton(self, pos: Any) -> bool:  # noqa: N802
        return self.rect().contains(pos)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def _text_width(self, w: int) -> int:
        return max(20, w - self.TRACK_W - self.GAP)

    def heightForWidth(self, w: int) -> int:  # noqa: N802
        r = self.fontMetrics().boundingRect(0, 0, self._text_width(w), 10000, int(Qt.TextWordWrap), self.text())
        return max(self.TRACK_H, r.height()) + 2 * self.PAD

    def sizeHint(self) -> QSize:  # noqa: N802
        w = self.fontMetrics().horizontalAdvance(self.text()) + self.TRACK_W + self.GAP
        return QSize(w, self.heightForWidth(w))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(120, self.TRACK_H + 2 * self.PAD)

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on, enabled = self.isChecked(), self.isEnabled()
        p.setPen(QColor(PAL["text"] if enabled else PAL["dim_hex"]))
        text_rect = QRect(0, self.PAD, self._text_width(self.width()), self.height() - 2 * self.PAD)
        p.drawText(text_rect, int(Qt.AlignVCenter | Qt.AlignLeft | Qt.TextWordWrap), self.text())
        p.setOpacity(1.0 if enabled else 0.5)
        x0, y0 = self.width() - self.TRACK_W, self.PAD
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(PAL["accent"] if on else PAL["switch_off"]))
        p.drawRoundedRect(QRectF(x0, y0, self.TRACK_W, self.TRACK_H), self.TRACK_H / 2, self.TRACK_H / 2)
        d = self.TRACK_H - 6
        x = x0 + (self.TRACK_W - d - 3 if on else 3)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(x, y0 + 3, d, d))
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(PAL["accent_fg"]), 1.5))
            p.drawRoundedRect(QRectF(x0 - 2, y0 - 2, self.TRACK_W + 4, self.TRACK_H + 4), 13, 13)


def wrapped_label(text: str, name: str = "hint") -> QLabel:
    """Word-wrapped label that cannot push its container wider."""
    lbl = QLabel(text)
    lbl.setObjectName(name)
    lbl.setWordWrap(True)
    lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)
    return lbl


def hline() -> QFrame:
    line = QFrame()
    line.setObjectName("hline")
    line.setFrameShape(QFrame.NoFrame)
    line.setFixedHeight(1)
    return line


def vline() -> QFrame:
    line = QFrame()
    line.setObjectName("vline")
    line.setFrameShape(QFrame.NoFrame)
    line.setFixedWidth(1)
    return line


class GripHandle(QSplitterHandle):
    """Splitter handle that paints a visible grip pill and highlights on hover/drag."""

    def __init__(self, orientation: Qt.Orientation, parent: QSplitter) -> None:
        super().__init__(orientation, parent)
        self._hover = False
        self.setAttribute(Qt.WA_Hover, True)

    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        active = self._hover or (QApplication.mouseButtons() & Qt.LeftButton and self.underMouse())
        p.setBrush(QColor(PAL["accent"] if active else PAL["border"]))
        r = self.rect()
        if self.orientation() == Qt.Horizontal:
            length = min(48, max(0, r.height() - 16))
            p.drawRoundedRect((r.width() - 4) / 2, (r.height() - length) / 2, 4, length, 2, 2)
        else:
            length = min(48, max(0, r.width() - 16))
            p.drawRoundedRect((r.width() - length) / 2, (r.height() - 4) / 2, length, 4, 2, 2)


class GripSplitter(QSplitter):
    def createHandle(self) -> QSplitterHandle:  # noqa: N802
        return GripHandle(self.orientation(), self)


class Bridge(QObject):
    """Cross-thread events. Emitted from worker threads, delivered on the GUI thread."""
    log = Signal(str, str)
    progress = Signal(str, float, str, int, int, int)
    captcha = Signal(str)
    paused = Signal()
    done = Signal(object)
    error = Signal(str, str)
    update_result = Signal(object, bool, str)
    dl_progress = Signal(int, int)
    dl_finished = Signal(str, str)


# =============================================================================
#                         MOTION ENGINE + ANIMATED WIDGETS
# =============================================================================
class MotionEngine(QObject):
    """ONE shared 30 fps timer for every custom-painted effect.

    Everything animated (SVG sprites, backdrop art, gauge easing) is paused whenever the window is minimised/hidden,
    while it is being resized, or when "Reduce motion" is on.
    """

    FPS = 30

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.reduce = False
        self._suspend: set[str] = set()
        self._consumers: list[Any] = []
        self._sprites: "weakref.WeakSet[Any]" = weakref.WeakSet()
        self._timer = QTimer(self)
        self._timer.setInterval(1000 // self.FPS)
        self._timer.timeout.connect(self._tick)
        self._last = 0.0
        self.tick_count = 0

    @property
    def allowed(self) -> bool:
        return not self.reduce and not self._suspend

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    def add_consumer(self, c: Any) -> None:
        self._consumers.append(c)

    def add_sprite(self, s: Any) -> None:
        self._sprites.add(s)
        try:
            s.setMotion(self.allowed, self.reduce)
        except RuntimeError:
            pass

    def suspend(self, reason: str, on: bool) -> None:
        if on == (reason in self._suspend):
            return
        (self._suspend.add if on else self._suspend.discard)(reason)
        self.refresh()

    def set_reduce(self, on: bool) -> None:
        self.reduce = on
        self.refresh()

    def refresh(self) -> None:
        allowed = self.allowed
        for s in list(self._sprites):
            try:
                s.setMotion(allowed, self.reduce)
            except RuntimeError:  # C++ object already deleted
                self._sprites.discard(s)
        need = allowed and any(self._wants(c) for c in self._consumers)
        if need and not self._timer.isActive():
            self._last = time.monotonic()
            self._timer.start()
        elif not need and self._timer.isActive():
            self._timer.stop()

    @staticmethod
    def _wants(c: Any) -> bool:
        try:
            return bool(c.wants())
        except RuntimeError:
            return False

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.1, now - self._last)
        self._last = now
        self.tick_count += 1
        alive = False
        for c in self._consumers:
            if self._wants(c):
                alive = True
                c.tick(dt)
        if not alive:
            self._timer.stop()


class SvgSprite(QObject):
    """A QSvgRenderer with play/freeze control. Missing/invalid files are reported via .valid."""

    changed = Signal()

    def __init__(self, path: str, parent: QObject | None = None, fps: int = 30) -> None:
        super().__init__(parent)
        self.fps = fps
        self.renderer: QSvgRenderer | None = None
        self.valid = False
        self.animated = False
        self._playing = True
        if os.path.exists(path):
            r = QSvgRenderer(path, self)
            if r.isValid():
                self.renderer = r
                self.valid = True
                self.animated = r.animated()
                if self.animated:
                    r.setFramesPerSecond(self.fps)
                    r.repaintNeeded.connect(self.changed)

    def set_playing(self, on: bool, reset: bool = False) -> None:
        if not self.animated or self.renderer is None:
            return
        if reset:  # "Reduce motion": show the static first frame
            self.renderer.setCurrentFrame(1)  # frame 0 is the un-animated base pose
            self.changed.emit()
        if on == self._playing:
            return
        self._playing = on
        # fps == 0 stops the renderer's internal timer and its repaintNeeded signals (verified on Qt 6.12).
        self.renderer.setFramesPerSecond(self.fps if on else 0)

    def paint(self, p: QPainter, rect: QRectF) -> None:
        if self.renderer is None:
            return
        vb = self.renderer.viewBoxF().size()
        if vb.width() <= 0 or vb.height() <= 0:
            return
        s = min(rect.width() / vb.width(), rect.height() / vb.height())
        w, h = vb.width() * s, vb.height() * s
        self.renderer.render(p, QRectF(rect.x() + (rect.width() - w) / 2, rect.y() + (rect.height() - h) / 2, w, h))


class AnimatedSvg(QWidget):
    """Paints an (optionally animated) SVG, keeps the aspect ratio, repaints on renderer ticks only while shown."""

    def __init__(self, path: str, engine: MotionEngine | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.sprite = SvgSprite(path, self)
        self.sprite.changed.connect(self._on_changed)
        self._allowed = True
        self._shown = False
        self._reset = False
        if engine is not None:
            engine.add_sprite(self)

    @property
    def valid(self) -> bool:
        return self.sprite.valid

    def setVisible(self, visible: bool) -> None:  # noqa: N802
        super().setVisible(visible and self.sprite.valid)

    def _on_changed(self) -> None:
        if self._shown:
            self.update()

    def setMotion(self, allowed: bool, reset: bool = False) -> None:  # noqa: N802
        self._allowed, self._reset = allowed, reset
        self._apply()

    def setPlaying(self, on: bool) -> None:  # noqa: N802
        self._allowed = on
        self._apply()

    def _apply(self) -> None:
        self.sprite.set_playing(self._allowed and self._shown, self._reset and not self._allowed)

    def showEvent(self, e: Any) -> None:  # noqa: N802
        self._shown = True
        self._apply()
        super().showEvent(e)

    def hideEvent(self, e: Any) -> None:  # noqa: N802
        self._shown = False
        self._apply()
        super().hideEvent(e)

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.sprite.paint(p, QRectF(self.rect()))


class PrimaryButton(QPushButton):
    """Accent button with a 120 ms hover colour transition (custom-painted background)."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("primary")
        self._t = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(120)
        self._anim.valueChanged.connect(self._on_anim)
        self.setCursor(Qt.PointingHandCursor)

    def _on_anim(self, v: Any) -> None:
        self._t = float(v)
        self.update()

    def _go(self, target: float) -> None:
        self._anim.stop()
        if REDUCE_MOTION or not self.isVisible():
            self._t = target
            self.update()
            return
        self._anim.setStartValue(self._t)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, e: Any) -> None:  # noqa: N802
        self._go(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e: Any) -> None:  # noqa: N802
        self._go(0.0)
        super().leaveEvent(e)

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if not self.isEnabled():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(PAL["soft"]))
        else:
            col = mix_color(PAL["btn"], PAL["btn_hover"], self._t)
            if self.isDown():
                col = col.darker(112)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
        p.drawRoundedRect(r, 8, 8)
        if self.hasFocus() and self.isEnabled():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(PAL["accent_fg"]), 1.5))
            p.drawRoundedRect(r.adjusted(-0.5, -0.5, 0.5, 0.5), 9, 9)
        p.end()
        super().paintEvent(e)  # QSS draws the (transparent) box + icon + text on top


class CountUpLabel(QLabel):
    """Elided numeric label whose value counts up smoothly (400 ms) when it changes."""

    def __init__(self, text: str = "0", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._target = 0
        self._shown = 0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(400)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)

    def target(self) -> int:
        return self._target

    def setValue(self, value: int, animate: bool = True) -> None:  # noqa: N802
        value = int(value)
        self._anim.stop()
        self._target = value
        if (not animate or REDUCE_MOTION or not self.isVisible() or abs(value - self._shown) < 2):
            self._shown = value
            self.setText(str(value))
            return
        self._anim.setStartValue(self._shown)
        self._anim.setEndValue(value)
        self._anim.start()

    def _on_anim(self, v: Any) -> None:
        self._shown = int(v)
        self.setText(str(self._shown))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(0, super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.fontMetrics().horizontalAdvance("00000"), super().sizeHint().height())


class MetricCard(QFrame):
    """Rounded metric card; the highlighted one is painted as a deep gradient with light text."""

    def __init__(self, highlight: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("metricCard")
        self.highlight = highlight
        self.setProperty("hl", highlight)

    def resizeEvent(self, e: Any) -> None:  # noqa: N802
        super().resizeEvent(e)
        set_prop_deep(self, "tight", self.width() < 245)  # narrower cards use a slightly smaller title

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.highlight:
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0.0, QColor(PAL["hl_a"]))
            g.setColorAt(1.0, QColor(PAL["hl_b"]))
            p.setBrush(QBrush(g))
            p.setPen(QPen(mix_color(PAL["border"], PAL["accent"], 0.45), 1) if PAL["name"] == "Dark" else Qt.NoPen)
        elif PAL["name"] == "Dark":  # glass, like the other cards over the glow background
            p.setBrush(QColor(16, 26, 40, 168))
            p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        else:
            p.setBrush(QColor(PAL["surface"]))
            p.setPen(QPen(QColor(PAL["border"]), 1))
        p.drawRoundedRect(r, 16, 16)


class PulseBadge(QLabel):
    """Header status pill: coloured dot + text, with a short success pulse (ring + wash)."""

    DOT = {"idle": "success", "ok": "success", "running": "accent", "warn": "warning", "error": "danger"}

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._pulse = 0.0
        self._anim = QPropertyAnimation(self, b"pulse", self)
        self._anim.setDuration(1100)
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def _get_pulse(self) -> float:
        return self._pulse

    def _set_pulse(self, v: float) -> None:
        self._pulse = float(v)
        self.update()

    pulse = Property(float, _get_pulse, _set_pulse)

    def pulse_once(self) -> None:
        if REDUCE_MOTION or not self.isVisible():
            return
        self._anim.stop()
        self._anim.start()

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(PAL[self.DOT.get(str(self.property("state")), "success")]))
        p.drawEllipse(QPointF(15, r.height() / 2), 4, 4)
        if self._pulse <= 0.001:
            return
        c = QColor(PAL["success"])
        wash = QColor(c)
        wash.setAlphaF(0.28 * self._pulse)
        p.setBrush(wash)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        c.setAlphaF(min(1.0, self._pulse * 1.2))
        p.setPen(QPen(c, 2))
        p.setBrush(Qt.NoBrush)
        inset = 1.0 + (1.0 - self._pulse) * 2.0
        p.drawRoundedRect(r.adjusted(inset, inset, -inset, -inset), r.height() / 2 - inset, r.height() / 2 - inset)


class IconTile(QLabel):
    """Small soft-tinted rounded tile holding a themed icon (metric cards, card titles, empty states)."""

    def __init__(self, icon: str, size: int = 34, icon_size: int = 18, kind: str = "soft", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("iconTile")
        self.setProperty("kind", kind)
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        bind_icon(self, icon, "white" if kind == "hl" else "accent", icon_size)


class StepChip(QWidget):
    """Progress stage chip: icon + label on a soft pill. States: idle / active / done."""

    def __init__(self, text: str, icon: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text, self._icon, self._state = text, icon, "idle"
        f = QFont(self.font())
        f.setPointSizeF(9.0)
        f.setWeight(QFont.Medium)
        self.setFont(f)
        self.setFixedHeight(28)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setAccessibleName(f"{text} stage")

    def state(self) -> str:
        return self._state

    def setState(self, state: str) -> None:  # noqa: N802
        if state != self._state:
            self._state = state
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(12 + 14 + 7 + self.fontMetrics().horizontalAdvance(self._text) + 12, 28)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        if self._state == "active":
            bg, fg, icon = QColor(PAL["accent_soft"]), PAL["accent_fg"], self._icon
        elif self._state == "done":
            bg = QColor(PAL["success"])
            bg.setAlphaF(0.14)
            fg, icon = PAL["success_fg"], "check"
        else:
            bg, fg, icon = QColor(PAL["soft"]), PAL["muted"], self._icon
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(self.rect()), 8, 8)
        pm = icon_pixmap(icon, fg, 14, 2.2)
        p.drawPixmap(QPointF(12, (self.height() - 14) / 2), pm)
        p.setPen(QColor(fg))
        p.drawText(QRect(12 + 14 + 7, 0, self.width() - 33, self.height()), int(Qt.AlignVCenter | Qt.AlignLeft), self._text)


class GaugeTile(QWidget):
    """Radial gauge: 24 short tick segments on a ~240 degree arc, filled in the accent gradient up to the percentage."""

    TICKS = 24
    START, SWEEP = 190.0, 200.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._k = 1.0
        self.setFixedSize(210, 125)
        self._shown = 0.0
        self._target = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(450)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self.setAccessibleName("Overall progress")

    def percent(self) -> float:
        return self._target

    def setScale(self, k: float) -> None:  # noqa: N802
        """Compact mode (short windows) draws the same gauge smaller."""
        if abs(k - self._k) > 0.001:
            self._k = k
            self.setFixedSize(int(round(210 * k)), int(round(125 * k)))
            self.update()

    def setPercent(self, pct: float, animate: bool = True) -> None:  # noqa: N802
        pct = max(0.0, min(100.0, float(pct)))
        self._anim.stop()
        self._target = pct
        if not animate or REDUCE_MOTION or not self.isVisible() or abs(pct - self._shown) < 0.5:
            self._shown = pct
            self.update()
            return
        self._anim.setStartValue(self._shown)
        self._anim.setEndValue(pct)
        self._anim.start()

    def _on_anim(self, v: Any) -> None:
        self._shown = float(v)
        self.update()

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        import math
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        p.scale(self._k, self._k)
        r = QRectF(0.5, 0.5, 209.0, 124.0)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0.0, QColor(PAL["gauge_a"]))
        g.setColorAt(1.0, QColor(PAL["gauge_b"]))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawRoundedRect(r, 14, 14)
        cx, cy, outer, length = r.width() / 2 + 0.5, 90.0, 82.0, 14.0
        frac = self._shown / 100.0 * self.TICKS
        for i in range(self.TICKS):
            ang = math.radians(self.START - i * self.SWEEP / (self.TICKS - 1))
            dx, dy = math.cos(ang), -math.sin(ang)
            on = i + 0.5 < frac
            col = mix_color(PAL["grad_a"], PAL["grad_b"], i / (self.TICKS - 1)) if on else QColor(PAL["gauge_off"])
            pen = QPen(col, 4.6)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(cx + dx * (outer - length), cy + dy * (outer - length)), QPointF(cx + dx * outer, cy + dy * outer))
        f = QFont(self.font())
        f.setPointSizeF(22.0)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(QColor(PAL["text"]))
        p.drawText(QRectF(cx - 60, cy - 46, 120, 38), int(Qt.AlignCenter), f"{int(round(self._shown))}%")
        f2 = QFont(self.font())
        f2.setPointSizeF(7.5)
        f2.setWeight(QFont.Bold)
        f2.setLetterSpacing(QFont.AbsoluteSpacing, 1.6)
        p.setFont(f2)
        p.setPen(QColor(PAL["accent_fg"]))
        p.drawText(QRectF(cx - 60, cy - 8, 120, 18), int(Qt.AlignCenter), "COMPLETE")


class EmptyNotice(QWidget):
    """Centered empty state: soft icon tile, semibold title, muted explanation."""

    def __init__(self, icon: str, title: str, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 4, 12, 4)
        lay.setSpacing(3)
        lay.addStretch(1)
        self.tile = IconTile(icon, 40, 19)
        lay.addWidget(self.tile, 0, Qt.AlignHCenter)
        lay.addSpacing(4)
        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("emptyTitle")
        self.title_lbl.setAlignment(Qt.AlignCenter)
        self.text_lbl = QLabel(text)
        self.text_lbl.setObjectName("emptyText")
        self.text_lbl.setAlignment(Qt.AlignCenter)
        self.text_lbl.setWordWrap(True)
        lay.addWidget(self.title_lbl)
        lay.addWidget(self.text_lbl)
        lay.addStretch(1)

    def resizeEvent(self, e: Any) -> None:  # noqa: N802
        super().resizeEvent(e)
        h = self.height()  # short log areas drop the decoration first, then the explanation
        self.tile.setVisible(h >= 92)
        self.text_lbl.setVisible(h >= 56)


class LogPane(QFrame):
    """Bordered rounded box around a log view; shows an empty-state notice while the log has no lines."""

    def __init__(self, box: QPlainTextEdit, icon: str, title: str, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("logPane")
        self.box = box
        lay = QStackedLayout(self)
        lay.setStackingMode(QStackedLayout.StackAll)
        lay.setContentsMargins(1, 1, 1, 1)
        self.notice = EmptyNotice(icon, title, text)
        self.notice.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(box)
        lay.addWidget(self.notice)
        lay.setCurrentWidget(self.notice)
        box.textChanged.connect(self._sync)
        self._sync()

    def _sync(self) -> None:
        self.notice.setVisible(self.box.document().isEmpty())


def style_popup(menu: QMenu) -> QMenu:
    """Frameless translucent popup so the QSS border-radius shows as real rounded corners."""
    menu.setWindowFlag(Qt.FramelessWindowHint, True)
    menu.setWindowFlag(Qt.NoDropShadowWindowHint, True)
    menu.setAttribute(Qt.WA_TranslucentBackground, True)
    return menu


class SparkleOverlay(AnimatedSvg):
    """sparkle_burst.svg centred over the summary banner for ~2.4 s, then fades out."""

    def __init__(self, engine: MotionEngine, parent: QWidget) -> None:
        super().__init__(anim_path("sparkle_burst.svg"), engine, parent)
        self.setFixedSize(168, 168)
        self._fx = QGraphicsOpacityEffect(self)
        self._fx.setOpacity(1.0)
        self.setGraphicsEffect(self._fx)
        self._fade = QPropertyAnimation(self._fx, b"opacity", self)
        self._fade.setDuration(450)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.finished.connect(self._done)

    def play(self, center: QPointF) -> None:
        if not self.valid:
            self.deleteLater()
            return
        self.move(int(center.x() - self.width() / 2), int(center.y() - self.height() / 2))
        self.show()
        self.raise_()
        QTimer.singleShot(2400, self._begin_fade)

    def _begin_fade(self) -> None:
        try:
            self._fade.start()
        except RuntimeError:
            pass

    def _done(self) -> None:
        self.hide()
        self.deleteLater()


class AuroraBackground(QWidget):
    """The window background. Dark mode: deep navy with a teal glow (top left), a plum glow (right), soft
    liquid blobs and faint diagonal lines, so the translucent glass cards above it pick up colour.
    Light mode: the plain background colour. Rendered once per size into a cached pixmap."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cache: QPixmap | None = None
        self._key: tuple = ()

    def invalidate(self) -> None:
        self._cache, self._key = None, ()
        self.update()

    def _render(self, w: int, h: int) -> QPixmap:
        from PySide6.QtGui import QRadialGradient
        dpr = max(1.0, self.devicePixelRatioF())
        pm = QPixmap(max(1, int(w * dpr)), max(1, int(h * dpr)))
        pm.setDevicePixelRatio(dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        base = QLinearGradient(0, 0, w * 0.35, h)
        base.setColorAt(0.0, QColor("#0D1A28"))
        base.setColorAt(0.55, QColor("#09101A"))
        base.setColorAt(1.0, QColor("#0B0D18"))
        p.fillRect(QRectF(0, 0, w, h), QBrush(base))

        def glow(cx: float, cy: float, radius: float, color: QColor) -> None:
            g = QRadialGradient(QPointF(cx, cy), radius)
            g.setColorAt(0.0, color)
            fade = QColor(color)
            fade.setAlpha(0)
            g.setColorAt(1.0, fade)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(g))
            p.drawEllipse(QPointF(cx, cy), radius, radius)

        big = max(w, h)
        glow(w * 0.02, h * 0.0, big * 0.42, QColor(38, 120, 140, 120))   # teal, top left
        glow(w * 1.0, h * 0.28, big * 0.38, QColor(110, 40, 80, 105))    # plum, right
        glow(w * 0.78, h * 1.05, big * 0.30, QColor(70, 42, 90, 70))     # violet, bottom right
        # soft liquid blobs
        for cx, cy, rr, a in ((0.86, 0.62, 0.16, 26), (0.70, 0.86, 0.11, 20), (0.95, 0.92, 0.13, 22),
                              (0.10, 0.95, 0.12, 14)):
            glow(w * cx, h * cy, big * rr, QColor(150, 140, 175, a))
        # faint diagonal lines, top left and bottom right
        pen = QPen(QColor(255, 255, 255, 13), 1.2)
        p.setPen(pen)
        step = 22
        for i in range(9):
            o = i * step
            p.drawLine(QPointF(o, 0), QPointF(0, o * 0.9 + 40))
        for i in range(9):
            o = i * step
            p.drawLine(QPointF(w - o, h), QPointF(w, h - o * 0.9 - 40))
        p.end()
        return pm

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        if PAL["name"] != "Dark":
            p.fillRect(self.rect(), QColor(PAL["bg"]))
            return
        key = (self.width(), self.height(), self.devicePixelRatioF())
        if self._cache is None or key != self._key:
            self._cache, self._key = self._render(self.width(), self.height()), key
        p.drawPixmap(0, 0, self._cache)


class ComboPopup(QWidget):
    """Floating dropdown list for PillComboBox: a rounded card with a soft shadow, rounded item rows,
    and a search box when the list is long. Keyboard: type to search, Up/Down, Enter, Esc."""

    SHADOW = 14  # transparent margin around the card for the drop shadow
    SEARCH_FROM = 7  # show the search box when the combo has at least this many items
    MAX_ROWS = 7

    def __init__(self, combo: "PillComboBox") -> None:
        super().__init__(combo, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.combo = combo
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(self.SHADOW, self.SHADOW - 6, self.SHADOW, self.SHADOW + 4)
        card = QFrame()
        card.setObjectName("comboPopup")
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 120 if PAL["name"] == "Dark" else 45))
        card.setGraphicsEffect(shadow)
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        self.search: QLineEdit | None = None
        if combo.count() >= self.SEARCH_FROM:
            self.search = QLineEdit()
            self.search.setObjectName("comboSearch")
            self.search.setPlaceholderText("Search")
            self.search.setAccessibleName("Search options")
            self.search.setClearButtonEnabled(True)
            self.search.addAction(make_icon("search", "muted", 16), QLineEdit.LeadingPosition)
            self.search.textChanged.connect(self._filter)
            self.search.installEventFilter(self)
            lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setObjectName("comboList")
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setUniformItemSizes(True)
        self.list.setMouseTracking(True)
        for i in range(combo.count()):
            item = QListWidgetItem(combo.itemText(i))
            item.setData(Qt.UserRole, i)
            icon = combo.itemIcon(i)
            if not icon.isNull():
                item.setIcon(icon)
            self.list.addItem(item)
        if 0 <= combo.currentIndex() < self.list.count():
            self.list.setCurrentRow(combo.currentIndex())
        self.list.itemClicked.connect(self._choose)
        self.list.itemActivated.connect(self._choose)
        self.list.installEventFilter(self)
        lay.addWidget(self.list)

    # -- behaviour ------------------------------------------------------------
    def _row_height(self) -> int:
        return max(36, self.list.sizeHintForRow(0) if self.list.count() else 36)

    def _visible_rows(self) -> list[int]:
        return [r for r in range(self.list.count()) if not self.list.item(r).isHidden()]

    def _filter(self, text: str) -> None:
        needle = text.strip().lower()
        first = None
        for r in range(self.list.count()):
            hide = bool(needle) and needle not in self.list.item(r).text().lower()
            self.list.item(r).setHidden(hide)
            if not hide and first is None:
                first = r
        cur = self.list.currentRow()
        if first is not None and (cur < 0 or self.list.item(cur).isHidden()):
            self.list.setCurrentRow(first)

    def _choose(self, item: QListWidgetItem) -> None:
        index = int(item.data(Qt.UserRole))
        combo = self.combo
        self.close()
        # Apply the choice only after this click/key event has fully returned. A change handler may open a modal
        # dialog (Backdrop -> "Custom image…" opens a file dialog) whose nested event loop can delete this popup
        # (WA_DeleteOnClose) and its list; Qt would then return into the freed list and crash natively.
        QTimer.singleShot(0, combo, lambda: combo._apply_choice(index))

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.KeyPress:
            key = event.key()
            if key in (Qt.Key_Return, Qt.Key_Enter):
                item = self.list.currentItem()
                if item is not None and not item.isHidden():
                    self._choose(item)
                return True
            if key == Qt.Key_Escape:
                self.close()
                return True
            if obj is self.search and key in (Qt.Key_Up, Qt.Key_Down):
                rows = self._visible_rows()
                if rows:
                    cur = self.list.currentRow()
                    pos = rows.index(cur) if cur in rows else -1
                    pos = min(len(rows) - 1, pos + 1) if key == Qt.Key_Down else max(0, pos - 1)
                    self.list.setCurrentRow(rows[pos])
                return True
            if obj is self.list and self.search is not None and event.text() and event.text().isprintable():
                self.search.setFocus()
                self.search.insert(event.text())
                return True
        return super().eventFilter(obj, event)

    def popup(self) -> None:
        combo = self.combo
        rows = min(self.MAX_ROWS, max(1, self.list.count()))
        m = self.layout().contentsMargins()
        width = combo.width() + m.left() + m.right()
        # Measure the real row geometry (QSS padding/margins make sizeHintForRow unreliable).
        self.list.setFixedSize(max(1, combo.width() - 12), 4000)
        self.list.doItemsLayout()
        if self.list.count():
            list_h = self.list.visualItemRect(self.list.item(rows - 1)).bottom() + 4
            if self.list.count() > rows:  # show a sliver of the next row so it is clear the list scrolls
                list_h += self.list.visualItemRect(self.list.item(0)).height() // 2
        else:
            list_h = self._row_height()
        self.list.setMinimumSize(0, 0)
        self.list.setMaximumSize(16777215, 16777215)
        self.list.setFixedHeight(list_h)
        search_h = (self.search.sizeHint().height() + 6) if self.search is not None else 0
        height = list_h + search_h + 12 + m.top() + m.bottom()
        below = combo.mapToGlobal(combo.rect().bottomLeft())
        x, y = below.x() - m.left(), below.y() + 6 - m.top()
        screen = combo.screen().availableGeometry() if combo.screen() is not None else None
        if screen is not None:
            if y + height > screen.bottom():  # not enough room below: open above the box
                y = combo.mapToGlobal(combo.rect().topLeft()).y() - 6 - height + m.bottom()
            x = max(screen.left(), min(x, screen.right() - width))
        self.setGeometry(x, y, width, height)
        self.show()
        (self.search or self.list).setFocus()
        if self.list.currentItem() is not None:
            self.list.scrollToItem(self.list.currentItem(), QListWidget.PositionAtCenter)

    def closeEvent(self, e: Any) -> None:  # noqa: N802
        self.combo._popup_closed(self)
        super().closeEvent(e)


class PillComboBox(QComboBox):
    """QComboBox with the app's own dropdown (ComboPopup) in place of the plain native list."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._popup: ComboPopup | None = None
        self._closed_at = 0.0
        self.setCursor(Qt.PointingHandCursor)

    def showPopup(self) -> None:  # noqa: N802
        if self._popup is not None or not self.isEnabled():
            return
        if time.monotonic() - self._closed_at < 0.25:  # the click that closed the list must not reopen it
            return
        self._popup = ComboPopup(self)
        set_prop(self, "open", True)
        self._popup.popup()

    def hidePopup(self) -> None:  # noqa: N802
        if self._popup is not None:
            self._popup.close()
        super().hidePopup()

    def _apply_choice(self, index: int) -> None:
        """Called (deferred) by ComboPopup once the popup's own event handling is over."""
        if not (0 <= index < self.count()):
            return
        if index != self.currentIndex():
            self.setCurrentIndex(index)
        self.activated.emit(index)

    def _popup_closed(self, popup: ComboPopup) -> None:
        if self._popup is popup:
            self._popup = None
            self._closed_at = time.monotonic()
            set_prop(self, "open", False)


class BackdropCard(QFrame):
    """The log/tabs card. Paints an optional backdrop illustration BEHIND its content (bottom-right/left).

    Sources: the bundled animated art, a custom PNG/JPG/WEBP/SVG, or nothing. Raster art is loaded once and
    scaled (SmoothTransformation) once per size, only when a resize has settled (200 ms debounce).
    """

    MIN_W = 520

    def __init__(self, engine: MotionEngine, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.art_bounds: QWidget | None = None
        self.setObjectName("card")
        self.mode = "default"
        self.path = ""
        self.opacity_pct: int | None = None  # None -> theme default (22 % dark / 14 % light)
        self.side = "right"
        self.style = dict(BACKDROP_STYLE_DEFAULTS)  # position / fit / size / blur / gray / flip / area
        self._sprite: SvgSprite | None = None
        self._built = False
        self._image: Any = None
        self._cache: QPixmap | None = None
        self._cache_key: tuple[int, int] | None = None
        self._allowed = True
        self._reset = False
        self._shown = False
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(200)
        self._debounce.timeout.connect(self._rebuild_cache)
        engine.add_sprite(self)

    # -- configuration ------------------------------------------------------
    def configure(self, mode: str, path: str = "", opacity_pct: int | None = None, side: str = "right",
                  style: dict[str, Any] | None = None) -> bool:
        """Returns False when a custom image could not be loaded (the backdrop is then switched off).

        ``style`` holds the image options (see BACKDROP_STYLE_DEFAULTS); a "position" in it overrides ``side``.
        The art is rebuilt only when the mode or path changes; the other options are repaint-only."""
        from PySide6.QtGui import QImageReader
        rebuild = (not self._built) or mode != self.mode or path != self.path
        self.opacity_pct, self.side = opacity_pct, side
        new_style = dict(BACKDROP_STYLE_DEFAULTS)
        new_style["position"] = "bottom-left" if side == "left" else "bottom-right"
        new_style.update(style or {})
        if new_style != self.style:
            self.style = new_style
            self._cache, self._cache_key = None, None
        if not rebuild:
            self.update()
            return True
        self._built = True
        self.mode, self.path = mode, path
        old = self._sprite
        if old is not None:  # stop the old animation for good: no orphan sprite keeps ticking at 10 fps
            old.set_playing(False)
            try:
                old.changed.disconnect(self._on_sprite)
            except (TypeError, RuntimeError):
                pass
            old.deleteLater()
        self._sprite, self._image, self._cache, self._cache_key = None, None, None, None
        ok = True
        if mode == "default":
            sp = SvgSprite(anim_path("backdrop_operator.svg"), self, fps=10)
            self._sprite = sp if sp.valid else None
        elif mode == "custom":
            if path.lower().endswith(".svg"):
                sp = SvgSprite(path, self, fps=10)
                self._sprite, ok = (sp, True) if sp.valid else (None, False)
            else:
                rd = QImageReader(path)
                sz = rd.size()
                if sz.isValid() and max(sz.width(), sz.height()) > BACKDROP_MAX_PX:  # huge image: decode downscaled
                    k = BACKDROP_MAX_PX / max(sz.width(), sz.height())
                    rd.setScaledSize(QSize(max(1, round(sz.width() * k)), max(1, round(sz.height() * k))))
                img = rd.read()
                self._image, ok = (img, True) if not img.isNull() else (None, False)
        if self._sprite is not None:
            self._sprite.changed.connect(self._on_sprite)
            self._sprite.set_playing(self._allowed and self._shown, self._reset and not self._allowed)
        if not ok:
            self.mode = "none"
        self.update()
        return ok

    def has_art(self) -> bool:
        return self._sprite is not None or self._image is not None

    def effective_opacity(self) -> float:
        if self.opacity_pct is not None:
            return max(0.05, min(0.6, self.opacity_pct / 100.0))
        return 0.22 if PAL["name"] == "Dark" else 0.14

    # -- geometry -----------------------------------------------------------
    def _aspect(self) -> float:
        if self._sprite is not None and self._sprite.renderer is not None:
            vb = self._sprite.renderer.viewBoxF().size()
            return vb.width() / vb.height() if vb.height() else 1.0
        if self._image is not None and self._image.height():
            return self._image.width() / self._image.height()
        return 1.0

    def _bounds(self) -> QRect:
        """Area the art may occupy: the art_bounds widget (e.g. the log tabs) so it never sits behind controls,
        or the whole card when the "area" option is "card"."""
        if self.style.get("area") == "card":
            return self.rect().adjusted(2, 2, -2, -2)
        if self.art_bounds is not None and self.art_bounds.isVisible():
            return self.art_bounds.geometry()
        return self.rect()

    def _target_size(self) -> tuple[int, int]:
        b = self._bounds()
        if self.style.get("fit") in ("fill", "stretch"):
            return max(1, b.width()), max(1, b.height())
        h = max(220.0, min(520.0, b.height() * 0.85))
        h = min(h, b.height() - 8.0)
        w = h * self._aspect()
        max_w = b.width() * 0.7
        if w > max_w:
            w, h = max_w, max_w / self._aspect()
        k = max(0.2, min(2.0, int(self.style.get("size", 100)) / 100.0))
        w, h = w * k, h * k
        if w > b.width() - 16:  # never larger than the area itself
            w, h = b.width() - 16.0, (b.width() - 16.0) / self._aspect()
        if h > b.height() - 8:
            w, h = (b.height() - 8.0) * self._aspect(), b.height() - 8.0
        return max(1, int(w)), max(1, int(h))

    def _place(self, w: int, h: int) -> QRect:
        b = self._bounds()
        if self.style.get("fit") in ("fill", "stretch"):
            return QRect(b.left(), b.top(), w, h)
        pos = str(self.style.get("position", "bottom-right"))
        vert, _, horiz = pos.partition("-") if "-" in pos else ("center", "", "center")
        x = {"left": b.left() + 8, "right": b.right() - w - 8}.get(horiz, b.left() + (b.width() - w) // 2)
        y = {"top": b.top() + 4, "bottom": b.bottom() - h - 4}.get(vert, b.top() + (b.height() - h) // 2)
        return QRect(x, y, w, h)

    def _has_effects(self) -> bool:
        return bool(self.style.get("gray") or self.style.get("flip") or int(self.style.get("blur", 0)))

    def _effects(self, img: Any) -> Any:
        """Apply flip, black & white and blur to a QImage (alpha is kept)."""
        from PySide6.QtGui import QImage
        img = img.convertToFormat(QImage.Format_ARGB32)
        if self.style.get("flip"):
            img = img.mirrored(True, False)
        if self.style.get("gray"):
            alpha = img.convertToFormat(QImage.Format_Alpha8)
            img = img.convertToFormat(QImage.Format_Grayscale8).convertToFormat(QImage.Format_ARGB32)
            img.setAlphaChannel(alpha)
        blur = int(self.style.get("blur", 0))
        if blur > 0 and img.width() > 2 and img.height() > 2:
            w, h = img.width(), img.height()
            k = 1.0 + blur * 1.6  # cheap blur: shrink then smooth-scale back up (twice for a softer result)
            for _ in range(2):
                small = img.scaled(max(1, int(w / k)), max(1, int(h / k)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                img = small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        return img

    def _render_sprite(self, p: QPainter, rect: QRectF) -> None:
        sp = self._sprite
        if sp is None or sp.renderer is None:
            return
        fit = self.style.get("fit", "fit")
        if fit == "stretch":
            sp.renderer.render(p, rect)
        elif fit == "fill":
            vb = sp.renderer.viewBoxF().size()
            if vb.width() <= 0 or vb.height() <= 0:
                return
            s = max(rect.width() / vb.width(), rect.height() / vb.height())
            w, h = vb.width() * s, vb.height() * s
            p.save()
            p.setClipRect(rect, Qt.IntersectClip)
            sp.renderer.render(p, QRectF(rect.x() + (rect.width() - w) / 2, rect.y() + (rect.height() - h) / 2, w, h))
            p.restore()
        else:
            sp.paint(p, rect)

    def _sprite_frame(self, rect: QRect) -> QPixmap:
        """The current animation frame with the effects applied (only used when an effect is on)."""
        from PySide6.QtGui import QImage
        dpr = max(1.0, self.devicePixelRatioF())
        img = QImage(max(1, int(rect.width() * dpr)), max(1, int(rect.height() * dpr)), QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        ip = QPainter(img)
        ip.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self._render_sprite(ip, QRectF(0, 0, img.width(), img.height()))
        ip.end()
        pm = QPixmap.fromImage(self._effects(img))
        pm.setDevicePixelRatio(dpr)
        return pm

    def _art_rect(self) -> QRect | None:
        b = self._bounds()
        if not self.has_art() or b.width() < self.MIN_W or b.height() < 160:
            return None
        w, h = self._target_size()
        return self._place(w, h)

    # -- caching / events ---------------------------------------------------
    def _rebuild_cache(self) -> None:
        if self._image is None:
            return
        rect = self._art_rect()
        if rect is None:
            return
        key = (rect.width(), rect.height())
        if key == self._cache_key:
            return
        dpr = max(1.0, self.devicePixelRatioF())
        tw, th = int(key[0] * dpr), int(key[1] * dpr)
        fit = self.style.get("fit", "fit")
        if fit == "stretch":
            scaled = self._image.scaled(tw, th, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        elif fit == "fill":
            big = self._image.scaled(tw, th, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            scaled = big.copy((big.width() - tw) // 2, (big.height() - th) // 2, tw, th)
        else:
            scaled = self._image.scaled(tw, th, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if self._has_effects():
            scaled = self._effects(scaled)
        pm = QPixmap.fromImage(scaled)
        pm.setDevicePixelRatio(dpr)
        self._cache, self._cache_key = pm, key
        self.update()

    def resizeEvent(self, e: Any) -> None:  # noqa: N802
        super().resizeEvent(e)
        if self._image is not None:
            self._debounce.start()  # never rescale per resize event

    def _on_sprite(self) -> None:
        if self._shown:
            r = self._art_rect()
            if r is not None:
                self.update(r)

    def setMotion(self, allowed: bool, reset: bool = False) -> None:  # noqa: N802
        self._allowed, self._reset = allowed, reset
        if self._sprite is not None:
            self._sprite.set_playing(allowed and self._shown, reset and not allowed)

    def showEvent(self, e: Any) -> None:  # noqa: N802
        self._shown = True
        self.setMotion(self._allowed, self._reset)
        super().showEvent(e)

    def hideEvent(self, e: Any) -> None:  # noqa: N802
        self._shown = False
        self.setMotion(self._allowed, self._reset)
        super().hideEvent(e)

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        super().paintEvent(e)  # card background + border (QSS)
        rect = self._art_rect()
        if rect is None:
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 13, 13)
        p.setClipPath(clip)
        p.setOpacity(self.effective_opacity())
        if self._sprite is not None:
            if self._has_effects():
                p.drawPixmap(rect.topLeft(), self._sprite_frame(rect))
            else:
                self._render_sprite(p, QRectF(rect))
        elif self._image is not None:
            if self._cache is None:
                self._rebuild_cache()
            if self._cache is not None:  # stale size while a resize is in flight: draw as-is, rescale on settle
                sz = self._cache.deviceIndependentSize()
                r = self._place(int(sz.width()), int(sz.height()))
                p.drawPixmap(r.topLeft(), self._cache)


class WheelGuard(QObject):
    """App-wide filter: the mouse wheel never changes a combo box, slider or spin box.

    Without this, scrolling the settings panel with the pointer over a dropdown or slider silently changes its value.
    The wheel event is handed to the nearest scroll area instead, so the panel keeps scrolling. Values change only
    by clicking, dragging, typing or the arrow keys. Focus does not matter: Qt gives these widgets focus on a
    real wheel event (Qt.WheelFocus) before any filter runs, so a focus check would let every hover-scroll through.
    """

    GUARDED = (QComboBox, QAbstractSlider, QAbstractSpinBox)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._forwarding = False

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        etype = event.type()
        if etype == QEvent.Polish and isinstance(obj, self.GUARDED) and not isinstance(obj, QScrollBar):
            if obj.focusPolicy() == Qt.WheelFocus:  # don't let a hover-scroll steal keyboard focus either
                obj.setFocusPolicy(Qt.StrongFocus)
            return False
        if (
            self._forwarding  # our own forwarded event: let it through untouched
            or etype != QEvent.Wheel
            or isinstance(obj, QScrollBar)  # scrollbars must always scroll (and are where we forward to)
            or not isinstance(obj, self.GUARDED)
        ):
            return False
        parent = obj.parentWidget()
        while parent is not None and not isinstance(parent, QAbstractScrollArea):
            parent = parent.parentWidget()
        if parent is not None:
            self._forwarding = True
            try:
                QApplication.sendEvent(parent.verticalScrollBar(), event)
            finally:
                self._forwarding = False
        return True


class NoWheelSpinBox(QSpinBox):
    """Spin box that ignores the wheel unless focused (so scrolling the settings panel never edits values)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, e: Any) -> None:  # noqa: N802
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


# =============================================================================
#                        DESKTOP-APP ENGINEERING HELPERS
# =============================================================================
def log_dir() -> Path:
    """%LOCALAPPDATA%\\BrandCapture\\logs (falls back to ~/.brandcapture/logs)."""
    candidates = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "BrandCapture" / "logs")
    candidates.append(Path.home() / ".brandcapture" / "logs")
    for path in candidates:
        try:
            path.mkdir(parents=True, exist_ok=True)
            return path
        except OSError:
            continue
    return Path.home()


def open_path(path: str) -> None:
    if hasattr(os, "startfile"):
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


class CrashReporter(QObject):
    """Global excepthooks -> crash.log (1 MB rotation, 1 backup) + a GUI-thread friendly dialog via signal."""

    crashed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.count = 0
        self._seen: dict[int, float] = {}  # traceback hash -> time it was last written

    def install(self) -> None:
        sys.excepthook = self._hook
        threading.excepthook = self._thread_hook  # type: ignore[assignment]

    def _write(self, text: str) -> None:
        try:
            path = log_dir() / "crash.log"
            if path.exists() and path.stat().st_size > CRASH_LOG_MAX:
                os.replace(path, path.with_name("crash.log.1"))
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(f"=== {datetime.now():%Y-%m-%d %H:%M:%S}  {APP_NAME} {APP_VERSION} ===\n{text}\n")
        except Exception:
            pass

    def report(self, et: Any, ev: Any, tb: Any, where: str = "") -> None:
        text = "".join(traceback.format_exception(et, ev, tb))
        if where:
            text = f"[{where}]\n{text}"
        self.count += 1
        now = time.monotonic()
        key = hash(text)
        last = self._seen.get(key)
        if last is not None and now - last < CRASH_REPEAT_SECONDS:
            return  # the same traceback again (e.g. a paintEvent failing every frame): neither logged nor shown
        if len(self._seen) > 64:
            self._seen = {k: t for k, t in self._seen.items() if now - t < CRASH_REPEAT_SECONDS}
        self._seen[key] = now
        self._write(text)
        try:
            self.crashed.emit(f"{et.__name__}: {ev}")
        except Exception:
            pass

    def _hook(self, et: Any, ev: Any, tb: Any) -> None:
        if issubclass(et, KeyboardInterrupt):
            sys.__excepthook__(et, ev, tb)
            return
        self.report(et, ev, tb)

    def _thread_hook(self, args: Any) -> None:
        if args.exc_type is SystemExit:
            return
        self.report(args.exc_type, args.exc_value, args.exc_traceback,
                    where=f"thread {getattr(args.thread, 'name', '?')}")


class _DownloadDialog(QProgressDialog):
    """Update download progress. Esc / the close button must not hide it while the download is still running."""

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self.allow_close = False

    def reject(self) -> None:  # noqa: D401 - Esc
        if self.allow_close:
            super().reject()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        if self.allow_close:
            super().closeEvent(event)
        else:
            event.ignore()


class SingleInstance(QObject):
    """QLocalServer-based single-instance guard. A second launch sends 'show' to the first and exits."""

    activated = Signal()

    def __init__(self, name: str = SINGLE_INSTANCE_NAME, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.name = name
        self.server: QLocalServer | None = None

    def _ping(self, attempts: int = 3, timeout_ms: int = 500) -> bool:
        """Ask a running instance to show itself. True if one answered (retried: it may just be busy)."""
        for _ in range(attempts):
            sock = QLocalSocket()
            sock.connectToServer(self.name)
            if sock.waitForConnected(timeout_ms):
                sock.write(b"show")
                sock.flush()
                sock.waitForBytesWritten(500)
                sock.disconnectFromServer()
                return True
            sock.abort()
        return False

    def claim(self) -> bool:
        """True if this process is (now) the primary instance; False if another one answered."""
        if self._ping():
            return False
        server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.UserAccessOption)
        if not server.listen(self.name):
            if self._ping():  # an instance that was slow to answer owns the name: do not steal it
                server.deleteLater()
                return False
            QLocalServer.removeServer(self.name)  # stale socket from a crashed run
            if not server.listen(self.name):
                server.deleteLater()
                return True  # both listening and connecting failed: run anyway without the guard
        server.newConnection.connect(self._on_connection)
        self.server = server
        return True

    def _on_connection(self) -> None:
        while self.server is not None and self.server.hasPendingConnections():
            s = self.server.nextPendingConnection()
            s.readyRead.connect(lambda s=s: self._read(s))
            s.disconnected.connect(s.deleteLater)
            if s.bytesAvailable():
                self._read(s)

    def _read(self, s: QLocalSocket) -> None:
        if b"show" in bytes(s.readAll()):
            self.activated.emit()

    def close(self) -> None:
        if self.server is not None:
            self.server.close()


class TaskbarProgress:
    """Windows taskbar progress via ITaskbarList3 (ctypes vtable calls, no dependency). No-op elsewhere."""

    NONE, INDETERMINATE, NORMAL, ERROR, PAUSED = 0, 1, 2, 4, 8

    def __init__(self) -> None:
        self._ptr: Any = None
        self._vt: Any = None
        self._ok = sys.platform == "win32"

    def _init(self) -> bool:
        if self._ptr is not None:
            return True
        if not self._ok:
            return False
        try:
            import ctypes
            import uuid
            from ctypes import wintypes  # noqa: F401
            ole32 = ctypes.windll.ole32
            ole32.CoInitialize(None)

            def guid(s: str) -> Any:
                return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(s).bytes_le)

            ptr = ctypes.c_void_p()
            hr = ole32.CoCreateInstance(guid("56FDF344-FD6D-11d0-958A-006097C9A090"), None, 1,
                                        guid("EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF"), ctypes.byref(ptr))
            if hr != 0 or not ptr.value:
                self._ok = False
                return False
            vt = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
            proto_init = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
            if proto_init(vt[3])(ptr) != 0:  # HrInit
                self._ok = False
                return False
            self._ptr, self._vt = ptr, vt
            return True
        except Exception:
            self._ok = False
            return False

    def set(self, hwnd: int, state: int, percent: float = 0.0) -> None:
        if not self._init():
            return
        try:
            import ctypes
            h = ctypes.c_void_p(hwnd)
            if state in (self.NORMAL, self.PAUSED, self.ERROR):
                value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p,
                                           ctypes.c_ulonglong, ctypes.c_ulonglong)(self._vt[9])
                value(self._ptr, h, int(max(0.0, min(100.0, percent)) * 10), 1000)  # SetProgressValue
            st = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int)(self._vt[10])
            st(self._ptr, h, state)  # SetProgressState
        except Exception:
            self._ok = False


SHORTCUTS: list[tuple[str, str]] = [
    ("Ctrl+Enter", "Start a run"),
    ("Ctrl+P", "Pause / Resume"),
    ("Ctrl+.", "Stop"),
    ("Ctrl+L", "Clear logs"),
    ("Ctrl+S", "Save activity log"),
    ("Ctrl+O", "Open output folder"),
    ("Ctrl+,", "Focus settings"),
    ("Ctrl+Shift+T", "Toggle dark / light theme"),
    ("F5", "Check for updates"),
    ("Ctrl+1 / 2 / 3", "Activity log / Errors && warnings / Summary"),
]


# =============================================================================
#                                MAIN WINDOW
# =============================================================================
class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        global REDUCE_MOTION
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(760, 560)
        self.qsettings = QSettings("eComSARAL", "BrandCapture")

        self.bridge = Bridge()
        self.cancel_event = threading.Event()
        self.resume_event = threading.Event()
        self.pause_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.working = False
        self.paused = False
        self.stopping = False
        self.captcha_waiting = False
        self.close_after_run = False
        self._worker_dead_since: float | None = None  # watchdog: when the worker thread was first seen dead
        self._session_ending = False
        self._force_prompt_open = False
        self._force_timer = QTimer(self)  # offers "Force quit" if a requested stop never completes
        self._force_timer.setSingleShot(True)
        self._force_timer.setInterval(FORCE_QUIT_AFTER_MS)
        self._force_timer.timeout.connect(self._on_force_timer)
        self._verified_installer: tuple[str, str] | None = None  # (version, path) of a downloaded + verified installer
        self._dl_version = ""
        self._manual_check_pending = False

        self.start_time = 0.0
        self.end_time: float | None = None
        self.pause_started = 0.0
        self.captcha_started = 0.0
        self.paused_total = 0.0
        self.last_percent = 0.0
        self.warning_count = 0
        self.error_count = 0
        self.last_config: dict[str, Any] = {}

        self.setting_widgets: list[QWidget] = []
        self.step_chips: list[QLabel] = []
        self.metric_cards: list[QFrame] = []
        self.toggles: list[ToggleSwitch] = []
        self._entries: dict[str, deque] = {
            "log": deque(maxlen=LOG_MAX_BLOCKS), "err": deque(maxlen=LOG_MAX_BLOCKS),
        }
        self._tier: tuple | None = None
        self._cols = 0
        self._left_width = DEFAULT_LEFT_WIDTH
        self._panel_open_narrow = False
        self._pending_update: Any = None
        self._check_running = False
        self._dl_dialog: QProgressDialog | None = None
        self._layout_saved = False
        self._first_show = True
        self._toolbar_buttons: dict[QPushButton, tuple[str, str]] = {}
        self._log_filter_text = ""
        self._log_filter_level = "all"
        self._tray: QSystemTrayIcon | None = None
        self._backdrop_loading = True
        self._backdrop_opacity_set = False
        self._backdrop_path = ""
        self._backdrop_prev = 0  # last applied combo index (restored when the file dialog is cancelled)
        self._bd_save_timer = QTimer(self)  # debounced save for keyboard / wheel slider changes
        self._bd_save_timer.setSingleShot(True)
        self._bd_save_timer.setInterval(400)
        self._bd_save_timer.timeout.connect(self._persist_backdrop)
        self._fade_overlay: QLabel | None = None
        self._crash_dialog_open = False
        self.suppress_crash_dialog = False
        self._sparkles: list[Any] = []
        self._taskbar = TaskbarProgress()

        # Motion: one shared 30 fps engine; paused on minimise/hide/resize; "Reduce motion" persisted.
        self.engine = MotionEngine(self)
        REDUCE_MOTION = bool(self.qsettings.value("reduceMotion", False, type=bool))
        self.engine.reduce = REDUCE_MOTION
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(200)
        self._resize_timer.timeout.connect(self._on_resize_settled)

        mode = str(self.qsettings.value("themeMode", "System"))
        self._theme_mode = mode if mode in THEME_MODES else "System"
        self._set_palette("Dark" if self._resolve_dark(self._theme_mode) else "Light")

        self._build_menu()
        self._build_ui()
        self._backdrop_loading = True
        self._apply_backdrop()
        self._backdrop_loading = False
        self._load_settings()
        self._connect_bridge()
        self._sync_buttons()
        self._restore_layout()
        self._finalize_tab_order()
        self._apply_theme_now(PAL["name"])
        self._update_theme_controls()
        self.engine.refresh()
        try:
            QGuiApplication.styleHints().colorSchemeChanged.connect(self._on_system_scheme)
        except Exception:  # Qt < 6.5
            pass

        self._crash = CrashReporter(self)
        self._crash.crashed.connect(self._on_crash, Qt.QueuedConnection)  # never run the dialog inside the excepthook
        self._crash.install()
        try:  # Windows logoff / shutdown: never let a running scrape veto it
            QGuiApplication.instance().commitDataRequest.connect(self._on_commit_data)
        except Exception:
            pass

        self.tick_timer = QTimer(self)
        self.tick_timer.setInterval(500)
        self.tick_timer.timeout.connect(self._tick)
        self.tick_timer.start()
        QTimer.singleShot(1500, self._startup_update_check)

    # ------------------------------------------------------------------ theme
    def _set_palette(self, name: str) -> None:
        global PAL
        PAL = build_palette(name)

    @staticmethod
    def _resolve_dark(mode: str) -> bool:
        return system_is_dark() if mode == "System" else mode == "Dark"

    def _apply_theme_now(self, name: str) -> None:
        """Swap palette + stylesheet (no animation)."""
        self._set_palette(name)
        app = QApplication.instance()
        app.setPalette(build_qpalette())
        app.setStyleSheet(build_qss())
        for t in self.toggles:
            t.update()
        self._rerender_logs()
        apply_dark_titlebar(self, name == "Dark")
        refresh_icons()
        if hasattr(self, "tabs_card"):
            self.tabs_card.update()
        if hasattr(self, "backdrop_slider") and not self._backdrop_opacity_set:
            self.backdrop_slider.blockSignals(True)
            self.backdrop_slider.setValue(22 if name == "Dark" else 14)
            self.backdrop_value.setText(f"{self.backdrop_slider.value()}%")
            self.backdrop_slider.blockSignals(False)
        self.update()

    def set_theme_mode(self, mode: str, persist: bool = True, animate: bool = True) -> None:
        """Mode is System / Dark / Light. Cross-fades (250 ms) when the resolved look changes."""
        if mode not in THEME_MODES:
            mode = "System"
        self._theme_mode = mode
        if persist:
            self.qsettings.setValue("themeMode", mode)
        target = "Dark" if self._resolve_dark(mode) else "Light"
        if target != PAL["name"]:
            overlay = self._begin_fade() if (animate and self.isVisible() and not REDUCE_MOTION) else None
            self._apply_theme_now(target)
            if overlay is not None:
                self._run_fade(overlay)
        self._update_theme_controls()

    def _apply_theme(self, name: str, persist: bool = True) -> None:
        """Back-compat entry point (accepts a mode name)."""
        self.set_theme_mode(name, persist=persist, animate=False)

    def _on_system_scheme(self, *_: Any) -> None:
        if self._theme_mode == "System":
            self.set_theme_mode("System", persist=False)

    def _toggle_theme(self) -> None:
        self.set_theme_mode("Light" if PAL["name"] == "Dark" else "Dark")

    def _update_theme_controls(self) -> None:
        dark = PAL["name"] == "Dark"
        for mode, act in self.theme_actions.items():
            act.setChecked(mode == self._theme_mode)
        if hasattr(self, "theme_btn"):
            label = THEME_LABELS[self._theme_mode]
            self.theme_btn.setText("" if getattr(self, "_theme_compact", False) else label)
            bind_icon(self.theme_btn, "monitor" if self._theme_mode == "System" else ("moon" if dark else "sun"), "text", 16)
            other = "light" if dark else "dark"
            suffix = f" (following system: {PAL['name'].lower()})" if self._theme_mode == "System" else ""
            self.theme_btn.setToolTip(f"Theme: {label}{suffix}\nToggle with Ctrl+Shift+T (switches to {other} mode)")
            self.theme_btn.setAccessibleName(f"Theme: {label}. Open theme menu")

    def _begin_fade(self) -> QLabel:
        if self._fade_overlay is not None:
            self._fade_overlay.deleteLater()
        lbl = QLabel(self)
        lbl.setPixmap(self.grab())
        lbl.setGeometry(self.rect())
        lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        lbl.raise_()
        lbl.show()
        self._fade_overlay = lbl
        return lbl

    def _run_fade(self, lbl: QLabel) -> None:
        lbl.raise_()
        fx = QGraphicsOpacityEffect(lbl)
        lbl.setGraphicsEffect(fx)
        anim = QPropertyAnimation(fx, b"opacity", lbl)
        anim.setDuration(250)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)

        def done() -> None:
            if self._fade_overlay is lbl:
                self._fade_overlay = None
            lbl.hide()
            lbl.deleteLater()

        anim.finished.connect(done)
        anim.start()

    def _set_reduce_motion(self, on: bool) -> None:
        global REDUCE_MOTION
        REDUCE_MOTION = on
        self.qsettings.setValue("reduceMotion", on)
        self.engine.set_reduce(on)
        if hasattr(self, "act_reduce"):
            self.act_reduce.setChecked(on)
        self.update()

    # ------------------------------------------------------------------- menu
    def _act(self, text: str, slot: Any, keys: list[str] | str | None = None, menu: QMenu | None = None,
             checkable: bool = False) -> QAction:
        act = QAction(text, self, checkable=checkable)
        if keys:
            seqs = [QKeySequence(k) for k in ([keys] if isinstance(keys, str) else keys)]
            act.setShortcuts(seqs)
            self.addAction(act)  # menus are popped up by the header pills, so the window itself must own the shortcut
        act.triggered.connect(slot)
        if menu is not None:
            menu.addAction(act)
        return act

    def _build_menu(self) -> None:
        """Run / Log / View / Help menus. They are opened by the header's nav pills (no native menu bar)."""
        self.nav_menus: dict[str, QMenu] = {}

        def new_menu(label: str) -> QMenu:
            m = style_popup(QMenu(label, self))
            self.nav_menus[label] = m
            return m

        run = new_menu("Run")
        self.act_start = self._act("Start", lambda: self._start_run(), ["Ctrl+Return", "Ctrl+Enter"], run)
        self.act_toggle_pause = self._act("Pause", self._toggle_pause, "Ctrl+P", run)
        self.act_stop = self._act("Stop", lambda: self._stop_run(), "Ctrl+.", run)
        run.addSeparator()
        self.act_open_folder = self._act("Open output folder", lambda: self._open_output_folder(), "Ctrl+O", run)

        logm = new_menu("Log")
        self._act("Clear logs", lambda: self._clear_logs(), "Ctrl+L", logm)
        self._act("Save log…", lambda: self._save_log(), "Ctrl+S", logm)
        self._act("Copy log", lambda: self._copy_log(), None, logm)

        view = new_menu("View")
        self.theme_popup = style_popup(QMenu("Theme", self))  # shared by the View menu and the header dropdown
        group = QActionGroup(self)
        group.setExclusive(True)
        self.theme_actions: dict[str, QAction] = {}
        for mode in ("Light", "Dark", "System"):
            act = QAction(THEME_LABELS[mode], self, checkable=True)
            group.addAction(act)
            self.theme_popup.addAction(act)
            act.triggered.connect(lambda _=False, m=mode: self.set_theme_mode(m))
            self.theme_actions[mode] = act
        self.theme_actions[self._theme_mode].setChecked(True)
        view.addMenu(self.theme_popup)
        self._act("Toggle theme", lambda: self._toggle_theme(), "Ctrl+Shift+T", view)
        self.act_reduce = self._act("Reduce motion", self._set_reduce_motion, None, view, checkable=True)
        self.act_reduce.setChecked(REDUCE_MOTION)
        view.addSeparator()
        for i, name in enumerate(("Activity log", "Errors && warnings", "Summary")):
            self._act(name.replace("&&", "&"), lambda _=False, i=i: self.tabs.setCurrentIndex(i), f"Ctrl+{i + 1}", view)
        self._act("Focus settings", lambda: self._focus_settings(), "Ctrl+,", view)
        view.addSeparator()
        self._act("Reset layout", lambda: self._reset_layout(), None, view)

        helpm = new_menu("Help")
        self.act_check_update = self._act("Check for updates…", lambda: self._check_updates(manual=True), "F5", helpm)
        self._act("Keyboard shortcuts", lambda: self._show_shortcuts(), None, helpm)
        self._act("About", lambda: self._show_about(), None, helpm)

    # --------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        central = AuroraBackground()
        central.setObjectName("central")
        self.aurora = central
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        self.root_lay = root
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        root.addWidget(self._build_page_head())

        # Narrow windows (< 900 px) move the toolbar card here, above the content (see _apply_tier).
        self.narrow_toolbar_host = QWidget()
        nl = QVBoxLayout(self.narrow_toolbar_host)
        nl.setContentsMargins(16, 12, 16, 0)
        self.narrow_toolbar_lay = nl
        self.narrow_toolbar_host.setVisible(False)
        root.addWidget(self.narrow_toolbar_host)

        body = QWidget()
        body_l = QVBoxLayout(body)
        body_l.setContentsMargins(28, 0, 28, 20)
        self.body_lay = body_l
        self.hsplit = GripSplitter(Qt.Horizontal)
        self.hsplit.setChildrenCollapsible(False)
        self.hsplit.setHandleWidth(16)
        self.hsplit.addWidget(self._build_settings_panel())
        self.hsplit.addWidget(self._build_right_side())
        self.hsplit.setStretchFactor(0, 0)
        self.hsplit.setStretchFactor(1, 1)
        self.hsplit.splitterMoved.connect(self._on_hsplit_moved)
        body_l.addWidget(self.hsplit)
        root.addWidget(body, 1)
        self._build_statusbar()
        self._set_status("Ready", "idle")
        self._update_steps(-1)

    # ---- header
    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("header")
        outer = QVBoxLayout(header)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        row_host = QWidget()
        row = QHBoxLayout(row_host)
        row.setContentsMargins(28, 14, 28, 14)
        row.setSpacing(10)
        mark = QLabel()
        mark.setObjectName("logoTile")
        mark.setFixedSize(36, 36)
        mark.setAlignment(Qt.AlignCenter)
        bind_icon(mark, "scan", "logo", 20)
        name = QLabel(APP_NAME)
        name.setObjectName("appName")
        self.version_label = QLabel(f"v{APP_VERSION}")
        self.version_label.setObjectName("appVersion")
        row.addWidget(mark)
        row.addSpacing(2)
        row.addWidget(name)
        row.addWidget(self.version_label)
        row.addSpacing(14)

        self.nav_buttons: dict[str, QPushButton] = {}
        for label, key in (("Run", "Alt+R"), ("Log", "Alt+L"), ("View", "Alt+V"), ("Help", "Alt+H")):
            b = QPushButton(label)
            b.setObjectName("navBtn")
            b.setCursor(Qt.PointingHandCursor)
            b.setMenu(self.nav_menus[label])
            b.setShortcut(QKeySequence(key))
            b.setAccessibleName(f"{label} menu")
            self.nav_buttons[label] = b
            row.addWidget(b)
        row.addStretch(1)

        self.status_badge = PulseBadge("Ready")
        self.status_badge.setObjectName("badge")
        self.status_badge.setAlignment(Qt.AlignCenter)
        self.status_badge.setMinimumHeight(30)
        self.theme_btn = QPushButton("Light mode")
        self.theme_btn.setObjectName("themeDrop")
        self.theme_btn.setCursor(Qt.PointingHandCursor)
        self.theme_btn.setMenu(self.theme_popup)
        self.theme_btn.setMinimumHeight(36)
        row.addWidget(self.status_badge)
        row.addSpacing(6)
        row.addWidget(self.theme_btn)
        outer.addWidget(row_host)

        # Update banner slot
        self.update_banner = QFrame()
        self.update_banner.setObjectName("updateBanner")
        ub = QHBoxLayout(self.update_banner)
        ub.setContentsMargins(28, 6, 22, 6)
        ub.setSpacing(8)
        self.update_text = ElidedLabel("")
        self.update_text.setObjectName("updateText")
        btn_new = QPushButton("What's new")
        btn_new.setObjectName("bannerBtn")
        btn_new.clicked.connect(self._show_whats_new)
        btn_go = PrimaryButton("Update now")
        btn_go.setProperty("compact", True)
        btn_go.clicked.connect(self._update_now)
        btn_close = QPushButton("×")
        btn_close.setObjectName("bannerClose")
        btn_close.setToolTip("Dismiss")
        btn_close.setAccessibleName("Dismiss update notice")
        btn_close.clicked.connect(lambda: self.update_banner.setVisible(False))
        ub.addWidget(self.update_text, 1)
        ub.addWidget(btn_new)
        ub.addWidget(btn_go)
        ub.addWidget(btn_close)
        self.update_banner.setVisible(False)
        outer.addWidget(self.update_banner)
        return header

    def _build_page_head(self) -> QWidget:
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(28, 26, 28, 20)
        lay.setSpacing(2)
        title = QLabel("Capture overview")
        title.setObjectName("pageTitle")
        self.subtitle = QLabel("Multi-keyword search  ·  Variation dimensions  ·  Excel exports")
        self.subtitle.setObjectName("subtitle")
        lay.addWidget(title)
        lay.addWidget(self.subtitle)
        self.page_head = host
        return host

    # ---- toolbar
    def _tool_button(self, icon: str, label: str, name: str, slot: Any, keys: str = "") -> QPushButton:
        btn = PrimaryButton(label) if name == "primary" else QPushButton(label)
        if name != "primary":
            btn.setObjectName(name)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setMinimumHeight(38)
        btn.setToolTip(f"{label}  ({keys})" if keys else label)
        btn.setAccessibleName(label)
        btn.clicked.connect(slot)
        tone = "on_accent" if name == "primary" else ("danger" if name == "danger" else "text")
        bind_icon(btn, icon, tone, 16)
        self._toolbar_buttons[btn] = (icon, label)
        return btn

    def _build_toolbar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("toolbar")
        self.toolbar = bar
        row = QHBoxLayout(bar)
        row.setContentsMargins(12, 10, 16, 10)
        row.setSpacing(8)
        self.start_button = self._tool_button("play", "Start", "primary", lambda: self._start_run(), "Ctrl+Enter")
        self.pause_button = self._tool_button("pause", "Pause", "soft", lambda: self._pause_run(), "Ctrl+P")
        self.resume_button = self._tool_button("play-outline", "Resume", "soft", lambda: self._resume_run(), "Ctrl+P")
        self.stop_button = self._tool_button("stop", "Stop", "danger", lambda: self._stop_run(), "Ctrl+.")
        self.resume_button.setToolTip("Resume  (Ctrl+P). Also continues after a CAPTCHA has been solved.")
        for b in (self.start_button, self.pause_button, self.resume_button, self.stop_button):
            row.addWidget(b)
        self.open_folder_button = self._tool_button("folder", "Open output folder", "outline", lambda: self._open_output_folder(), "Ctrl+O")
        self.settings_button = self._tool_button("sliders", "Settings", "outline", lambda: self._toggle_settings_panel(), "Ctrl+,")
        self.settings_button.setCheckable(True)
        self.settings_button.setVisible(False)
        row.addWidget(self.open_folder_button)
        row.addWidget(self.settings_button)
        row.addStretch(1)
        self.toolbar_hint = ElidedLabel("Pause takes effect after the current browser action.")
        self.toolbar_hint.setObjectName("hint")
        self.toolbar_hint.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(self.toolbar_hint, 1)
        return bar

    # ---- settings panel
    def _group(self, panel: QVBoxLayout, text: str) -> QVBoxLayout:
        """A settings group: its own rounded frosted tile in the sidebar, with a small caps title.
        Returns the tile's layout, which the group's fields are added to."""
        tile = QFrame()
        tile.setObjectName("settingsGroup")
        tile.setMinimumWidth(1)  # never forces the sidebar wider (see settingsInner)
        lay = QVBoxLayout(tile)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(4)
        self._section(lay, text, first=True)
        panel.addWidget(tile)
        return lay

    def _section(self, layout: QVBoxLayout, text: str, first: bool = False) -> None:
        if not first:
            layout.addSpacing(16)
            layout.addWidget(hline())
            layout.addSpacing(16)
        lbl = QLabel(text.upper())
        lbl.setObjectName("section")
        f = lbl.font()
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.2)
        lbl.setFont(f)
        layout.addWidget(lbl)
        layout.addSpacing(4)

    def _form(self) -> QFormLayout:
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignLeft)
        form.setContentsMargins(0, 4, 0, 0)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(8)
        return form

    def _flabel(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("fieldLabel")
        # No word wrap: Qt's form layout wraps labels at an odd width and clips the second line. Keep labels short.
        lbl.setWordWrap(False)
        lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        return lbl

    def _line_edit(self, value: str) -> QLineEdit:
        e = QLineEdit(value)
        e.setMinimumWidth(40)
        e.setCursorPosition(0)
        self.setting_widgets.append(e)
        return e

    def _switch(self, layout: QVBoxLayout, text: str, description: str) -> ToggleSwitch:
        sw = ToggleSwitch(text)
        layout.addSpacing(6)
        layout.addWidget(sw)
        if description:
            layout.addWidget(wrapped_label(description))
        self.setting_widgets.append(sw)
        self.toggles.append(sw)
        return sw

    def _build_settings_panel(self) -> QWidget:
        card = QFrame()
        card.setObjectName("settingsCard")
        card.setMinimumWidth(280)
        card.setMaximumWidth(620)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)

        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(20, 18, 20, 14)
        hl.setSpacing(12)
        hl.addWidget(IconTile("sliders", 34, 18))
        title = QLabel("Run settings")
        title.setObjectName("panelTitle")
        hl.addWidget(title, 1)
        cl.addWidget(head)
        divider = QWidget()
        dl = QVBoxLayout(divider)
        dl.setContentsMargins(20, 0, 20, 0)
        dl.addWidget(hline())
        cl.addWidget(divider)

        scroll = QScrollArea()
        scroll.setObjectName("settingsArea")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        inner = QWidget()
        inner.setObjectName("settingsInner")
        # Never wider than the visible sidebar (horizontal scrolling is off): without this, one wide row in
        # a single run mode made the scroll area grow the content past its right edge, so the fields and
        # margins changed width when switching between Keyword search and ASIN list.
        inner.setMinimumWidth(1)
        panel_lay = QVBoxLayout(inner)
        panel_lay.setContentsMargins(12, 14, 12, 16)
        panel_lay.setSpacing(12)

        # Search
        lay = self._group(panel_lay, "Search")
        form = self._form()
        self.platform_combo = PillComboBox()
        self.platform_combo.addItems(list(PLATFORMS))
        self.platform_combo.setCurrentText(DEFAULT_PLATFORM)
        self.platform_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.platform_combo.setMinimumContentsLength(8)
        self.platform_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setting_widgets.append(self.platform_combo)
        form.addRow(self._flabel("Amazon marketplace"), self.platform_combo)
        self.mode_combo = PillComboBox()
        self.mode_combo.addItems(["Keyword search", "ASIN list"])
        self.mode_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.mode_combo.setAccessibleName("Run mode")
        self.setting_widgets.append(self.mode_combo)
        form.addRow(self._flabel("Run mode"), self.mode_combo)
        lay.addLayout(form)

        # Keyword mode widgets
        self.keyword_box = QWidget()
        kb = QVBoxLayout(self.keyword_box)
        kb.setContentsMargins(0, 0, 0, 0)
        kb.setSpacing(4)
        kform = self._form()
        self.brand_edit = QPlainTextEdit(DEFAULT_BRAND_NAME)
        self.brand_edit.setFixedHeight(88)
        self.brand_edit.setTabChangesFocus(True)
        self.brand_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setting_widgets.append(self.brand_edit)
        kform.addRow(self._flabel("Brand / search terms"), self.brand_edit)
        kb.addLayout(kform)
        chip_row = QHBoxLayout()
        chip_row.setContentsMargins(0, 0, 0, 0)
        self.kw_chip = QLabel("1 keyword")
        self.kw_chip.setObjectName("kwChip")
        self.kw_chip.setProperty("state", "ok")
        self.kw_chip.setAccessibleName("Keyword count")
        chip_row.addWidget(self.kw_chip)
        chip_row.addStretch(1)
        kb.addLayout(chip_row)
        self.brand_edit.textChanged.connect(self._update_kw_chip)
        kb.addWidget(wrapped_label("Separate terms with commas or new lines. Each keyword runs in turn and gets its own output file."))
        lay.addWidget(self.keyword_box)

        # ASIN mode widgets
        self.asin_box = QWidget()
        ab = QVBoxLayout(self.asin_box)
        ab.setContentsMargins(0, 0, 0, 0)
        ab.setSpacing(4)
        aform = self._form()
        self.asin_edit = QPlainTextEdit()
        self.asin_edit.setFixedHeight(110)
        self.asin_edit.setTabChangesFocus(True)
        self.asin_edit.setPlaceholderText("B0ABCDEF12\nhttps://www.amazon.in/dp/B0ABCDEF12")
        self.asin_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.asin_edit.setAccessibleName("ASINs or product links")
        self.setting_widgets.append(self.asin_edit)
        aform.addRow(self._flabel("ASINs or product links, one per line"), self.asin_edit)
        ab.addLayout(aform)
        # Count chip on its own row (like the keyword chip) and the import button on the next one: side by
        # side they were wider than the sidebar, which pushed the whole panel past its right edge in ASIN mode.
        arow = QHBoxLayout()
        arow.setContentsMargins(0, 0, 0, 0)
        self.asin_chip = QLabel("No ASINs")
        self.asin_chip.setObjectName("kwChip")
        self.asin_chip.setProperty("state", "empty")
        self.asin_chip.setAccessibleName("ASIN count")
        arow.addWidget(self.asin_chip)
        arow.addStretch(1)
        ab.addLayout(arow)
        self.asin_import_btn = QPushButton("Import Excel/CSV…")
        self.asin_import_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.asin_import_btn.clicked.connect(self._import_asin_file)
        bind_icon(self.asin_import_btn, "file-text", "text", 16)
        self.setting_widgets.append(self.asin_import_btn)
        ab.addSpacing(4)
        ab.addWidget(self.asin_import_btn)
        ab.addWidget(wrapped_label("Excel/CSV needs an ASIN and/or Links column. Each product page is captured (title, price, stock, delivery date & charge, pincode) into one workbook."))
        self.asin_edit.textChanged.connect(self._update_asin_chip)
        lay.addWidget(self.asin_box)
        self.asin_box.setVisible(False)

        form = self._form()
        self.zip_edit = self._line_edit(DEFAULT_ZIP_CODE)
        self.zip_edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"[A-Za-z0-9 \-]{0,12}"), self.zip_edit))
        self.zip_edit.setMaxLength(12)
        form.addRow(self._flabel("Delivery ZIP / postal code"), self.zip_edit)
        lay.addLayout(form)

        # Limits
        lay = self._group(panel_lay, "Limits")
        form = self._form()
        self.pages_spin = NoWheelSpinBox()
        self.pages_spin.setRange(1, 500)
        self.pages_spin.setValue(int(DEFAULT_PAGES))
        self.max_pdp_spin = NoWheelSpinBox()
        self.max_pdp_spin.setRange(0, 100000)
        self.max_pdp_spin.setSpecialValueText("All")
        self.max_pdp_spin.setValue(int(DEFAULT_MAX_PDP))
        for sp in (self.pages_spin, self.max_pdp_spin):
            sp.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.setting_widgets.append(sp)
        form.addRow(self._flabel("Search pages (1–500)"), self.pages_spin)
        form.addRow(self._flabel("Max product pages (All = no limit)"), self.max_pdp_spin)
        lay.addLayout(form)

        # Output
        lay = self._group(panel_lay, "Output")
        form = self._form()
        folder_row = QHBoxLayout()
        folder_row.setSpacing(6)
        self.outdir_edit = self._line_edit(DEFAULT_OUTPUT_DIR)
        browse = QPushButton("Browse…")
        browse.setAccessibleName("Browse for output folder")
        browse.clicked.connect(self._browse_folder)
        self.setting_widgets.append(browse)
        folder_row.addWidget(self.outdir_edit, 1)
        folder_row.addWidget(browse)
        form.addRow(self._flabel("Output folder"), folder_row)
        lay.addLayout(form)
        self.outdir_hint = wrapped_label("This folder is not writable. Choose another one.", "fieldError")
        self.outdir_hint.setVisible(False)
        lay.addWidget(self.outdir_hint)
        self.outdir_edit.textChanged.connect(self._check_outdir)

        # Browser
        lay = self._group(panel_lay, "Browser")
        self.headless_switch = self._switch(lay, "Run browser in background", "Headless mode. Leave it off if you may need to solve a CAPTCHA.")

        # Filtering
        lay = self._group(panel_lay, "Filtering")
        self.filter_switch = self._switch(lay, "Filter search cards to brand text", "Loose keyword match on each search card.")
        self.strict_switch = self._switch(lay, "Strict brand check on product page", "Rejects pages whose detected brand is not an exact match.")
        lay.addSpacing(12)
        info = QFrame()
        info.setObjectName("infoBox")
        il = QVBoxLayout(info)
        il.setContentsMargins(14, 12, 14, 12)
        il.setSpacing(4)
        info_title = QLabel("Exact brand matching")
        info_title.setObjectName("infoTitle")
        il.addWidget(info_title)
        il.addWidget(wrapped_label("Rejects pages where the detected brand is not an exact match. "
                                   "Turn off both brand filters to include other brands from Amazon."))
        lay.addWidget(info)
        self.filter_switch.setChecked(DEFAULT_FILTER_BY_BRAND)
        self.strict_switch.setChecked(DEFAULT_STRICT_BRAND_MATCH)
        self.headless_switch.setChecked(DEFAULT_HEADLESS)

        # Appearance (not locked during a run)
        lay = self._group(panel_lay, "Appearance")
        form = self._form()
        self.backdrop_combo = PillComboBox()
        self.backdrop_combo.addItems(["Default (Kitsu)", "Custom image…", "None"])
        self.backdrop_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.backdrop_combo.setAccessibleName("Backdrop image")
        form.addRow(self._flabel("Backdrop image"), self.backdrop_combo)
        opacity = QWidget()
        ol = QVBoxLayout(opacity)
        ol.setContentsMargins(0, 2, 0, 2)
        ol.setSpacing(8)
        otop = QHBoxLayout()
        otop.setSpacing(8)
        self.backdrop_slider = QSlider(Qt.Horizontal)
        self.backdrop_slider.setRange(5, 60)
        self.backdrop_slider.setAccessibleName("Backdrop opacity")
        self.backdrop_value = QLabel("22%")
        self.backdrop_value.setObjectName("sliderValue")
        self.backdrop_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.backdrop_value.setMinimumWidth(38)
        otop.addWidget(self._flabel("Backdrop opacity"), 1)
        otop.addWidget(self.backdrop_value)
        ol.addLayout(otop)
        ol.addWidget(self.backdrop_slider)
        form.addRow(opacity)
        def combo(items: list[tuple[str, str]], name: str) -> QComboBox:
            c = PillComboBox()
            for label, value in items:
                c.addItem(label, value)
            c.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            c.setAccessibleName(name)
            form.addRow(self._flabel(name), c)
            return c

        def slider_row(name: str, lo: int, hi: int, fmt: Any) -> tuple[QSlider, QLabel]:
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 2, 0, 2)
            bl.setSpacing(8)
            top = QHBoxLayout()
            top.setSpacing(8)
            s = QSlider(Qt.Horizontal)
            s.setRange(lo, hi)
            s.setAccessibleName(name)
            val = QLabel()
            val.setObjectName("sliderValue")
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            val.setMinimumWidth(38)
            s.valueChanged.connect(lambda v, _l=val: _l.setText(fmt(v)))
            top.addWidget(self._flabel(name), 1)
            top.addWidget(val)
            bl.addLayout(top)
            bl.addWidget(s)
            form.addRow(box)
            return s, val

        self.backdrop_pos = combo(BACKDROP_POSITIONS, "Backdrop position")
        self.backdrop_fit = combo(BACKDROP_FITS, "Image fit")
        self.backdrop_size, self.backdrop_size_value = slider_row("Image size", 30, 200, lambda v: f"{v}%")
        self.backdrop_blur, self.backdrop_blur_value = slider_row(
            "Blur", 0, 10, lambda v: "Off" if v == 0 else str(v))
        self.backdrop_area = combo(BACKDROP_AREAS, "Show behind")
        lay.addLayout(form)
        self.backdrop_gray = ToggleSwitch("Black & white")
        self.backdrop_flip = ToggleSwitch("Flip horizontally")
        for sw in (self.backdrop_gray, self.backdrop_flip):
            lay.addSpacing(6)
            lay.addWidget(sw)
        lay.addSpacing(8)
        self.backdrop_reset = QPushButton("Reset image options")
        self.backdrop_reset.setObjectName("outline")
        self.backdrop_reset.setMinimumHeight(38)
        self.backdrop_reset.setToolTip("Put position, fit, size, blur, colour, flip and opacity back to their defaults")
        lay.addWidget(self.backdrop_reset)
        lay.addSpacing(4)
        lay.addWidget(wrapped_label("Shown behind the activity log when that area is large enough. Image size applies "
                                    "to “Fit”; “Fill” and “Stretch” cover the whole area. Custom art stays on this PC."))
        self._backdrop_loading = True
        self._load_backdrop_settings()
        self._backdrop_loading = False
        self.backdrop_combo.currentIndexChanged.connect(self._on_backdrop_mode)
        self.backdrop_slider.valueChanged.connect(self._on_backdrop_changed)
        self.backdrop_slider.sliderReleased.connect(self._persist_backdrop)
        for c in (self.backdrop_pos, self.backdrop_fit, self.backdrop_area):
            c.currentIndexChanged.connect(self._on_backdrop_changed)
        for s in (self.backdrop_size, self.backdrop_blur):
            s.valueChanged.connect(self._on_backdrop_changed)
            s.sliderReleased.connect(self._persist_backdrop)
        for sw in (self.backdrop_gray, self.backdrop_flip):
            sw.toggled.connect(self._on_backdrop_changed)
        self.backdrop_reset.clicked.connect(self._reset_backdrop_style)

        # Preferences
        lay = self._group(panel_lay, "Preferences")
        self.remember_switch = self._switch(lay, "Remember these settings", "Restore the values above the next time the app opens.")
        lay.addSpacing(12)
        reset = QPushButton("Reset to defaults")
        reset.setObjectName("outline")
        reset.setMinimumHeight(38)
        reset.clicked.connect(self._reset_defaults)
        self.setting_widgets.append(reset)
        lay.addWidget(reset)
        panel_lay.addStretch(1)

        self.mode_combo.currentIndexChanged.connect(lambda _i: self._apply_mode())
        self._apply_mode()

        scroll.setWidget(inner)
        cl.addWidget(scroll, 1)
        self.settings_area = scroll
        self.settings_scroll = card  # the whole card is what the splitter / narrow mode show and hide
        return card

    # ---- right side
    def _metric_card(self, title: str, value: str, sub: str, icon: str, highlight: bool = False,
                     count: bool = True) -> tuple[QFrame, QLabel, QLabel]:
        card = MetricCard(highlight)
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        card.setFixedHeight(128)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 18, 16)
        lay.setSpacing(0)
        top = QHBoxLayout()
        top.setSpacing(8)
        t = ElidedLabel(title.upper())
        t.setObjectName("metricTitle")
        f = t.font()
        f.setLetterSpacing(QFont.AbsoluteSpacing, 0.9)
        t.setFont(f)
        top.addWidget(t, 1, Qt.AlignTop)
        top.addWidget(IconTile(icon, 32, 17, "hl" if highlight else "soft"), 0, Qt.AlignTop)
        lay.addLayout(top)
        lay.addStretch(1)
        v = CountUpLabel(value) if count else ElidedLabel(value)
        v.setObjectName("metricValue")
        s = ElidedLabel(sub)
        s.setObjectName("metricSub")
        lay.addWidget(v)
        lay.addSpacing(2)
        lay.addWidget(s)
        return card, v, s

    def _build_right_side(self) -> QWidget:
        col = QWidget()
        self.right_col = col
        self.right_lay = QVBoxLayout(col)
        self.right_lay.setContentsMargins(0, 0, 0, 0)
        self.right_lay.setSpacing(16)
        self.right_lay.addWidget(self._build_toolbar())
        self.vsplit = GripSplitter(Qt.Vertical)
        self.vsplit.setChildrenCollapsible(False)
        self.vsplit.setHandleWidth(16)
        self.vsplit.addWidget(self._build_top_pane())
        self.vsplit.addWidget(self._build_tabs_card())
        self.vsplit.setStretchFactor(0, 0)
        self.vsplit.setStretchFactor(1, 1)
        # Very small windows scroll the right column instead of squeezing the cards on top of each other.
        self.right_scroll = QScrollArea()
        self.right_scroll.setObjectName("rightScroll")
        self.right_scroll.setWidgetResizable(True)
        self.right_scroll.setFrameShape(QFrame.NoFrame)
        self.right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.right_scroll.setWidget(self.vsplit)
        self.right_scroll.viewport().setAutoFillBackground(False)
        self.right_lay.addWidget(self.right_scroll, 1)
        col.setMinimumWidth(420)
        return col

    def _build_top_pane(self) -> QWidget:
        pane = QWidget()
        self.top_pane = pane
        lay = QVBoxLayout(pane)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        # metrics
        self.metrics_host = QWidget()
        self.metrics_grid = QGridLayout(self.metrics_host)
        self.metrics_grid.setContentsMargins(0, 0, 0, 0)
        self.metrics_grid.setHorizontalSpacing(16)
        self.metrics_grid.setVerticalSpacing(16)
        c1, self.products_lbl, _ = self._metric_card("Products collected", "0", "Search cards kept", "cube", highlight=True)
        c2, self.variations_lbl, _ = self._metric_card("Variation rows", "0", "Child ASIN rows captured", "layers")
        c3, self.rejected_lbl, _ = self._metric_card("Strictly rejected", "0", "Failed exact brand check", "shield-check")
        c4, self.elapsed_lbl, self.eta_lbl = self._metric_card("Elapsed", "00:00:00", "ETA —", "clock", count=False)
        self.metric_cards = [c1, c2, c3, c4]
        lay.addWidget(self.metrics_host)

        # progress card
        card = QFrame()
        card.setObjectName("card")
        pl = QVBoxLayout(card)
        self.progress_layout = pl
        pl.setContentsMargins(22, 18, 22, 20)
        pl.setSpacing(14)
        head = QHBoxLayout()
        head.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(10)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        ptitle = QLabel("Capture progress")
        ptitle.setObjectName("cardTitle")
        self.stage_lbl = QLabel("Idle")
        self.stage_lbl.setObjectName("statusChip")
        self.stage_lbl.setProperty("state", "idle")
        self.stage_lbl.setAccessibleName("Capture status")
        title_row.addWidget(ptitle)
        title_row.addWidget(self.stage_lbl, 0, Qt.AlignVCenter)
        title_row.addStretch(1)
        left.addLayout(title_row)
        chips = QHBoxLayout()
        chips.setSpacing(8)
        for name, icon in zip(STEPS, ("map-pin", "search", "file-text")):
            chip = StepChip(name, icon)
            chips.addWidget(chip)
            self.step_chips.append(chip)
        chips.addStretch(1)
        left.addLayout(chips)
        self.message_lbl = QLabel("Configure the settings, then select Start.")
        self.message_lbl.setObjectName("muted")
        self.message_lbl.setWordWrap(True)
        self.message_lbl.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.message_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)
        lh = self.message_lbl.fontMetrics().lineSpacing()
        self.message_lbl.setMinimumHeight(lh * 2 + 2)
        self.message_lbl.setMaximumHeight(lh * 3 + 4)
        left.addWidget(self.message_lbl)
        left.addStretch(1)
        head.addLayout(left, 1)
        self.gauge = GaugeTile()
        head.addWidget(self.gauge, 0, Qt.AlignTop)
        pl.addLayout(head)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setAccessibleName("Capture progress")
        pl.addWidget(self.progress_bar)
        lay.addWidget(card)
        lay.addStretch(1)
        return pane

    def _make_log(self) -> QPlainTextEdit:
        box = QPlainTextEdit()
        box.setObjectName("logView")
        box.setReadOnly(True)
        box.setUndoRedoEnabled(False)
        box.setMaximumBlockCount(LOG_MAX_BLOCKS)
        box.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        box.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        font = QFont()
        font.setFamilies(["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Menlo", "monospace"])
        font.setStyleHint(QFont.Monospace)
        font.setPointSize(10)
        box.setFont(font)
        box.setFrameShape(QFrame.NoFrame)
        box.viewport().setAutoFillBackground(False)  # let the card backdrop show through
        return box

    def _build_tabs_card(self) -> QWidget:
        card = BackdropCard(self.engine)
        self.tabs_card = card
        card.setMinimumHeight(150)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(12)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.tabBar().setDrawBase(False)
        self.log_edit = self._make_log()
        self.error_edit = self._make_log()
        self.log_pane = LogPane(self.log_edit, "terminal", "No activity yet",
                                "Run events will appear here after you start a capture.")
        self.error_pane = LogPane(self.error_edit, "shield-check", "No errors or warnings",
                                  "Problems found during a run are listed here.")
        self.tabs.addTab(self.log_pane, "Activity log")
        self.tabs.addTab(self.error_pane, "Errors && warnings")

        self.summary_scroll = QScrollArea()
        self.summary_scroll.setObjectName("summaryScroll")
        self.summary_scroll.setWidgetResizable(True)
        self.summary_scroll.setFrameShape(QFrame.NoFrame)
        self.summary_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.summary_inner = QWidget()
        self.summary_inner.setObjectName("summaryInner")
        self.summary_layout = QVBoxLayout(self.summary_inner)
        self.summary_layout.setContentsMargins(0, 4, 4, 4)
        self.summary_layout.setSpacing(6)
        self.summary_scroll.setWidget(self.summary_inner)
        self.summary_scroll.viewport().setAutoFillBackground(False)
        self.tabs.addTab(self.summary_scroll, "Summary")
        lay.addWidget(self.tabs, 1)
        card.art_bounds = self.tabs

        # filter row (Activity log tab): search + level chips
        frow = QHBoxLayout()
        frow.setSpacing(6)
        self.log_filter = QLineEdit()
        self.log_filter.setObjectName("logFilter")
        self.log_filter.setPlaceholderText("Filter activity log…")
        self.log_filter.setClearButtonEnabled(True)
        self.log_filter.setAccessibleName("Filter activity log")
        self.log_filter.setMinimumWidth(80)
        self.log_filter.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._filter_icon = self.log_filter.addAction(QIcon(), QLineEdit.LeadingPosition)
        bind_icon(self._filter_icon, "search", "muted", 16)
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(200)
        self._filter_timer.timeout.connect(self._apply_log_filter)
        self.log_filter.textChanged.connect(lambda _t: self._filter_timer.start())
        frow.addWidget(self.log_filter, 1)
        frow.addSpacing(6)
        self.level_chips: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for key, label in (("all", "All"), ("info", "Info"), ("success", "Success"), ("warning", "Warnings"), ("error", "Errors")):
            chip = QPushButton(label)
            chip.setObjectName("filterChip")
            chip.setCheckable(True)
            chip.setCursor(Qt.PointingHandCursor)
            chip.setAccessibleName(f"Show {label.lower()} entries")
            group.addButton(chip)
            chip.clicked.connect(lambda _=False, k=key: self._set_level_filter(k))
            frow.addWidget(chip)
            self.level_chips[key] = chip
        self.level_chips["all"].setChecked(True)
        self.filter_widgets = [self.log_filter, *self.level_chips.values()]
        lay.addLayout(frow)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.counter_lbl = ElidedLabel("Warnings 0   ·   Errors 0")
        self.counter_lbl.setObjectName("hint")
        footer.addWidget(self.counter_lbl, 1)
        copy_btn = QPushButton("Copy")
        copy_btn.setToolTip("Copy the visible log to the clipboard")
        self.copy_btn = copy_btn
        save_btn = QPushButton("Save log…")
        save_btn.setToolTip("Save log  (Ctrl+S)")
        clear_btn = QPushButton("Clear logs")
        clear_btn.setToolTip("Clear logs  (Ctrl+L)")
        for b, slot, icon in ((copy_btn, self._copy_log, "copy"), (save_btn, self._save_log, "download"),
                              (clear_btn, self._clear_logs, "trash")):
            b.setObjectName("outline")
            b.setCursor(Qt.PointingHandCursor)
            bind_icon(b, icon, "text", 15)
            b.clicked.connect(slot)
            footer.addWidget(b)
        lay.addLayout(footer)
        self._summary_placeholder()
        return card

    def _build_statusbar(self) -> None:
        """Page-coloured strip: status on the left; counters, logo glyph and wordmark on the right."""
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        sb.setFixedHeight(36)

        def spacer(w: int) -> QWidget:
            sp = QWidget()
            sp.setFixedWidth(w)
            return sp

        self.status_text = ElidedLabel("●  Ready")
        self.status_text.setObjectName("statusText")
        self.status_text.setProperty("state", "idle")
        self.status_counter = QLabel("Warnings 0   ·   Errors 0")
        self.emblem = QLabel()
        self.emblem.setFixedSize(18, 18)
        bind_icon(self.emblem, "scan", "accent", 16)
        self.wordmark = QLabel("BRAND CAPTURE")
        self.wordmark.setObjectName("wordmark")
        f = self.wordmark.font()
        f.setBold(True)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.8)
        self.wordmark.setFont(f)
        sb.addWidget(spacer(22))
        sb.addWidget(self.status_text, 1)
        sb.addPermanentWidget(self.status_counter)
        sb.addPermanentWidget(spacer(2))
        sb.addPermanentWidget(self.emblem)
        sb.addPermanentWidget(self.wordmark)
        sb.addPermanentWidget(spacer(22))

    # ------------------------------------------------------------ responsive
    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_tier()
        if self.isVisible():  # freeze animated sprites until the resize settles
            self.engine.suspend("resizing", True)
            self._resize_timer.start()
        if self._fade_overlay is not None:
            self._fade_overlay.setGeometry(self.rect())

    def _on_resize_settled(self) -> None:
        self.engine.suspend("resizing", False)

    def _sync_visibility_motion(self) -> None:
        self.engine.suspend("hidden", self.isMinimized() or not self.isVisible())
        if self.working and self.isVisible() and not self.isMinimized():
            self._tick()

    def changeEvent(self, event: Any) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            self._sync_visibility_motion()

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        super().hideEvent(event)
        self.engine.suspend("hidden", True)

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_visibility_motion()
        apply_dark_titlebar(self, PAL["name"] == "Dark")
        self._apply_tier()
        if self._first_show:
            self._first_show = False
            if not self._layout_saved:
                QTimer.singleShot(0, self._reset_layout)

    def _apply_tier(self) -> None:
        w, h = self.width(), self.height()
        tier = (w >= 1340, w < 900, w < 1000, h < 800, w >= 1180, h < 800 or w < 1180)
        if tier == self._tier:
            return
        old = self._tier
        self._tier = tier
        wide, narrow, compact, short = tier[:4]
        self.toolbar_hint.setVisible(wide)
        self.version_label.setVisible(not compact)
        if old is None or old[1] != narrow:
            self._theme_compact = narrow  # icon-only theme dropdown on very narrow windows
            self._update_theme_controls()
        dense = tier[5]  # short or mid/narrow-width windows: smaller cards so the log keeps its room
        self.page_head.setVisible(not dense)
        self.body_lay.setContentsMargins(28, 0 if self.page_head.isVisible() else 16, 28, 12 if dense else 20)
        if old is None or old[5] != dense:
            for card in self.metric_cards:
                card.setFixedHeight(104 if dense else 128)
                card.layout().setContentsMargins(20, 12 if dense else 16, 18, 12 if dense else 16)
                set_prop_deep(card, "compact", dense)
            self.gauge.setScale(0.8 if dense else 1.0)
            self.progress_layout.setContentsMargins(22, 14 if dense else 18, 22, 16 if dense else 20)
            self.progress_layout.setSpacing(10 if dense else 14)
            QTimer.singleShot(30, self._fit_top_pane)
        if old is None or old[2] != compact:
            for btn, (icon, label) in self._toolbar_buttons.items():
                btn.setText("" if compact else label)
                btn.setMinimumWidth(42 if compact else 0)
            refresh_icons()
        if old is None or old[1] != narrow:
            self.settings_button.setVisible(narrow)
            if narrow:  # the toolbar card moves above the content so the Settings button stays reachable
                self.narrow_toolbar_lay.addWidget(self.toolbar)
                self.narrow_toolbar_host.setVisible(True)
                self._panel_open_narrow = False
                self.settings_button.setChecked(False)
                self._show_narrow_panel(False)
            else:
                self.right_lay.insertWidget(0, self.toolbar)
                self.narrow_toolbar_host.setVisible(False)
                self.settings_scroll.setMaximumWidth(620)
                self.right_col.setVisible(True)
                self.settings_scroll.setVisible(True)
                self._restore_left_width()
        self._apply_metric_cols()

    def _apply_metric_cols(self) -> None:
        if self._tier is None:
            return
        cols = 4 if (self._tier[4] or self._tier[1]) else 2  # 2 x 2 only for mid-width windows
        if cols == self._cols:
            return
        self._cols = cols
        grid = self.metrics_grid
        for card in self.metric_cards:
            grid.removeWidget(card)
        for i in range(4):
            grid.setColumnStretch(i, 0)
        for i, card in enumerate(self.metric_cards):
            grid.addWidget(card, i // cols, i % cols)
            card.show()
        for i in range(cols):
            grid.setColumnStretch(i, 1)
        QTimer.singleShot(30, self._fit_top_pane)

    def _fit_top_pane(self) -> None:
        """Run only after a breakpoint change: make sure the top pane is not smaller than its content."""
        lay = self.top_pane.layout()
        lay.invalidate()
        lay.activate()
        need = self.top_pane.minimumSizeHint().height()
        sizes = self.vsplit.sizes()
        if len(sizes) == 2 and sizes[0] < need and sum(sizes) > need:
            self.vsplit.setSizes([need, sum(sizes) - need])

    def _show_narrow_panel(self, open_: bool) -> None:
        """Narrow mode: the settings panel replaces the right-hand content while open."""
        self.settings_scroll.setMaximumWidth(16777215 if open_ else 620)
        self.settings_scroll.setVisible(open_)
        self.right_col.setVisible(not open_)

    def _toggle_settings_panel(self) -> None:
        open_ = self.settings_button.isChecked()
        self._panel_open_narrow = open_
        self._show_narrow_panel(open_)

    def _on_hsplit_moved(self, pos: int, index: int) -> None:
        if self.settings_scroll.isVisible():
            self._left_width = max(280, self.settings_scroll.width())

    def _restore_left_width(self) -> None:
        total = self.hsplit.width()
        lw = min(self._left_width, max(280, total - 440))
        self.hsplit.setSizes([lw, max(1, total - lw)])

    # ---------------------------------------------------------------- layout
    def _reset_layout(self) -> None:
        total_w = self.hsplit.width()
        if self.settings_scroll.isVisible():
            self._left_width = DEFAULT_LEFT_WIDTH
            lw = min(DEFAULT_LEFT_WIDTH, max(280, total_w - 440))
            self.hsplit.setSizes([lw, max(1, total_w - lw)])
        total_h = self.vsplit.height()
        top = min(self.top_pane.sizeHint().height(), max(1, total_h - 160))
        self.vsplit.setSizes([top, max(1, total_h - top)])

    def _restore_layout(self) -> None:
        s = self.qsettings
        geo = s.value("geometry")
        try:
            geo_ok = bool(geo) and bool(self.restoreGeometry(geo))
        except Exception:
            geo_ok = False
        if not geo_ok:
            self.resize(1280, 840)
        hs, vs = s.value("splitterH"), s.value("splitterV")
        ok = False
        try:
            if hs and vs:
                h_ok = bool(self.hsplit.restoreState(hs))
                v_ok = bool(self.vsplit.restoreState(vs))
                ok = h_ok and v_ok  # if either failed, _layout_saved stays False -> BOTH reset to defaults on first show
        except Exception:
            ok = False
        self.hsplit.setHandleWidth(6)
        self.vsplit.setHandleWidth(6)
        self._layout_saved = ok
        if ok:
            sizes = self.hsplit.sizes()
            if sizes and sizes[0] >= 280:
                self._left_width = sizes[0]

    def _save_layout(self) -> None:
        s = self.qsettings
        s.setValue("geometry", self.saveGeometry())
        s.setValue("splitterH", self.hsplit.saveState())
        s.setValue("splitterV", self.vsplit.saveState())
        s.setValue("themeMode", self._theme_mode)
        s.setValue("reduceMotion", REDUCE_MOTION)
        self._persist_backdrop()

    # ------------------------------------------------------------------ bridge
    def _connect_bridge(self) -> None:
        b = self.bridge
        b.log.connect(self._write_log)
        b.progress.connect(self._on_progress)
        b.captcha.connect(self._on_captcha)
        b.paused.connect(self._on_paused)
        b.done.connect(self._finish_run)
        b.error.connect(self._on_error)
        b.update_result.connect(self._on_update_result)
        b.dl_progress.connect(self._on_dl_progress)
        b.dl_finished.connect(self._on_dl_finished)

    # ----------------------------------------------------------------- status
    def _set_status(self, text: str, kind: str = "idle") -> None:
        self.status_badge.setText(text)
        set_prop(self.status_badge, "state", kind)
        self.status_text.setText(f"●  {text}")
        set_prop(self.status_text, "state", kind)
        if hasattr(self, "progress_bar"):
            self._refresh_run_visuals()

    def _refresh_run_visuals(self) -> None:
        """Window title and taskbar progress follow the run state."""
        self._update_title()

    def _set_stage(self, text: str) -> None:
        """The progress card shows a compact status chip; the detailed stage is in its tooltip and the message line."""
        low = text.strip().lower()
        known = {"idle": "idle", "complete": "ok", "stopped": "warn", "stopping": "warn",
                 "no products": "warn", "error": "error", "starting": "running"}
        if low in known:
            label, state = text, known[low]
        else:
            label, state = "In progress", "running"
        self.stage_lbl.setText(label)
        self.stage_lbl.setToolTip(text)
        set_prop(self.stage_lbl, "state", state)

    def _show_percent(self, pct: float, animate: bool = True) -> None:
        self.progress_bar.setValue(int(max(0.0, min(100.0, pct)) * 10))
        self.gauge.setPercent(pct, animate)

    def _update_title(self) -> None:
        if self.working and (self.paused or self.captcha_waiting):
            title = f"Paused · {APP_NAME}"
        elif self.working:
            title = f"{int(self.last_percent)}% · {APP_NAME}"
        else:
            title = APP_NAME
        if self.windowTitle() != title:
            self.setWindowTitle(title)
        self._update_taskbar()

    def _update_taskbar(self, error: bool = False) -> None:
        if sys.platform != "win32" or not self.isVisible():
            return
        tb = self._taskbar
        hwnd = int(self.winId())
        if error:
            tb.set(hwnd, tb.ERROR, 100.0)
            QTimer.singleShot(6000, lambda: tb.set(hwnd, tb.NONE))
        elif self.working and (self.paused or self.captcha_waiting):
            tb.set(hwnd, tb.PAUSED, self.last_percent)
        elif self.working:
            tb.set(hwnd, tb.NORMAL, self.last_percent)
        else:
            tb.set(hwnd, tb.NONE)

    def _update_kw_chip(self) -> None:
        n = len(parse_keywords(self.brand_edit.toPlainText()))
        self.kw_chip.setText(f"{n} keyword{'s' if n != 1 else ''}" if n else "No keywords")
        set_prop(self.kw_chip, "state", "ok" if n else "empty")

    def _check_outdir(self) -> None:
        ok = self._dir_writable(self.outdir_edit.text().strip())
        self.outdir_hint.setVisible(not ok)
        self.outdir_edit.setProperty("invalid", not ok)
        self.outdir_edit.style().unpolish(self.outdir_edit)
        self.outdir_edit.style().polish(self.outdir_edit)

    @staticmethod
    def _dir_writable(path: str) -> bool:
        if not path:
            return False
        p = Path(os.path.expanduser(path))
        try:
            while not p.exists():
                if p.parent == p:
                    return False
                p = p.parent
            return p.is_dir() and os.access(p, os.W_OK | os.X_OK)
        except OSError:
            return False

    def _update_steps(self, active: int, all_done: bool = False) -> None:
        for index, chip in enumerate(self.step_chips):
            if all_done or index < active:
                chip.setState("done")
            elif index == active:
                chip.setState("active")
            else:
                chip.setState("idle")

    # --------------------------------------------------------------- settings
    def _browse_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose output folder", self.outdir_edit.text() or str(Path.home()))
        if chosen:
            self.outdir_edit.setText(chosen)

    def _reset_defaults(self) -> None:
        self.platform_combo.setCurrentText(DEFAULT_PLATFORM)
        self.mode_combo.setCurrentIndex(0)
        self.asin_edit.clear()
        self._apply_mode()
        self.brand_edit.setPlainText(DEFAULT_BRAND_NAME)
        self.zip_edit.setText(DEFAULT_ZIP_CODE)
        self.pages_spin.setValue(int(DEFAULT_PAGES))
        self.max_pdp_spin.setValue(int(DEFAULT_MAX_PDP))
        self.outdir_edit.setText(DEFAULT_OUTPUT_DIR)
        self.outdir_edit.setCursorPosition(0)
        self.filter_switch.setChecked(DEFAULT_FILTER_BY_BRAND)
        self.strict_switch.setChecked(DEFAULT_STRICT_BRAND_MATCH)
        self.headless_switch.setChecked(DEFAULT_HEADLESS)

    def _load_settings(self) -> None:
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(data, dict) or not data.get("remember"):
            return
        self.remember_switch.setChecked(True)
        if data.get("platform") in PLATFORMS:
            self.platform_combo.setCurrentText(data["platform"])
        if "brand" in data:
            self.brand_edit.setPlainText(str(data["brand"]))
        if "asins" in data:
            self.asin_edit.setPlainText(str(data["asins"]))
        self.mode_combo.setCurrentIndex(1 if data.get("mode") == "asin" else 0)
        self._apply_mode()
        for key, edit in (("zip", self.zip_edit), ("outdir", self.outdir_edit)):
            if key in data:
                edit.setText(str(data[key]))
                edit.setCursorPosition(0)
        for key, spin in (("pages", self.pages_spin), ("max_pdp", self.max_pdp_spin)):
            if key in data:
                try:
                    spin.setValue(int(str(data[key]).strip()))
                except ValueError:
                    pass
        for key, sw in (("filter", self.filter_switch), ("strict", self.strict_switch), ("headless", self.headless_switch)):
            if key in data:
                sw.setChecked(bool(data[key]))

    def _save_settings(self) -> None:
        try:
            if self.remember_switch.isChecked():
                SETTINGS_FILE.write_text(json.dumps({
                    "remember": True,
                    "platform": self.platform_combo.currentText(),
                    "brand": self.brand_edit.toPlainText().strip(),
                    "mode": "asin" if self._is_asin_mode() else "keyword",
                    "asins": self.asin_edit.toPlainText().strip(),
                    "zip": self.zip_edit.text(),
                    "pages": str(self.pages_spin.value()),
                    "max_pdp": str(self.max_pdp_spin.value()),
                    "outdir": self.outdir_edit.text(),
                    "filter": self.filter_switch.isChecked(),
                    "strict": self.strict_switch.isChecked(),
                    "headless": self.headless_switch.isChecked(),
                }, indent=2), encoding="utf-8")
            elif SETTINGS_FILE.exists():
                SETTINGS_FILE.write_text(json.dumps({"remember": False}), encoding="utf-8")
        except Exception:
            pass

    # ------------------------------------------------------------ backdrop
    def _load_backdrop_settings(self) -> None:
        q = self.qsettings
        mode = str(q.value("backdropMode", "default"))
        self._backdrop_path = str(q.value("backdropPath", ""))
        if mode == "custom" and not (self._backdrop_path and os.path.exists(self._backdrop_path)):
            mode = "default"
        pct = q.value("backdropOpacity", None)
        try:
            pct = int(pct) if pct is not None else None
        except (TypeError, ValueError):
            pct = None
        self.backdrop_combo.setCurrentIndex({"default": 0, "custom": 1, "none": 2}.get(mode, 0))
        self.backdrop_slider.setValue(pct if pct is not None else (22 if PAL["name"] == "Dark" else 14))
        self._backdrop_opacity_set = pct is not None
        self.backdrop_value.setText(f"{self.backdrop_slider.value()}%")
        # Older versions stored only "left" / "right" in backdropPos.
        pos = str(q.value("backdropPos", "bottom-right"))
        pos = {"left": "bottom-left", "right": "bottom-right"}.get(pos, pos)
        style = dict(BACKDROP_STYLE_DEFAULTS, position=pos)
        raw = q.value("backdropStyle", "")
        try:
            saved = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            saved = {}
        if isinstance(saved, dict):
            style.update({k: v for k, v in saved.items() if k in BACKDROP_STYLE_DEFAULTS and k != "position"})
        self._set_backdrop_style(style)

    def _backdrop_style(self) -> dict[str, Any]:
        return {
            "position": self.backdrop_pos.currentData() or "bottom-right",
            "fit": self.backdrop_fit.currentData() or "fit",
            "size": self.backdrop_size.value(),
            "blur": self.backdrop_blur.value(),
            "gray": self.backdrop_gray.isChecked(),
            "flip": self.backdrop_flip.isChecked(),
            "area": self.backdrop_area.currentData() or "log",
        }

    def _set_backdrop_style(self, style: dict[str, Any]) -> None:
        """Show ``style`` in the controls without triggering a repaint per control."""
        widgets = (self.backdrop_pos, self.backdrop_fit, self.backdrop_area, self.backdrop_size,
                   self.backdrop_blur, self.backdrop_gray, self.backdrop_flip)
        for w in widgets:
            w.blockSignals(True)
        try:
            for c, key in ((self.backdrop_pos, "position"), (self.backdrop_fit, "fit"), (self.backdrop_area, "area")):
                i = c.findData(style.get(key))
                c.setCurrentIndex(i if i >= 0 else c.findData(BACKDROP_STYLE_DEFAULTS[key]))
            for s, key in ((self.backdrop_size, "size"), (self.backdrop_blur, "blur")):
                try:
                    s.setValue(int(style.get(key, BACKDROP_STYLE_DEFAULTS[key])))
                except (TypeError, ValueError):
                    s.setValue(int(BACKDROP_STYLE_DEFAULTS[key]))
            self.backdrop_gray.setChecked(str(style.get("gray")).lower() in ("true", "1"))
            self.backdrop_flip.setChecked(str(style.get("flip")).lower() in ("true", "1"))
        finally:
            for w in widgets:
                w.blockSignals(False)
        self.backdrop_size_value.setText(f"{self.backdrop_size.value()}%")
        self.backdrop_blur_value.setText("Off" if self.backdrop_blur.value() == 0 else str(self.backdrop_blur.value()))

    def _reset_backdrop_style(self) -> None:
        self._set_backdrop_style(BACKDROP_STYLE_DEFAULTS)
        self._backdrop_opacity_set = False
        self.qsettings.remove("backdropOpacity")
        self.backdrop_slider.blockSignals(True)
        self.backdrop_slider.setValue(22 if PAL["name"] == "Dark" else 14)
        self.backdrop_slider.blockSignals(False)
        self.backdrop_value.setText(f"{self.backdrop_slider.value()}%")
        self._apply_backdrop()

    def _apply_backdrop(self, persist: bool = True) -> None:
        mode = ("default", "custom", "none")[self.backdrop_combo.currentIndex()]
        pct = self.backdrop_slider.value() if self._backdrop_opacity_set else None
        style = self._backdrop_style()
        side = "left" if style["position"].endswith("left") else "right"
        ok = self.tabs_card.configure(mode, self._backdrop_path if mode == "custom" else "", pct, side, style)
        if not ok:
            self.backdrop_combo.blockSignals(True)
            self.backdrop_combo.setCurrentIndex(2)
            self.backdrop_combo.blockSignals(False)
            mode = "none"
        on = mode != "none"
        for w in (self.backdrop_slider, self.backdrop_pos, self.backdrop_fit, self.backdrop_area,
                  self.backdrop_blur, self.backdrop_gray, self.backdrop_flip, self.backdrop_reset):
            w.setEnabled(on)
        self.backdrop_size.setEnabled(on and style["fit"] == "fit")
        self.backdrop_pos.setEnabled(on and style["fit"] == "fit")
        self._backdrop_prev = self.backdrop_combo.currentIndex()
        if persist:
            self._persist_backdrop()

    def _persist_backdrop(self) -> None:
        if self._backdrop_loading:
            return
        self._bd_save_timer.stop()
        q = self.qsettings
        q.setValue("backdropMode", ("default", "custom", "none")[self.backdrop_combo.currentIndex()])
        q.setValue("backdropPath", self._backdrop_path)
        style = self._backdrop_style()
        q.setValue("backdropPos", style["position"])
        q.setValue("backdropStyle", json.dumps(style))
        if self._backdrop_opacity_set:
            q.setValue("backdropOpacity", self.backdrop_slider.value())

    def _on_backdrop_mode(self, index: int) -> None:
        if self._backdrop_loading:
            return
        if index == 1:
            start = os.path.dirname(self._backdrop_path) if self._backdrop_path else str(Path.home())
            path, _ = QFileDialog.getOpenFileName(
                self, "Choose backdrop image", start, "Images (*.png *.jpg *.jpeg *.webp *.svg);;All files (*.*)")
            if not path:  # cancelled: go back to whatever was active before, not to "Default"
                self.backdrop_combo.blockSignals(True)
                self.backdrop_combo.setCurrentIndex(self._backdrop_prev)
                self.backdrop_combo.blockSignals(False)
                return
            else:
                self._backdrop_path = path
        self._apply_backdrop()

    def _on_backdrop_changed(self, *_: Any) -> None:
        if self._backdrop_loading:
            return
        sender = self.sender()
        is_slider = isinstance(sender, QSlider)
        if sender is self.backdrop_slider:
            self._backdrop_opacity_set = True
        self.backdrop_value.setText(f"{self.backdrop_slider.value()}%")
        self._apply_backdrop(persist=not is_slider)
        if is_slider and not sender.isSliderDown():
            self._bd_save_timer.start()  # keyboard / wheel: save shortly after the last change

    def set_backdrop(self, mode: str, path: str = "") -> None:
        """Programmatic API (used by tests): mode is default / custom / none."""
        self._backdrop_path = path or self._backdrop_path
        self.backdrop_combo.blockSignals(True)  # no file dialog for programmatic changes
        self.backdrop_combo.setCurrentIndex({"default": 0, "custom": 1, "none": 2}[mode])
        self.backdrop_combo.blockSignals(False)
        self._apply_backdrop()

    def _lock_settings(self, locked: bool) -> None:
        for w in self.setting_widgets:
            w.setEnabled(not locked)
        if not locked:
            self._apply_mode(locked=False)

    def _is_asin_mode(self) -> bool:
        return self.mode_combo.currentIndex() == 1

    def _apply_mode(self, locked: bool | None = None) -> None:
        asin = self._is_asin_mode()
        if locked is None:
            locked = bool(getattr(self, "working", False))
        self.keyword_box.setVisible(not asin)
        self.asin_box.setVisible(asin)
        for w in (self.pages_spin, self.max_pdp_spin, self.filter_switch, self.strict_switch):
            w.setEnabled(not asin and not locked)
        self._update_asin_chip()

    def _update_asin_chip(self) -> None:
        n = len(parse_asin_input(self.asin_edit.toPlainText()))
        self.asin_chip.setText(f"{n} ASIN{'s' if n != 1 else ''}" if n else "No ASINs")
        set_prop(self.asin_chip, "state", "ok" if n else "empty")

    def _import_asin_file(self) -> None:
        start = getattr(self, "_last_import_dir", "") or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, "Import ASIN list", start, "Excel or CSV (*.xlsx *.xlsm *.csv);;All files (*.*)")
        if not path:
            return
        self._last_import_dir = os.path.dirname(path)
        try:
            items = load_asin_file(path)
        except Exception as exc:
            QMessageBox.warning(self, "Could not import file", str(exc))
            return
        if not items:
            QMessageBox.warning(
                self, "No ASINs found",
                "No ASINs were found in this file. It needs an ASIN or Links column.")
            return
        self.asin_edit.setPlainText("\n".join((it.get("URL") or it.get("ASIN") or "") for it in items))
        self._write_log(f"Imported {len(items)} ASIN(s) from {os.path.basename(path)}.", "info")

    def _read_config(self) -> dict[str, Any] | None:
        asin_mode = self._is_asin_mode()
        raw_brand = "" if asin_mode else self.brand_edit.toPlainText().strip()
        keywords = [] if asin_mode else parse_keywords(raw_brand)
        asin_items = parse_asin_input(self.asin_edit.toPlainText()) if asin_mode else []
        outdir = self.outdir_edit.text().strip()
        zip_code = self.zip_edit.text().strip()
        if asin_mode:
            if not asin_items:
                QMessageBox.warning(
                    self, "Missing ASINs",
                    "Paste at least one ASIN or Amazon product link, or import an Excel/CSV file.")
                return None
        elif not keywords:
            QMessageBox.warning(self, "Missing search terms", "Enter at least one brand or search phrase.")
            return None
        pages = self.pages_spin.value()
        max_pdp = self.max_pdp_spin.value()
        if not outdir:
            QMessageBox.warning(self, "Missing output folder", "Choose an output folder.")
            return None
        try:
            outdir = os.path.abspath(os.path.expanduser(outdir))
            os.makedirs(outdir, exist_ok=True)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Output folder error", f"Cannot use this output folder:\n{exc}")
            return None
        return {
            "mode": "asin" if asin_mode else "keyword",
            "asin_items": asin_items,
            "platform": self.platform_combo.currentText(),
            "brand": raw_brand,
            "keywords": keywords,
            "zip": zip_code,
            "pages": pages,
            "max_pdp": max_pdp,
            "outdir": outdir,
            "filter_by_brand": self.filter_switch.isChecked(),
            "strict": self.strict_switch.isChecked(),
            "headless": self.headless_switch.isChecked(),
        }

    # ---------------------------------------------------------------- buttons
    def _sync_buttons(self) -> None:
        can_pause = self.working and not self.paused and not self.stopping and not self.captcha_waiting
        can_resume = self.working and (self.paused or self.captcha_waiting) and not self.stopping
        self.start_button.setEnabled(not self.working)
        self.pause_button.setEnabled(can_pause)
        self.resume_button.setEnabled(can_resume)
        self.stop_button.setEnabled(self.working and not self.stopping)
        self.act_start.setEnabled(not self.working)
        self.act_stop.setEnabled(self.working and not self.stopping)
        self.act_toggle_pause.setEnabled(can_pause or can_resume)
        self.act_toggle_pause.setText("Resume" if can_resume else "Pause")

    def _toggle_pause(self, *_: Any) -> None:
        if self.working and (self.paused or self.captcha_waiting):
            self._resume_run()
        else:
            self._pause_run()

    def _focus_settings(self) -> None:
        if self._tier and self._tier[1]:  # narrow: open the drawer
            if not self.settings_button.isChecked():
                self.settings_button.setChecked(True)
                self._toggle_settings_panel()
        (self.asin_edit if self._is_asin_mode() else self.brand_edit).setFocus()

    # -------------------------------------------------------------------- run
    def _start_run(self) -> None:
        if self.working:
            return
        config = self._read_config()
        if not config:
            return
        self._save_settings()
        if self._panel_open_narrow:  # narrow mode: bring the progress view back
            self.settings_button.setChecked(False)
            self._toggle_settings_panel()

        try:
            self.cancel_event = threading.Event()
            self.resume_event = threading.Event()
            self.pause_event = threading.Event()
            self.last_config = config
            self.close_after_run = False
            self._worker_dead_since = None
            self.working = True
            self.paused = False
            self.stopping = False
            self.captcha_waiting = False
            self.captcha_started = 0.0
            self.start_time = time.time()
            self.end_time = None
            self.paused_total = 0.0
            self.last_percent = 0.0
            self.warning_count = 0
            self.error_count = 0
            self._update_counter()
            self._clear_box("err")

            self.products_lbl.setValue(0, animate=False)
            self.variations_lbl.setValue(0, animate=False)
            self.rejected_lbl.setValue(0, animate=False)
            self.elapsed_lbl.setText("00:00:00")
            self.eta_lbl.setText("ETA calculating…")
            self._show_percent(0, animate=False)
            self._set_stage("Starting")
            self.message_lbl.setText("Starting browser…")
            self._update_steps(-1)
            self._summary_placeholder("Run in progress — the summary will appear here when it finishes.")
            self.tabs.setCurrentIndex(0)
            self._set_status("Running", "running")
            self._update_title()
            self._lock_settings(True)
            self._sync_buttons()
            self._write_log("Run started. The browser will open in a separate window unless headless mode is selected.", "info")

            self.worker = threading.Thread(target=self._worker_main, args=(config,), daemon=True)
            self.worker.start()
        except Exception:
            # Setup failed half-way: never leave the UI locked in a "running" state with no worker.
            self.working = False
            self.paused = False
            self.stopping = False
            self.captcha_waiting = False
            try:
                self._report_exc("start run")
                self._lock_settings(False)
                self._sync_buttons()
                self._set_status("Error", "error")
                self._update_title()
            except Exception:
                pass

    def _worker_main(self, config: dict[str, Any]) -> None:
        """Runs on the worker thread. Only emits signals; never touches widgets."""
        cancel_event, resume_event, pause_event = self.cancel_event, self.resume_event, self.pause_event
        bridge = self.bridge
        try:
            asin_items = config.get("asin_items") or None
            scraper = AmazonScraper(
                platform=config["platform"],
                zip_code=config["zip"],
                brands=None if asin_items else (config.get("keywords") or [config["brand"]]),
                asin_items=asin_items,
                outdir=config["outdir"],
                filter_by_brand=config["filter_by_brand"],
                strict=config["strict"],
                max_pdp=config["max_pdp"],
                headless=config["headless"],
                cancel_event=cancel_event,
                resume_event=resume_event,
                pause_event=pause_event,
                on_log=lambda msg, level="info": bridge.log.emit(str(msg), str(level)),
                on_progress=lambda stage, pct, msg, products, variations, rejected: bridge.progress.emit(
                    str(stage), float(pct), str(msg), int(products), int(variations), int(rejected)),
                on_captcha=lambda msg: bridge.captcha.emit(str(msg)),
                on_paused=lambda: bridge.paused.emit(),
            )

            original_delay = scraper.delay

            def delay_with_pause(lo: float = 1.0, hi: float = 2.5) -> None:
                if pause_event.is_set() and not cancel_event.is_set():
                    bridge.paused.emit()
                    while pause_event.is_set() and not cancel_event.is_set():
                        time.sleep(0.15)
                original_delay(lo, hi)

            scraper.delay = delay_with_pause  # type: ignore[method-assign]
            summary = scraper.run(config["pages"])
            bridge.done.emit(summary)
        except BaseException as exc:  # incl. SystemExit / KeyboardInterrupt: the thread must always report back
            bridge.error.emit(str(exc) or exc.__class__.__name__, traceback.format_exc())

    def _report_exc(self, where: str) -> None:
        """Send the exception being handled to the crash reporter (log + one non-blocking dialog)."""
        try:
            self._crash.report(*sys.exc_info(), where=where)
        except Exception:
            pass

    def _pause_run(self) -> None:
        if not self.working or self.paused or self.stopping or self.captcha_waiting:
            return  # (pausing while a CAPTCHA is open makes no sense: use Resume once it is solved)
        self.paused = True
        self.pause_started = time.time()
        self.pause_event.set()
        self._set_status("Pausing…", "warn")
        self._update_title()
        self._write_log("Pause requested. The scraper will hold after its current browser action finishes.", "info")
        self._sync_buttons()

    def _resume_run(self) -> None:
        if not self.working or self.stopping:
            return
        if self.captcha_waiting:
            self._end_captcha_wait()
            self.captcha_waiting = False
            self.resume_event.set()
            self._write_log("Resume requested. Checking whether the CAPTCHA has cleared…", "info")
        if self.paused:
            self.paused = False
            self.paused_total += time.time() - self.pause_started
            self.pause_event.clear()
            self._write_log("Resumed.", "info")
        self._set_status("Running", "running")
        self._sync_buttons()
        self._update_title()

    def _stop_run(self) -> None:
        if not self.working or self.stopping:
            return
        answer = QMessageBox.question(
            self, "Stop scraper",
            "Stop after the current browser action and save any available partial results?")
        if answer != QMessageBox.Yes:
            return
        if not self.working:
            return
        self.stopping = True
        if self.paused:
            self.paused = False
            self.paused_total += time.time() - self.pause_started
        self._end_captcha_wait()
        self.cancel_event.set()
        self.resume_event.set()
        self.pause_event.clear()
        self._force_timer.start()
        self._set_status("Stopping…", "warn")
        self._set_stage("Stopping")
        self.message_lbl.setText("Stop requested; waiting for the current browser action to finish…")
        self._write_log("Stop requested.", "warning")
        self._sync_buttons()

    # ----------------------------------------------------------------- events
    def _on_captcha(self, msg: str) -> None:
        if self.working and not self.stopping:
            if not self.captcha_waiting and not self.paused:  # (paused time is already excluded)
                self.captcha_started = time.time()
            self.captcha_waiting = True
            self._set_status("CAPTCHA required", "warn")
            self.message_lbl.setText("CAPTCHA detected — solve it in the browser window, then click Resume.")
            self._sync_buttons()
            self._notify_attention("CAPTCHA required — solve it in the browser, then click Resume.", tray=False)

    def _on_paused(self) -> None:
        if self.working and self.paused and not self.stopping:
            self._set_status("Paused", "warn")
            self.message_lbl.setText("Paused. Click Resume to continue.")
            self._update_title()

    def _on_error(self, error: str, trace: str) -> None:
        self._write_log(f"Fatal error: {error}", "error")
        self._write_log(trace, "error")
        self.tabs.setCurrentIndex(1)
        self._finish_run({
            "status": "error",
            "products": self.products_lbl.target(),
            "variations": self.variations_lbl.target(),
            "rejected": self.rejected_lbl.target(),
            "error": error,
        })

    @staticmethod
    def _to_int(value: str) -> int:
        try:
            return int(value)
        except ValueError:
            return 0

    def _on_progress(self, stage: str, pct: float, message: str, products: int, variations: int, rejected: int) -> None:
        self.last_percent = pct
        self._set_stage(stage)
        self.message_lbl.setText(message)
        self._show_percent(pct)
        self.products_lbl.setValue(products)
        self.variations_lbl.setValue(variations)
        self.rejected_lbl.setValue(rejected)
        self._update_title()
        for name, idx in STAGE_INDEX.items():
            if name in stage:
                self._update_steps(idx)
                break
        if stage == "Complete" or "Complete" in stage:
            self._update_steps(len(STEPS), all_done=True)

    # ------------------------------------------------------------ time / ETA
    def _elapsed(self) -> float:
        if not self.start_time:
            return 0.0
        now = self.end_time if self.end_time is not None else time.time()
        paused_now = (now - self.pause_started) if self.paused else 0.0
        if self.captcha_waiting and self.captcha_started:  # time spent waiting for the user to solve a CAPTCHA
            paused_now += now - self.captcha_started
        return max(0.0, now - self.start_time - self.paused_total - paused_now)

    def _end_captcha_wait(self) -> None:
        """Move the CAPTCHA wait that is in progress (if any) into paused_total."""
        if self.captcha_started:
            self.paused_total += time.time() - self.captcha_started
            self.captcha_started = 0.0

    @staticmethod
    def _clock(seconds: float) -> str:
        total = int(seconds)
        return f"{total // 3600:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}"

    @staticmethod
    def _human(seconds: float) -> str:
        total = int(seconds)
        hours, minutes, secs = total // 3600, (total % 3600) // 60, total % 60
        if hours:
            return f"{hours}h {minutes:02d}m {secs:02d}s"
        if minutes:
            return f"{minutes}m {secs:02d}s"
        return f"{secs}s"

    def _check_worker_alive(self) -> None:
        """Watchdog: a worker thread that died without emitting done/error must not leave the UI locked."""
        w = self.worker
        if not self.working or w is None or w.is_alive():
            self._worker_dead_since = None
            return
        now = time.monotonic()
        if self._worker_dead_since is None:  # grace period: its final done/error signal may still be queued
            self._worker_dead_since = now
        elif now - self._worker_dead_since >= 1.0:
            self._worker_dead_since = None
            self._on_error("The scraping engine stopped unexpectedly.", "The worker thread exited without a result.")

    def _tick(self) -> None:
        self._check_worker_alive()
        if not self.working or self.isMinimized() or not self.isVisible():
            return
        elapsed = self._elapsed()
        self.elapsed_lbl.setText(self._clock(elapsed))
        if self.paused:
            self.eta_lbl.setText("Paused")
        elif self.captcha_waiting and not self.stopping:
            self.eta_lbl.setText("Waiting for CAPTCHA")
        elif self.last_percent >= 5:
            remaining = elapsed * (100 - self.last_percent) / self.last_percent
            self.eta_lbl.setText(f"ETA ≈ {self._human(remaining)}")
        else:
            self.eta_lbl.setText("ETA calculating…")

    # ------------------------------------------------------------------- logs
    def _line_html(self, ts: str, message: str, level: str, prefix: str) -> str:
        color = {
            "info": PAL["log_info"], "success": PAL["success_fg"],
            "warning": PAL["warning_fg"], "error": PAL["danger_fg"],
        }.get(level, PAL["log_info"])
        body = html.escape(prefix + message).replace("  ", "&nbsp; ").replace("\n", "<br>")
        return (f'<span style="color:{PAL["log_time"]}">{ts}</span>&nbsp;&nbsp;'
                f'<span style="color:{color}">{body}</span>')

    def _append(self, key: str, message: str, level: str, prefix: str = "") -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self._entries[key].append((ts, message, level, prefix))
        if key == "log" and not self._entry_matches((ts, message, level, prefix)):
            return
        box = self.log_edit if key == "log" else self.error_edit
        bar = box.verticalScrollBar()
        stick = bar.value() >= bar.maximum() - 4
        box.appendHtml(self._line_html(ts, message, level, prefix))
        if stick:
            bar.setValue(bar.maximum())

    def _rerender_logs(self) -> None:
        if not hasattr(self, "log_edit"):
            return
        for key, box in (("log", self.log_edit), ("err", self.error_edit)):
            box.setUpdatesEnabled(False)
            box.clear()
            for entry in self._entries[key]:
                if key == "log" and not self._entry_matches(entry):
                    continue
                ts, msg, level, prefix = entry
                box.appendHtml(self._line_html(ts, msg, level, prefix))
            box.verticalScrollBar().setValue(box.verticalScrollBar().maximum())
            box.setUpdatesEnabled(True)

    def _entry_matches(self, entry: tuple) -> bool:
        _ts, msg, level, prefix = entry
        if self._log_filter_level != "all" and level != self._log_filter_level:
            return False
        needle = self._log_filter_text
        return not needle or needle in (prefix + msg).lower()

    def _set_level_filter(self, key: str) -> None:
        self._log_filter_level = key
        self._rerender_logs()

    def _apply_log_filter(self) -> None:
        self._log_filter_text = self.log_filter.text().strip().lower()
        self._rerender_logs()

    def _on_tab_changed(self, index: int) -> None:
        for w in self.filter_widgets:  # disabled (not hidden) so the card never changes height
            w.setEnabled(index == 0)

    def _current_log_box(self) -> QPlainTextEdit:
        return self.error_edit if self.tabs.currentIndex() == 1 else self.log_edit

    def _copy_log(self) -> None:
        QApplication.clipboard().setText(self._current_log_box().toPlainText())
        self.copy_btn.setText("Copied ✓")
        QTimer.singleShot(1200, lambda: self.copy_btn.setText("Copy"))

    def _write_log(self, message: str, level: str = "info") -> None:
        level = level if level in {"info", "success", "warning", "error"} else "info"
        self._append("log", message, level)
        if level == "warning":
            self.warning_count += 1
            self._append("err", message, level, "[WARN]   ")
            self._update_counter()
        elif level == "error":
            self.error_count += 1
            self._append("err", message, level, "[ERROR]  ")
            self._update_counter()

    def _update_counter(self) -> None:
        text = f"Warnings {self.warning_count}   ·   Errors {self.error_count}"
        self.counter_lbl.setText(text)
        self.status_counter.setText(text)

    def _clear_box(self, key: str) -> None:
        self._entries[key].clear()
        (self.log_edit if key == "log" else self.error_edit).clear()

    def _clear_logs(self) -> None:
        self._clear_box("log")
        self._clear_box("err")
        self.warning_count = 0
        self.error_count = 0
        self._update_counter()

    def _save_log(self) -> None:
        default_name = f"scraper_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        start = str(Path(self.outdir_edit.text() or str(Path.home())) / default_name)
        path, _ = QFileDialog.getSaveFileName(self, "Save activity log", start, "Text file (*.txt);;All files (*.*)")
        if not path:
            return
        try:
            Path(path).write_text(self.log_edit.toPlainText(), encoding="utf-8")
            self._write_log(f"Log saved: {path}", "success")
        except OSError as exc:
            QMessageBox.critical(self, "Could not save log", str(exc))

    # ---------------------------------------------------------------- finish
    def _finish_run(self, summary: dict[str, Any]) -> None:
        if not self.working:  # e.g. a late done/error after the watchdog already ended the run
            return
        if self.paused:
            self.paused_total += time.time() - self.pause_started
        self._end_captcha_wait()
        self.end_time = time.time()
        self.working = False
        self.paused = False
        self.stopping = False
        self.captcha_waiting = False
        self._force_timer.stop()
        self.pause_event.clear()
        self._lock_settings(False)
        self._sync_buttons()

        elapsed = self._elapsed()
        status = summary.get("status", "error")
        try:  # presentation only: a bad summary must not skip the visuals refresh / run log / close-after-run below
            self.elapsed_lbl.setText(self._clock(elapsed))
            self.products_lbl.setValue(int(summary.get("products", 0) or 0))
            self.variations_lbl.setValue(int(summary.get("variations", 0) or 0))
            self.rejected_lbl.setValue(int(summary.get("rejected", 0) or 0))

            if status == "complete":
                self._set_status("Completed", "ok")
                self._set_stage("Complete")
                self.message_lbl.setText("Completed successfully.")
                self._show_percent(100)
                self.eta_lbl.setText("Finished")
                self._update_steps(len(STEPS), all_done=True)
                self._write_log("Run completed successfully.", "success")
                self.status_badge.pulse_once()
            elif status == "cancelled":
                self._set_status("Stopped", "warn")
                self._set_stage("Stopped")
                self.message_lbl.setText("Run stopped. Any available partial results have been saved.")
                self.eta_lbl.setText("Stopped")
                self._write_log("Run stopped; partial output may be available in the output folder.", "warning")
            elif status == "no_products":
                self._set_status("No products", "warn")
                self._set_stage("No products")
                self.message_lbl.setText(
                    "No product pages could be captured. Check the ASINs and the Errors & warnings tab."
                    if self._summary_is_asin(summary)
                    else "No products were found. Check the search phrase and diagnostic HTML.")
                self.eta_lbl.setText("Finished")
                self._write_log("No products found.", "warning")
            else:
                self._set_status("Error", "error")
                self._set_stage("Error")
                self.message_lbl.setText("Run ended with an error. Review the Errors & warnings tab.")
                self.eta_lbl.setText("Stopped")

            output_files = summary.get("output_files", [])
            if output_files:
                for item in output_files:
                    fpath = item.get("file", "")
                    kw = item.get("keyword", "")
                    if fpath:
                        self._write_log(f"Workbook for '{kw}': {fpath}", "success")
            else:
                if summary.get("products_file"):
                    self._write_log(f"Products workbook: {summary['products_file']}", "success")
                if summary.get("variations_file"):
                    self._write_log(f"Variations workbook: {summary['variations_file']}", "success")

            self._show_summary(summary, elapsed)
            if status != "error":
                self.tabs.setCurrentIndex(2)
        except Exception:
            self._report_exc("finish run")
        try:
            self._refresh_run_visuals()
        except Exception:
            self._report_exc("finish run (visuals)")
        try:
            self._save_run_log(summary)
            if status == "complete":
                self._play_sparkle()
                if self._summary_is_asin(summary):
                    self._notify_attention(f"Run completed — {summary.get('products', 0)} product pages captured")
                else:
                    self._notify_attention(
                        f"Run completed — {summary.get('products', 0)} products, {summary.get('variations', 0)} variation rows")
            elif status in ("error", "no_products"):
                self._notify_attention(
                    "Run ended with an error." if status == "error"
                    else ("No product pages could be captured." if self._summary_is_asin(summary) else "No products were found."),
                    tray=False)
                if status == "error":
                    self._update_taskbar(error=True)
        except Exception:
            self._report_exc("finish run (notify)")
        finally:
            if self.close_after_run:
                QTimer.singleShot(200, self.close)

    # ---------------------------------------------------------------- summary
    def _summary_is_asin(self, summary: dict[str, Any] | None = None) -> bool:
        mode = (summary or {}).get("mode") or (self.last_config or {}).get("mode")
        return mode == "asin"

    def _clear_summary(self) -> None:
        lay = self.summary_layout
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _summary_placeholder(self, text: str | None = None) -> None:
        self._clear_summary()
        if text is None:
            self.summary_layout.addWidget(EmptyNotice(
                "file-text", "No summary yet", "Ready when you are. Add keywords and press Start."), 1)
        else:
            lbl = wrapped_label(text, "muted")
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setContentsMargins(0, 40, 0, 40)
            self.summary_layout.addWidget(lbl)
            self.summary_layout.addStretch(1)

    def _show_summary(self, summary: dict[str, Any], elapsed: float) -> None:
        self._clear_summary()
        lay = self.summary_layout
        status = summary.get("status", "error")
        styles = {
            "complete": ("✓  Run completed successfully", "ok",
                         "All requested steps finished and the Excel files were saved."),
            "cancelled": ("■  Run stopped", "warn", "Partial results were saved where possible."),
            "no_products": ("!  No products were found", "warn",
                            "Check the search phrase, solve any CAPTCHA, or open the diagnostic HTML in the output folder."),
            "error": ("✕  The run ended with an error", "error", "Review the Errors & warnings tab for details."),
        }
        title, tone, subtitle = styles.get(status, styles["error"])

        banner = QFrame()
        self._banner = banner
        banner.setObjectName("banner")
        banner.setProperty("tone", tone)
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(16, 12, 16, 12)
        bl.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("bannerTitle")
        t.setProperty("tone", tone)
        bl.addWidget(t)
        bl.addWidget(wrapped_label(subtitle, "subtitle_text"))
        lay.addWidget(banner)

        grid_host = QWidget()
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setSpacing(8)
        stats = [
            ("Products collected", str(summary.get("products", 0))),
            ("Variation rows", str(summary.get("variations", 0))),
            ("Strictly rejected", str(summary.get("rejected", 0))),
            ("Duration", self._clock(elapsed)),
            ("Warnings", str(self.warning_count)),
            ("Errors", str(self.error_count)),
        ]
        for index, (label, value) in enumerate(stats):
            card = QFrame()
            card.setObjectName("statCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 8)
            cl.setSpacing(0)
            a = ElidedLabel(label)
            a.setObjectName("metricSub")
            b = ElidedLabel(value)
            b.setObjectName("metricValue")
            cl.addWidget(a)
            cl.addWidget(b)
            grid.addWidget(card, index // 3, index % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        lay.addWidget(grid_host)

        config = self.last_config
        if config:
            filters = []
            if config.get("filter_by_brand"):
                filters.append("brand-text filter")
            if config.get("strict"):
                filters.append("strict brand check")
            if self._summary_is_asin(summary):
                n_items = len(config.get("asin_items") or []) or int(summary.get("asins", 0) or 0)
                used = (
                    f"{config.get('platform', '')}  ·  ASIN list: {n_items} item(s)"
                    f"  ·  ZIP {config.get('zip', '') or '—'}"
                )
            else:
                used = (
                    f"{config.get('platform', '')}  ·  “{config.get('brand', '')}”  ·  ZIP {config.get('zip', '') or '—'}"
                    f"  ·  {config.get('pages', '')} search page(s)"
                    f"  ·  max product pages {config.get('max_pdp') or 'all'}"
                    f"  ·  filters: {', '.join(filters) if filters else 'none (other brands included)'}"
                )
            lay.addSpacing(6)
            head = QLabel("Settings used")
            head.setObjectName("rowTitle")
            lay.addWidget(head)
            lay.addWidget(wrapped_label(used, "muted"))

        lay.addSpacing(6)
        head = QLabel("Output workbooks")
        head.setObjectName("rowTitle")
        lay.addWidget(head)
        output_files = summary.get("output_files", [])
        if output_files:
            for item in output_files:
                kw = item.get("keyword", "")
                fpath = item.get("file", "")
                item_status = item.get("status", "")
                p_cnt = item.get("products", 0)
                v_cnt = item.get("variations", 0)
                status_note = f" [{item_status}]" if item_status and item_status != "complete" else ""
                if self._summary_is_asin(summary):
                    self._file_row(f"“{kw}” · {p_cnt} captured, {item.get('rejected', 0)} failed{status_note}", fpath)
                else:
                    self._file_row(f"“{kw}” · {p_cnt} products, {v_cnt} variation rows{status_note}", fpath)
        else:
            self._file_row("Products workbook", summary.get("products_file", ""))
            self._file_row("Variations workbook", summary.get("variations_file", ""))
        outdir = summary.get("outdir") or config.get("outdir", "")
        if outdir:
            self._file_row("Output folder", outdir, folder=True)
        lay.addStretch(1)

    def _file_row(self, label: str, path: str, folder: bool = False) -> None:
        row = QFrame()
        row.setObjectName("fileRow")
        hl = QHBoxLayout(row)
        hl.setContentsMargins(12, 8, 12, 8)
        hl.setSpacing(10)
        col = QVBoxLayout()
        col.setSpacing(0)
        title = ElidedLabel(label)
        title.setObjectName("rowTitle")
        sub = ElidedLabel(path or "Not created", Qt.ElideMiddle)
        sub.setObjectName("metricSub" if path else "hint")
        col.addWidget(title)
        col.addWidget(sub)
        hl.addLayout(col, 1)
        if path:
            btn = PrimaryButton("Open folder" if folder else "Open file")
            btn.setProperty("compact", True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, p=path: self._open_path(p))
            hl.addWidget(btn)
        self.summary_layout.addWidget(row)

    # ------------------------------------------------------------------ files
    def _open_path(self, path: str) -> None:
        try:
            open_path(path)
        except Exception as exc:
            QMessageBox.critical(self, "Could not open", str(exc))

    def _open_output_folder(self) -> None:
        path = os.path.abspath(os.path.expanduser(self.outdir_edit.text().strip() or DEFAULT_OUTPUT_DIR))
        try:
            os.makedirs(path, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, "Could not open", str(exc))
            return
        self._open_path(path)

    # ------------------------------------------------------------------ close
    def closeEvent(self, event: Any) -> None:  # noqa: N802
        if self.working and not self._session_ending:
            if self.stopping:  # a stop is already pending
                if self.close_after_run:
                    # second close while "stop then close" is pending: the worker may be hung
                    if self._confirm_force_quit():
                        self._force_quit()
                    event.ignore()
                    return
                # user pressed Stop earlier, now closes: default to the safe option (close once stopped)
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Question)
                box.setWindowTitle("Scraper is stopping")
                box.setText("The scraper is finishing its current step and saving partial results.")
                close_btn = box.addButton("Close when stopped", QMessageBox.AcceptRole)
                force_btn = box.addButton("Force quit now", QMessageBox.DestructiveRole)
                box.addButton(QMessageBox.Cancel)
                box.setDefaultButton(close_btn)
                box.exec()
                clicked = box.clickedButton()
                if not self.working:  # run ended while the dialog was open: close normally
                    QTimer.singleShot(0, self.close)
                elif clicked is close_btn:
                    self.close_after_run = True
                    self._set_status("Stopping before close…", "warn")
                elif clicked is force_btn and self._confirm_force_quit():
                    self._force_quit()
                event.ignore()
                return
            answer = QMessageBox.question(
                self, "Scraper is running",
                "Cancel the current run and close the application after it stops?")
            if self.working:
                if answer == QMessageBox.Yes and not self.stopping:
                    self.close_after_run = True
                    self.stopping = True
                    if self.paused:
                        self.paused = False
                        self.paused_total += time.time() - self.pause_started
                    self._end_captcha_wait()
                    self.cancel_event.set()
                    self.resume_event.set()
                    self.pause_event.clear()
                    self._force_timer.start()
                    self._set_status("Stopping before close…", "warn")
                    self._sync_buttons()
                event.ignore()
                return
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            # the run finished while the question was open and the user said Yes: close normally
        self._release_resources()
        event.accept()

    def _release_resources(self) -> None:
        """Save state and release everything that must not outlive the window (also used before an update restart)."""
        self._save_settings()
        self._save_layout()
        for t in (self._force_timer, self._bd_save_timer):
            t.stop()
        if self._tray is not None:
            self._tray.hide()
        if getattr(self, "single", None) is not None:
            self.single.close()
        self.engine.suspend("closing", True)

    def _confirm_force_quit(self) -> bool:
        if self._force_prompt_open:
            return False
        self._force_prompt_open = True
        try:
            answer = QMessageBox.question(
                self, "Force quit",
                "The scraper has not stopped yet. Force quit now?\n\nThe browser session may be left open and "
                "partial results that were not written yet will be lost.")
        finally:
            self._force_prompt_open = False
        return answer == QMessageBox.Yes and self.working

    def _force_quit(self) -> None:
        """Last resort when the worker never returns: save, release the tray / single-instance server, hard exit."""
        try:
            self._release_resources()
        except Exception:
            pass
        os._exit(0)

    def _on_force_timer(self) -> None:
        if self.working and self.stopping and self._confirm_force_quit():
            self._force_quit()

    def _on_commit_data(self, manager: Any = None) -> None:
        """Session end (Windows logoff / shutdown): stop the worker and save, but never veto the logoff."""
        self._session_ending = True
        self.cancel_event.set()
        self.resume_event.set()
        self.pause_event.clear()
        try:
            self._save_settings()
            self._save_layout()
        except Exception:
            pass

    # -------------------------------------------------- run log / attention
    def _save_run_log(self, summary: dict[str, Any]) -> None:
        """Auto-save the activity log to logs/run_YYYYmmdd_HHMMSS.txt (keep the last 30)."""
        try:
            d = log_dir()
            path = d / f"run_{datetime.now():%Y%m%d_%H%M%S}.txt"
            head = [f"{APP_NAME} {APP_VERSION} - run log", f"Status: {summary.get('status', '?')}",
                    (f"ASIN list: {len(self.last_config.get('asin_items') or [])} item(s)"
                     if self.last_config.get("mode") == "asin"
                     else f"Keywords: {self.last_config.get('brand', '')}"), ""]
            body = [f"{ts}  {prefix}{msg}" for ts, msg, _lvl, prefix in self._entries["log"]]
            path.write_text("\n".join(head + body), encoding="utf-8")
            self.last_run_log = path
            for old in sorted(d.glob("run_*.txt"))[:-RUN_LOGS_KEEP]:
                try:
                    old.unlink()
                except OSError:
                    pass
        except Exception:
            pass

    def _notify_attention(self, text: str, tray: bool = True) -> None:
        """Flash the taskbar button; show a tray balloon too when the window is not active."""
        if self.isActiveWindow():
            return
        try:
            QApplication.alert(self)
        except Exception:
            pass
        if not tray or not QSystemTrayIcon.isSystemTrayAvailable():
            return
        if self._tray is None:
            self._tray = QSystemTrayIcon(self.windowIcon() if not self.windowIcon().isNull() else QApplication.windowIcon(), self)
            self._tray.setToolTip(APP_NAME)
            self._tray.messageClicked.connect(self.bring_to_front)
            self._tray.activated.connect(lambda _r: self.bring_to_front())
        self._tray.show()
        self._tray.showMessage(APP_NAME, text, QSystemTrayIcon.Information, 8000)
        QTimer.singleShot(12000, lambda: self._tray.hide() if self._tray is not None else None)

    def bring_to_front(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        if self._tray is not None:
            self._tray.hide()

    def _play_sparkle(self) -> None:
        if REDUCE_MOTION or not self.isVisible() or self.isMinimized():
            return

        def go() -> None:
            banner = getattr(self, "_banner", None)
            try:
                if banner is None or not banner.isVisible() or self.tabs.currentIndex() != 2:
                    return
                c = banner.mapTo(self.tabs_card, banner.rect().center())
            except RuntimeError:
                return
            sp = SparkleOverlay(self.engine, self.tabs_card)
            sp.play(QPointF(c))

        QTimer.singleShot(80, go)

    def _on_crash(self, summary: str) -> None:
        if self.suppress_crash_dialog or self._crash_dialog_open:
            return
        self._crash_dialog_open = True
        try:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle(APP_NAME)
            box.setText("Something went wrong, but Brand Capture is still running.")
            box.setInformativeText(f"{summary}\n\nDetails were saved to the crash log.")
            open_btn = box.addButton("Open log folder", QMessageBox.ActionRole)
            box.addButton("Close", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is open_btn:
                self._open_path(str(log_dir()))
        finally:
            self._crash_dialog_open = False

    def _show_shortcuts(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Keyboard shortcuts")
        lay = QVBoxLayout(dlg)
        title = QLabel("Keyboard shortcuts")
        title.setObjectName("panelTitle")
        lay.addWidget(title)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(8)
        for i, (keys, what) in enumerate(SHORTCUTS):
            k = QLabel(keys)
            k.setObjectName("kwChip")
            what_lbl = QLabel(what.replace("&&", "&"))
            grid.addWidget(k, i, 0, Qt.AlignLeft)
            grid.addWidget(what_lbl, i, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        row = QHBoxLayout()
        row.addStretch(1)
        close = PrimaryButton("Close")
        close.clicked.connect(dlg.accept)
        row.addWidget(close)
        lay.addSpacing(8)
        lay.addLayout(row)
        dlg.exec()

    def _finalize_tab_order(self) -> None:
        """Settings top-to-bottom, then the toolbar."""
        order = [self.platform_combo, self.mode_combo, self.brand_edit, self.asin_edit, self.asin_import_btn, self.zip_edit, self.pages_spin, self.max_pdp_spin,
                 self.outdir_edit, *[w for w in self.setting_widgets if isinstance(w, (QPushButton, ToggleSwitch))],
                 self.start_button, self.pause_button, self.resume_button, self.stop_button,
                 self.open_folder_button, self.settings_button]
        seen: list[QWidget] = []
        for w in order:
            if w not in seen:
                seen.append(w)
        for a, b in zip(seen, seen[1:]):
            QWidget.setTabOrder(a, b)
        self._update_kw_chip()
        self._check_outdir()
        self._on_tab_changed(self.tabs.currentIndex())

    # ----------------------------------------------------------- auto-update
    def _startup_update_check(self) -> None:
        if app_updater is None:
            return
        try:
            if not app_updater.startup_check_due():
                return
        except Exception:
            return
        self._check_updates(manual=False)

    def _check_updates(self, manual: bool) -> None:
        if app_updater is None:
            if manual:
                QMessageBox.warning(self, "Check for updates", "The updater is not available in this build.")
            return
        if self._check_running:
            if manual:  # a check (e.g. the startup one) is already in flight: show its result the manual way
                self._manual_check_pending = True
                self.act_check_update.setEnabled(False)
                self.statusBar().showMessage("Checking for updates…", 5000)
            return
        self._check_running = True
        if manual:
            self.act_check_update.setEnabled(False)

        def work() -> None:
            info, err = None, ""
            try:
                info = app_updater.check_for_update(APP_VERSION)
                if not manual:
                    app_updater.record_startup_check()
            except Exception as exc:
                err = str(exc) or exc.__class__.__name__
            self.bridge.update_result.emit(info, manual, err)

        threading.Thread(target=work, daemon=True).start()

    def _on_update_result(self, info: Any, manual: bool, err: str) -> None:
        self._check_running = False
        manual = manual or self._manual_check_pending
        self._manual_check_pending = False
        self.statusBar().clearMessage()
        self.act_check_update.setEnabled(True)
        if err:
            if manual:
                QMessageBox.warning(self, "Check for updates", f"Could not check for updates:\n{err}")
            return
        if info is None:
            if manual:
                QMessageBox.information(self, "Check for updates", f"You're on the latest version (v{APP_VERSION}).")
            return
        self._pending_update = info
        self.update_text.setText(f"Version {info.version} is available")
        self.update_banner.setVisible(True)
        if manual:
            answer = QMessageBox.question(
                self, "Update available",
                f"Version {info.version} is available (you have v{APP_VERSION}).\n\nUpdate now?")
            if answer == QMessageBox.Yes:
                self._update_now()

    def _show_whats_new(self) -> None:
        info = self._pending_update
        if info is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"What's new in {info.version}")
        dlg.resize(520, 420)
        lay = QVBoxLayout(dlg)
        head = QLabel(getattr(info, "release_title", "") or f"Version {info.version}")
        head.setObjectName("panelTitle")
        lay.addWidget(head)
        view = QTextBrowser()
        view.setOpenExternalLinks(True)
        notes = getattr(info, "release_notes", "") or "No release notes provided."
        try:
            view.setMarkdown(notes)
        except Exception:
            view.setPlainText(notes)
        lay.addWidget(view, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(dlg.accept)
        row.addWidget(close)
        lay.addLayout(row)
        dlg.exec()

    def _update_now(self) -> None:
        info = self._pending_update
        if info is None or app_updater is None:
            return
        if self.working:
            QMessageBox.information(
                self, "Scraper is running",
                "A scrape is currently running. Please stop it first, then update.")
            return
        if self._dl_dialog is not None:
            return
        if self._verified_installer is not None:  # already downloaded + verified earlier: do not download again
            ver, vpath = self._verified_installer
            if ver == str(info.version) and os.path.exists(vpath):
                self._launch_update(vpath)
                return
            self._verified_installer = None
        self._dl_version = str(info.version)
        dlg = _DownloadDialog(f"Downloading version {info.version}…", "", 0, 100, self)
        dlg.setWindowTitle("Updating Brand Capture")
        dlg.setCancelButton(None)
        dlg.setWindowFlag(Qt.WindowCloseButtonHint, False)
        dlg.setWindowModality(Qt.ApplicationModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setMinimumWidth(380)
        dlg.setValue(0)
        dlg.show()
        self._dl_dialog = dlg

        def work() -> None:
            try:
                path = app_updater.download_and_verify(
                    info, lambda done, total: self.bridge.dl_progress.emit(int(done or 0), int(total or 0)))
                self.bridge.dl_finished.emit(str(path), "")
            except Exception as exc:  # includes UpdateError
                self.bridge.dl_finished.emit("", str(exc) or exc.__class__.__name__)

        threading.Thread(target=work, daemon=True).start()

    def _on_dl_progress(self, done: int, total: int) -> None:
        dlg = self._dl_dialog
        if dlg is None:
            return
        if total > 0:
            if dlg.maximum() != 100:
                dlg.setRange(0, 100)
            dlg.setValue(min(100, int(done * 100 / total)))
            dlg.setLabelText(f"Downloading… {done / 1048576:.1f} of {total / 1048576:.1f} MB")
        else:
            dlg.setRange(0, 0)

    def _on_dl_finished(self, path: str, err: str) -> None:
        dlg, self._dl_dialog = self._dl_dialog, None
        if dlg is not None:
            dlg.allow_close = True
            dlg.close()
            dlg.deleteLater()
        if err:
            QMessageBox.critical(self, "Update failed", err)
            return
        self._verified_installer = (self._dl_version, path)  # kept: the next "Update now" reuses it
        self._launch_update(path)

    def _launch_update(self, path: str) -> None:
        """Start the verified installer and quit - but never while a scrape is running."""
        if self.working:
            QMessageBox.information(
                self, "Update ready",
                "Stop or finish the current run, then click Update now again.")
            return
        self.tick_timer.stop()
        try:
            self._release_resources()  # tray, single-instance server, motion engine, timers, settings + layout
            app_updater.launch_installer(Path(path), silent=True)
        except Exception as exc:
            # Installer did not start: put the app back into a usable state.
            self.tick_timer.start()
            self.engine.suspend("closing", False)
            single = getattr(self, "single", None)
            if single is not None:
                try:
                    single.claim()
                except Exception:
                    pass
            QMessageBox.critical(self, "Update failed", f"Could not start the installer:\n{exc}")
            return
        QApplication.quit()

    def _show_about(self) -> None:
        QMessageBox.about(
            self, f"About {APP_NAME}",
            f"<b>{APP_NAME}</b><br>Version {APP_VERSION}<br><br>Publisher: {PUBLISHER}")


# =============================================================================
#                                   ENTRY
# =============================================================================
def _prepare_data_dir() -> None:
    """SeleniumBase writes downloaded_files/ to the CWD; keep that out of the install folder."""
    candidates = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "BrandCapture")
    candidates.append(Path.home() / ".brandcapture")
    for path in candidates:
        try:
            path.mkdir(parents=True, exist_ok=True)
            os.chdir(path)
            return
        except OSError:
            continue


def main() -> None:
    _prepare_data_dir()
    import multiprocessing
    multiprocessing.freeze_support()
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("eComSARAL.BrandCapture")
        except Exception:
            pass

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    wheel_guard = WheelGuard(app)
    app.installEventFilter(wheel_guard)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(PUBLISHER)
    font = QFont()
    font.setFamilies(["Segoe UI Variable", "Segoe UI", "Helvetica Neue", "Arial"])
    font.setPointSize(10)
    app.setFont(font)

    icon_path = resource_path(os.path.join("assets", "app_icon.ico"))
    icon = QIcon(icon_path) if os.path.exists(icon_path) else QIcon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    single = SingleInstance()
    if not single.claim():  # another instance answered: it was asked to show itself
        return

    window = MainWindow()
    window.single = single  # type: ignore[attr-defined]
    single.activated.connect(window.bring_to_front)
    if not icon.isNull():
        window.setWindowIcon(icon)
    window.set_theme_mode(window._theme_mode, persist=False, animate=False)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
