"""Brand Capture - PySide6 desktop UI for the Amazon scraping engine (eComSARAL)."""
from __future__ import annotations

import html
import json
import os
import random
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
    QAction, QActionGroup, QBrush, QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QIcon, QKeySequence, QPainter,
    QPainterPath, QPalette, QPen, QPixmap, QRegularExpressionValidator, QTextOption,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame,
    QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QProgressBar, QProgressDialog, QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QSplitter,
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
DEFAULT_LEFT_WIDTH = 340
SINGLE_INSTANCE_NAME = "eComSARAL.BrandCapture.single"
THEME_MODES = ("System", "Dark", "Light")
RUN_LOGS_KEEP = 30
CRASH_LOG_MAX = 1024 * 1024
CRASH_REPEAT_SECONDS = 5.0  # the same traceback is not logged / shown again within this window
BACKDROP_MAX_PX = 1600  # custom raster backdrops are decoded downscaled to at most this long side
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
    """'Tactical Slate' (dark) and 'Field' (light). *_fg colours are the text-safe (>= WCAG AA) variants.

    accent = the interactive colour (focus ring, tab underline, checked states); yellow = highlight colour
    (metric lines, stripes, progress chunk).
    """
    if name == "Light":
        p = {
            "bg": "#EEF1F6", "surface": "#FFFFFF", "raised": "#F6F8FB", "input": "#F6F8FB",
            "border": "#D5DCE7", "track": "#C3CCDB", "text": "#1E2738", "muted": "#56627A",
            "accent": "#2F4A7A", "accent_hover": "#3A5A93", "on_accent": "#FFFFFF",
            "btn": "#2F4A7A", "btn_hover": "#3A5A93",
            "yellow": "#F5C518", "blue": "#2F6FD0",
            "grad_a": "#2F4A7A", "grad_b": "#5B8DEF",
            "success": "#1E9E62", "warning": "#B7791F", "danger": "#C53048",
            "accent_fg": "#2F4A7A", "blue_fg": "#285FB3", "success_fg": "#156F45",
            "warning_fg": "#845716", "danger_fg": "#AD2A3F",
            "log_info": "#2B3550", "log_time": "#56627A",
        }
    else:
        p = {
            "bg": "#1E2738", "surface": "#243049", "raised": "#2B3A55", "input": "#1B2334",
            "border": "#34445F", "track": "#44567A", "text": "#E4E9F2", "muted": "#9BA8C0",
            "accent": "#F5C518", "accent_hover": "#FFD43B", "on_accent": "#151B26",
            "btn": "#F5C518", "btn_hover": "#FFD43B",
            "yellow": "#F5C518", "blue": "#5B8DEF",
            "grad_a": "#F5C518", "grad_b": "#F5A524",
            "success": "#3FCF8E", "warning": "#F5A524", "danger": "#E5566A",
            "accent_fg": "#F5C518", "blue_fg": "#96B6F5", "success_fg": "#4ED397",
            "warning_fg": "#F6AC36", "danger_fg": "#EF9AA6",
            "log_info": "#D5DCEA", "log_time": "#8D9AB3",
        }
    p["name"] = "Light" if name == "Light" else "Dark"
    p["hover"] = tint(p["text"], 0.06)
    p["dim"] = tint(p["muted"], 0.55)
    p["accent_soft"] = tint(p["accent"], 0.14)
    p["success_soft"] = tint(p["success"], 0.12)
    p["warning_soft"] = tint(p["warning"], 0.12)
    p["danger_soft"] = tint(p["danger"], 0.12)
    p["accent_line"] = tint(p["accent"], 0.45)
    p["success_line"] = tint(p["success"], 0.35)
    p["warning_line"] = tint(p["warning"], 0.35)
    p["danger_line"] = tint(p["danger"], 0.35)
    return p


PAL: dict[str, str] = build_palette("Dark")

QSS_TEMPLATE = Template("""
QMainWindow, QDialog, QMessageBox, QProgressDialog { background: $bg; }
QWidget#central { background: $bg; }
QWidget { color: $text; }
QToolTip { background: $raised; color: $text; border: 1px solid $border; padding: 4px 8px; border-radius: 6px; }
QLabel { background: transparent; }

QMenuBar { background: $surface; color: $text; border-bottom: 1px solid $border; padding: 2px 4px; }
QMenuBar::item { background: transparent; padding: 4px 10px; border-radius: 4px; }
QMenuBar::item:selected { background: $hover; }
QMenu { background: $surface; border: 1px solid $border; padding: 6px; border-radius: 6px; }
QMenu::item { padding: 6px 28px 6px 20px; border-radius: 4px; }
QMenu::item:selected { background: $accent_soft; }
QMenu::item:disabled { color: $dim; }
QMenu::separator { height: 1px; background: $border; margin: 4px 8px; }

QFrame#header { background: $surface; border: none; }
QFrame#toolbar { background: $bg; border-bottom: 1px solid $border; }
QFrame#updateBanner { background: $accent_soft; border-top: 1px solid $accent_line; }
QLabel#updateText { color: $text; font-weight: 600; }
QLabel#appMark { background: $btn; color: $on_accent; border-radius: 4px; font-size: 13pt; font-weight: 700; }
QLabel#appName { font-size: 12pt; font-weight: 600; }
QLabel#appVersion { color: $muted; }
QLabel#subtitle { color: $muted; }
QLabel#muted, QLabel#hint { color: $muted; }
QLabel#hint { font-size: 9pt; }
QLabel#fieldError { color: $danger_fg; font-size: 9pt; }
QLabel#fieldLabel { color: $muted; font-size: 9pt; }
QLabel#section { color: $muted; font-size: 8pt; font-weight: 700; }
QLabel#panelTitle { font-size: 12pt; font-weight: 600; }
QFrame#hline { background: $border; max-height: 1px; min-height: 1px; border: none; }
QFrame#vline { background: $border; max-width: 1px; min-width: 1px; border: none; }

QFrame#card { background: $surface; border: 1px solid $border; border-radius: 6px; }
QFrame#metricCard, QFrame#statCard, QFrame#fileRow { background: $surface; border: 1px solid $border; border-radius: 6px; }
QFrame#statCard, QFrame#fileRow { background: $raised; border-color: $border; border-radius: 4px; }
QLabel#metricTitle { color: $muted; font-size: 8pt; font-weight: 600; }
QLabel#metricValue { font-size: 20pt; font-weight: 600; }
QLabel#metricSub { color: $muted; font-size: 9pt; }
QLabel#percent { font-size: 22pt; font-weight: 700; }
QLabel#stage { font-weight: 600; }
QLabel#rowTitle { font-weight: 600; }
QLabel#wordmark { color: $muted; font-weight: 700; font-size: 9pt; }
QLabel#emptyText { color: $muted; font-size: 11pt; }

QScrollArea#settingsScroll { background: $surface; border: 1px solid $border; border-radius: 6px; }
QScrollArea#settingsScroll > QWidget > QWidget { background: transparent; }
QWidget#settingsInner, QWidget#summaryInner { background: transparent; }
QScrollArea#summaryScroll { background: transparent; border: none; }
QScrollArea#summaryScroll > QWidget > QWidget { background: transparent; }

QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QSpinBox {
    background: $input; border: 1px solid $border; border-radius: 4px; padding: 6px 10px;
    selection-background-color: $btn; selection-color: $on_accent;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus { border: 2px solid $accent; padding: 5px 9px; }
QLineEdit[invalid="true"], QLineEdit[invalid="true"]:focus { border: 1px solid $danger; padding: 6px 10px; }
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled { color: $dim; background: $raised; }
QPlainTextEdit#logView { background: transparent; border: 1px solid $border; border-radius: 4px; padding: 6px 8px; }
QPlainTextEdit#logView:focus { background: transparent; border: 1px solid $accent; padding: 6px 8px; }
QLineEdit#logFilter { padding: 4px 10px; border-radius: 4px; }
QLineEdit#logFilter:focus { padding: 3px 9px; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url($chevron); width: 12px; height: 12px; }
QComboBox QAbstractItemView {
    background: $surface; border: 1px solid $border; selection-background-color: $accent_soft;
    selection-color: $text; outline: 0; padding: 4px;
}
QSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 22px; border: none; background: transparent; margin: 3px 3px 0 0; }
QSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 22px; border: none; background: transparent; margin: 0 3px 3px 0; }
QSpinBox::up-button:hover, QSpinBox::down-button:hover { background: $hover; border-radius: 5px; }
QSpinBox::up-arrow { image: url($chevron_up); width: 10px; height: 10px; }
QSpinBox::down-arrow { image: url($chevron); width: 10px; height: 10px; }

QPushButton {
    background: $raised; border: 1px solid $border; border-radius: 4px; padding: 7px 14px; color: $text;
}
QPushButton:hover { border-color: $accent; background: $hover; }
QPushButton:pressed { background: $accent_soft; }
QPushButton:disabled { color: $dim; background: transparent; border-color: $border; }
QPushButton:checked { background: $accent_soft; border-color: $accent; color: $accent_fg; }
QPushButton:focus { border-color: $accent; }
QPushButton#primary, QPushButton#primary:hover, QPushButton#primary:pressed, QPushButton#primary:checked {
    background: transparent; border: 1px solid transparent; color: $on_accent; font-weight: 600;
}
QPushButton#primary:disabled { background: transparent; border-color: transparent; color: $dim; }
QPushButton#warn { background: transparent; border: 1px solid $warning; color: $warning_fg; font-weight: 600; }
QPushButton#warn:hover { background: $warning_soft; }
QPushButton#ok { background: transparent; border: 1px solid $success; color: $success_fg; font-weight: 600; }
QPushButton#ok:hover { background: $success_soft; }
QPushButton#danger { background: transparent; border: 1px solid $danger; color: $danger_fg; font-weight: 600; }
QPushButton#danger:hover { background: $danger_soft; }
QPushButton#warn:disabled, QPushButton#ok:disabled, QPushButton#danger:disabled {
    background: transparent; border-color: $border; color: $dim;
}
QPushButton#small { padding: 4px 12px; font-size: 9pt; }
QPushButton#filterChip { padding: 2px 10px; font-size: 9pt; border-radius: 4px; background: transparent; color: $muted; }
QPushButton#filterChip:hover { color: $text; border-color: $accent_line; background: $hover; }
QPushButton#filterChip:checked { background: $accent_soft; border-color: $accent_line; color: $accent_fg; font-weight: 600; }
QPushButton#bannerBtn { padding: 3px 12px; font-size: 9pt; }
QPushButton#bannerClose { background: transparent; border: none; padding: 2px 8px; color: $muted; font-size: 11pt; }
QPushButton#bannerClose:hover { color: $text; background: $hover; }
QToolButton#themeArrow { background: transparent; border: none; border-radius: 6px; color: $muted; padding: 0; }
QToolButton#themeArrow:hover { background: $hover; color: $text; }
QToolButton#themeArrow::menu-indicator { image: none; width: 0; }

QTabWidget::pane { border: none; border-top: 1px solid $border; top: -1px; }
QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: $muted; padding: 8px 14px; border: none; border-bottom: 2px solid transparent; margin-right: 4px; }
QTabBar::tab:selected { color: $text; border-bottom: 2px solid $accent; font-weight: 600; }
QTabBar::tab:hover:!selected { color: $text; }

QLabel#chip { background: $raised; color: $muted; border: 1px solid transparent; border-radius: 4px; padding: 3px 12px; }
QLabel#chip[state="active"] { background: $accent_soft; color: $accent_fg; border-color: $accent_line; font-weight: 600; }
QLabel#chip[state="done"] { background: $success_soft; color: $success_fg; border-color: $success_line; }
QLabel#kwChip { background: $accent_soft; color: $accent_fg; border-radius: 6px; padding: 1px 10px; font-size: 9pt; font-weight: 600; }
QLabel#kwChip[state="empty"] { background: $danger_soft; color: $danger_fg; }

QLabel#badge { background: $raised; color: $muted; border-radius: 4px; padding: 4px 14px; font-weight: 600; }
QLabel#badge[state="running"] { background: $accent_soft; color: $accent_fg; }
QLabel#badge[state="warn"] { background: $warning_soft; color: $warning_fg; }
QLabel#badge[state="ok"] { background: $success_soft; color: $success_fg; }
QLabel#badge[state="error"] { background: $danger_soft; color: $danger_fg; }

QFrame#banner { border-radius: 6px; border: 1px solid $border; background: $raised; }
QFrame#banner[tone="ok"] { background: $success_soft; border-color: $success_line; }
QFrame#banner[tone="warn"] { background: $warning_soft; border-color: $warning_line; }
QFrame#banner[tone="error"] { background: $danger_soft; border-color: $danger_line; }
QLabel#bannerTitle { font-size: 12pt; font-weight: 600; }
QLabel#bannerTitle[tone="ok"] { color: $success_fg; }
QLabel#bannerTitle[tone="warn"] { color: $warning_fg; }
QLabel#bannerTitle[tone="error"] { color: $danger_fg; }

QProgressBar { background: $input; border: 1px solid $border; border-radius: 4px; min-height: 10px; max-height: 10px; }
QProgressBar::chunk { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 $grad_a, stop:1 $grad_b); border-radius: 3px; }
QProgressDialog QProgressBar { min-height: 14px; max-height: 14px; }

QSlider::groove:horizontal { height: 4px; background: $track; border-radius: 2px; }
QSlider::sub-page:horizontal { background: $accent; border-radius: 2px; }
QSlider::handle:horizontal { background: $accent; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }
QSlider::handle:horizontal:hover { background: $accent_hover; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $track; border-radius: 3px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background: $muted; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $track; border-radius: 3px; min-width: 32px; }
QScrollBar::handle:horizontal:hover { background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }


QStatusBar { background: $surface; border-top: 1px solid $border; }
QStatusBar::item { border: none; }
QStatusBar QLabel { color: $muted; }
""")


def _chevron_path(up: bool = False) -> str:
    """Render a small chevron PNG for combo/spin arrows (QSS needs an image file)."""
    import tempfile
    path = Path(tempfile.gettempdir()) / f"brandcapture_chevron_{PAL['name']}_{'up' if up else 'down'}.png"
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


def build_qss() -> str:
    return QSS_TEMPLATE.substitute(dict(PAL, chevron=_chevron_path(False), chevron_up=_chevron_path(True)))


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
    p.setColor(QPalette.ToolTipBase, c(PAL["raised"]))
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
        p.drawText(rect, int(Qt.AlignLeft | Qt.AlignVCenter), text)


class ToggleSwitch(QCheckBox):
    """Toggle-style checkbox: pill track + knob, text wraps instead of widening the layout."""

    TRACK_W, TRACK_H, GAP, PAD = 36, 20, 10, 4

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
        p.setOpacity(1.0 if enabled else 0.45)
        track_y = self.PAD
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(PAL["accent"] if on else PAL["track"]))
        p.drawRoundedRect(0, track_y, self.TRACK_W, self.TRACK_H, self.TRACK_H / 2, self.TRACK_H / 2)
        d = self.TRACK_H - 6
        x = self.TRACK_W - d - 3 if on else 3
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(x, track_y + 3, d, d)
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(PAL["accent_hover"]), 1.5))
            p.drawRoundedRect(-2, track_y - 2, self.TRACK_W + 4, self.TRACK_H + 4, 12, 12)
        p.setOpacity(1.0)
        p.setPen(QColor(PAL["text"] if enabled else PAL["dim"]))
        rect = self.rect().adjusted(self.TRACK_W + self.GAP, self.PAD, 0, -self.PAD)
        p.drawText(rect, int(Qt.AlignVCenter | Qt.TextWordWrap), self.text())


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
        p.setBrush(QColor(PAL["accent"] if active else PAL["track"]))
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

    Everything animated (petals, speed lines, SVG sprites) is paused whenever the window is minimised/hidden,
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


class KitsuMascot(QWidget):
    """The Kitsu mascot; swaps SVG states with a 150 ms opacity cross-fade (paint only, no geometry)."""

    STATES = ("idle", "working", "alert", "success", "error")

    def __init__(self, size: int, engine: MotionEngine, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFixedSize(size, size)
        self.sprites = {s: SvgSprite(anim_path(f"kitsu_{s}.svg"), self) for s in self.STATES}
        for sp in self.sprites.values():
            sp.changed.connect(self._on_changed)
        self.state = "idle"
        self._prev: str | None = None
        self._t = 1.0
        self._allowed = True
        self._reset = False
        self._shown = False
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(150)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.valueChanged.connect(self._on_fade)
        self._fade.finished.connect(self._on_fade_done)
        engine.add_sprite(self)
        self.setAccessibleName("Kitsu mascot")
        self.setVisible(self.any_valid())

    def any_valid(self) -> bool:
        return any(s.valid for s in self.sprites.values())

    def setVisible(self, visible: bool) -> None:  # noqa: N802
        super().setVisible(visible and self.any_valid())

    def _sprite(self, state: str | None) -> SvgSprite | None:
        if state is None:
            return None
        sp = self.sprites.get(state)
        if sp is not None and sp.valid:
            return sp
        idle = self.sprites["idle"]
        return idle if idle.valid else None

    def setState(self, state: str, animate: bool = True) -> None:  # noqa: N802
        if state not in self.sprites or state == self.state:
            return
        self._prev, self.state = self.state, state
        self.setToolTip({"idle": "Kitsu is resting", "working": "Kitsu is working", "alert": "Kitsu needs you",
                         "success": "All done!", "error": "Something went wrong"}.get(state, ""))
        if animate and not REDUCE_MOTION and self._shown:
            self._t = 0.0
            self._fade.stop()
            self._fade.start()
        else:
            self._fade.stop()
            self._t, self._prev = 1.0, None
        self._apply()
        self.update()

    def _on_fade(self, v: Any) -> None:
        self._t = float(v)
        self.update()

    def _on_fade_done(self) -> None:
        self._t, self._prev = 1.0, None
        self._apply()
        self.update()

    def _on_changed(self) -> None:
        if self._shown:
            self.update()

    def _apply(self) -> None:
        active = {self.state, self._prev}
        for name, sp in self.sprites.items():
            sp.set_playing(self._allowed and self._shown and name in active, self._reset and not self._allowed)

    def setMotion(self, allowed: bool, reset: bool = False) -> None:  # noqa: N802
        self._allowed, self._reset = allowed, reset
        self._apply()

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
        r = QRectF(self.rect())
        prev, cur = self._sprite(self._prev), self._sprite(self.state)
        if prev is not None and self._t < 1.0 and prev is not cur:
            p.setOpacity(1.0 - self._t)
            prev.paint(p, r)
        if cur is not None:
            p.setOpacity(self._t if prev is not None and prev is not cur else 1.0)
            cur.paint(p, r)


class PetalLayer(QWidget):
    """Sakura petals drifting across the header. Mouse-transparent; driven by the shared MotionEngine."""

    SIZES = (10, 14, 19)
    COUNT = 8

    def __init__(self, parent: QWidget, engine: MotionEngine) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self._engine = engine
        self._rng = random.Random(7)
        self._opacity = 0.18
        self._pix: list[QPixmap] = self._prerender()
        self.valid = bool(self._pix)
        self._petals: list[dict[str, Any]] = []
        self._t = 0.0
        if self.valid:
            engine.add_consumer(self)
        else:
            self.hide()

    def _prerender(self) -> list[QPixmap]:
        path = anim_path("petal.svg")
        if not os.path.exists(path):
            return []
        r = QSvgRenderer(path)
        if not r.isValid():
            return []
        dpr = max(1.0, self.devicePixelRatioF())
        out = []
        for s in self.SIZES:
            px = int(round(s * dpr))
            pm = QPixmap(px, px)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            r.render(p)
            p.end()
            pm.setDevicePixelRatio(dpr)
            out.append(pm)
        return out

    def set_theme(self, dark: bool) -> None:
        self._opacity = 0.18  # subtle & secondary in both themes
        self.update()

    def wants(self) -> bool:
        return self.valid and self.isVisible()

    def showEvent(self, e: Any) -> None:  # noqa: N802
        super().showEvent(e)
        self._engine.refresh()

    def _spawn(self, p: dict[str, Any], initial: bool) -> None:
        rng = self._rng
        w, h = max(1, self.width()), max(1, self.height())
        if initial:
            p["x"], p["y"] = rng.uniform(-10, w), rng.uniform(-10, h)
        elif rng.random() < 0.6:  # respawn on the left edge
            p["x"], p["y"] = -24.0, rng.uniform(-h * 0.5, h * 0.8)
        else:                      # ...or the top edge
            p["x"], p["y"] = rng.uniform(-24, w * 0.8), -24.0
        p.update(vx=rng.uniform(22, 42), vy=rng.uniform(7, 15), phase=rng.uniform(0, 6.28),
                 freq=rng.uniform(0.6, 1.3), amp=rng.uniform(5, 12), rot=rng.uniform(0, 360),
                 rv=rng.uniform(-40, 40), size=rng.randrange(len(self.SIZES)), alpha=rng.uniform(0.6, 1.0),
                 last=QRect())

    def _ensure(self) -> None:
        if not self._petals and self.width() > 0:
            for _ in range(self.COUNT):
                p: dict[str, Any] = {}
                self._spawn(p, True)
                self._petals.append(p)

    def _pos(self, p: dict[str, Any]) -> tuple[float, float]:
        import math
        return p["x"] + math.sin(p["phase"] + self._t * p["freq"]) * p["amp"], p["y"]

    def tick(self, dt: float) -> None:
        self._ensure()
        self._t += dt
        w, h = self.width(), self.height()
        for p in self._petals:
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["rot"] = (p["rot"] + p["rv"] * dt) % 360
            if p["x"] > w + 24 or p["y"] > h + 24:
                self._spawn(p, False)
            x, y = self._pos(p)
            r = int(self.SIZES[p["size"]] * 1.5) + 4
            new = QRect(int(x - r / 2), int(y - r / 2), r, r)
            self.update(new.united(p["last"]) if not p["last"].isNull() else new)  # dirty rects only
            p["last"] = new

    def resizeEvent(self, e: Any) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._ensure()

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        if not self.valid:
            return
        self._ensure()
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        for pt in self._petals:
            x, y = self._pos(pt)
            s = self.SIZES[pt["size"]]
            p.save()
            p.setOpacity(self._opacity * pt["alpha"])
            p.translate(x, y)
            p.rotate(pt["rot"])
            p.drawPixmap(QPointF(-s / 2, -s / 2), self._pix[pt["size"]])
            p.restore()


class PetalHost(QWidget):
    """Header row container; the PetalLayer sits above its children."""

    def __init__(self, engine: MotionEngine) -> None:
        super().__init__()
        self.layer = PetalLayer(self, engine)

    def resizeEvent(self, e: Any) -> None:  # noqa: N802
        super().resizeEvent(e)
        self.layer.setGeometry(self.rect())
        self.layer.raise_()


class SpeedLineProgress(QProgressBar):
    """QProgressBar with an overlay of thin light streaks moving left -> right inside the chunk."""

    SPACING = 22.0

    def __init__(self, engine: MotionEngine, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._active = False
        self._phase = 0.0
        self._overlay = _SpeedOverlay(self)
        engine.add_consumer(self)
        self._engine = engine

    def setStreaking(self, on: bool) -> None:  # noqa: N802
        if on == self._active:
            return
        self._active = on
        self._overlay.update()
        self._engine.refresh()

    def wants(self) -> bool:
        return self._active and self.isVisible()

    def tick(self, dt: float) -> None:
        self._phase = (self._phase + dt * 80.0) % self.SPACING
        self._overlay.update()

    def resizeEvent(self, e: Any) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._overlay.setGeometry(self.rect())

    def paint_streaks(self, p: QPainter) -> None:
        span = self.maximum() - self.minimum()
        if not self._active or span <= 0:
            return
        frac = (self.value() - self.minimum()) / span
        inner = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        w = inner.width() * frac
        if w < 4:
            return
        chunk = QRectF(inner.x(), inner.y(), w, inner.height())
        clip = QPainterPath()
        clip.addRoundedRect(chunk, 5, 5)
        p.setClipPath(clip)
        pen = QPen(QColor(21, 27, 38, 70) if PAL["name"] == "Dark" else QColor(255, 255, 255, 120), 1.4)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        x = chunk.x() - self.SPACING + self._phase
        top, bot = chunk.y(), chunk.bottom()
        while x < chunk.right() + 8:
            p.drawLine(QPointF(x, bot), QPointF(x + 7, top))
            x += self.SPACING


class _SpeedOverlay(QWidget):
    def __init__(self, bar: SpeedLineProgress) -> None:
        super().__init__(bar)
        self._bar = bar
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self._bar.paint_streaks(p)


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
            p.setPen(QPen(QColor(PAL["border"]), 1))
            p.setBrush(QColor(PAL["raised"]))
        else:
            col = mix_color(PAL["btn"], PAL["btn_hover"], self._t)
            if self.isDown():
                col = col.darker(112)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
        p.drawRoundedRect(r, 4, 4)
        if self.hasFocus() and self.isEnabled():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(PAL["blue"]), 1.5))
            p.drawRoundedRect(r.adjusted(-0.5, -0.5, 0.5, 0.5), 5, 5)
        p.end()
        super().paintEvent(e)  # QSS draws the (transparent) box + text on top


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
    """Metric card with a 2 px accent line along its (rounded) top edge."""

    def __init__(self, accent_key: str = "yellow", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("metricCard")
        self._key = accent_key

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        p.setClipPath(path)
        p.fillRect(QRectF(0, 0, self.width(), 2.5), QColor(PAL[self._key]))


class PulseBadge(QLabel):
    """Status badge with a short success pulse (colour ring + wash) driven by a QPropertyAnimation."""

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
        if self._pulse <= 0.001:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(PAL["success"])
        wash = QColor(c)
        wash.setAlphaF(0.28 * self._pulse)
        p.setPen(Qt.NoPen)
        p.setBrush(wash)
        r = QRectF(self.rect())
        p.drawRoundedRect(r, 4, 4)
        c.setAlphaF(min(1.0, self._pulse * 1.2))
        p.setPen(QPen(c, 2))
        p.setBrush(Qt.NoBrush)
        inset = 1.0 + (1.0 - self._pulse) * 2.0
        p.drawRoundedRect(r.adjusted(inset, inset, -inset, -inset), 3, 3)


class ThemeButton(QAbstractButton):
    """32 px round theme toggle: animated sun (in dark mode) / moon (in light mode)."""

    contextRequested = Signal(object)

    def __init__(self, engine: MotionEngine, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(32, 32)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self._dark = True
        self._hover = False
        self._allowed = True
        self._reset = False
        self.sun = SvgSprite(anim_path("theme_sun.svg"), self)
        self.moon = SvgSprite(anim_path("theme_moon.svg"), self)
        for sp in (self.sun, self.moon):
            sp.changed.connect(self._on_changed)
        engine.add_sprite(self)
        self.setAttribute(Qt.WA_Hover, True)

    def setDark(self, dark: bool) -> None:  # noqa: N802
        self._dark = dark
        self._apply()
        self.update()

    def _on_changed(self) -> None:
        if self.isVisible():
            self.update()

    def _apply(self) -> None:
        vis = self.isVisible()
        self.sun.set_playing(self._allowed and vis and self._dark, self._reset and not self._allowed)
        self.moon.set_playing(self._allowed and vis and not self._dark, self._reset and not self._allowed)

    def setMotion(self, allowed: bool, reset: bool = False) -> None:  # noqa: N802
        self._allowed, self._reset = allowed, reset
        self._apply()

    def showEvent(self, e: Any) -> None:  # noqa: N802
        super().showEvent(e)
        self._apply()

    def hideEvent(self, e: Any) -> None:  # noqa: N802
        super().hideEvent(e)
        self.sun.set_playing(False)
        self.moon.set_playing(False)

    def enterEvent(self, e: Any) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e: Any) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def contextMenuEvent(self, e: Any) -> None:  # noqa: N802
        self.contextRequested.emit(e.globalPos())

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        ring = self._hover or self.hasFocus()
        p.setBrush(QColor(PAL["raised"]))
        p.setPen(QPen(QColor(PAL["accent"] if ring else PAL["border"]), 1.5 if self.hasFocus() else 1))
        p.drawEllipse(r)
        sp = self.sun if self._dark else self.moon
        if sp.valid:
            sp.paint(p, QRectF(self.rect()).adjusted(6, 6, -6, -6))
        else:
            p.setPen(QColor(PAL["accent_fg"]))
            p.drawText(self.rect(), int(Qt.AlignCenter), "☀" if self._dark else "☾")


class EmptyState(QWidget):
    """Summary-tab empty state: themed illustration, Kitsu on top, friendly text."""

    def __init__(self, engine: MotionEngine, dark: bool, text: str, mode: str = "full") -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 10 if mode != "full" else 18, 0, 10 if mode != "full" else 18)
        lay.setSpacing(6)
        if mode == "mini":  # short card: just Kitsu + the line of text, no illustration
            kit = AnimatedSvg(anim_path("kitsu_idle.svg"), engine)
            kit.setFixedSize(56, 56)
            if kit.valid:
                lay.addWidget(kit, 0, Qt.AlignHCenter)
        elif mode == "text":
            lay.setContentsMargins(0, 6, 0, 6)
        else:
            aw, ah, kk = (224, 140, 62) if mode == "compact" else (320, 200, 88)
            path = anim_path(f"empty_state-{'dark' if dark else 'light'}.svg")
            if not os.path.exists(path):
                path = anim_path("empty_state.svg")
            self.art = AnimatedSvg(path, engine)
            self.art.setFixedSize(aw, ah)
            self.kitsu = AnimatedSvg(anim_path("kitsu_idle.svg"), engine, self.art)
            self.kitsu.setFixedSize(kk, kk)
            self.kitsu.move((aw - kk) // 2, ah - kk - int(26 * ah / 200))
            self.kitsu.setVisible(self.kitsu.valid)
            if self.art.valid:
                lay.addWidget(self.art, 0, Qt.AlignHCenter)
            else:
                self.art.setParent(None)
                self.art.deleteLater()
        lbl = QLabel(text)
        lbl.setObjectName("emptyText")
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setWordWrap(True)
        lay.addWidget(lbl)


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


class HazardStripe(QWidget):
    """3 px hazard-stripe line (assets/anim/hazard_stripe.svg rendered once to a pixmap and used as a brush)."""

    def __init__(self, height: int = 3, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._h = height
        self._pm = self._tile()

    def _tile(self) -> QPixmap:
        dpr = max(1.0, self.devicePixelRatioF())
        path = anim_path("hazard_stripe.svg")
        pm: QPixmap | None = None
        if os.path.exists(path):
            r = QSvgRenderer(path)
            if r.isValid():
                vb = r.viewBoxF().size()
                aspect = vb.width() / vb.height() if vb.height() else 8.0
                w = max(1, int(round(self._h * aspect)))
                pm = QPixmap(int(round(w * dpr)), int(round(self._h * dpr)))
                pm.fill(Qt.transparent)
                p = QPainter(pm)
                p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
                r.render(p)
                p.end()
                pm.setDevicePixelRatio(dpr)
        if pm is None:  # procedural fallback: yellow / ink diagonal stripes
            pm = QPixmap(int(12 * dpr), int(self._h * dpr))
            pm.fill(QColor("#F5C518"))
            p = QPainter(pm)
            p.scale(dpr, dpr)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#151B26"))
            for x in (0, 12):
                p.drawPolygon([QPointF(x - 2, self._h), QPointF(x + 2, 0), QPointF(x + 6, 0), QPointF(x + 2, self._h)])
            p.end()
            pm.setDevicePixelRatio(dpr)
        return pm

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QBrush(self._pm))


class DotsWidget(QWidget):
    """Three tiny decorative window-chrome dots (ochre / blue / red). Not buttons."""

    COLORS = ("#B9A361", "#4C7BD9", "#C8505A")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(3 * 10 + 2 * 6, 10)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for i, c in enumerate(self.COLORS):
            p.setBrush(QColor(c))
            p.drawEllipse(QRectF(i * 16, 0, 10, 10))


class EmblemLabel(QWidget):
    """Footer emblem (emblem.svg in dark mode, emblem-dark-ink.svg in light mode)."""

    def __init__(self, size: int = 22, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._dark = SvgSprite(anim_path("emblem.svg"), self, fps=10)
        self._light = SvgSprite(anim_path("emblem-dark-ink.svg"), self, fps=10)
        if not self._light.valid:
            self._light = self._dark
        for sp in {id(self._dark): self._dark, id(self._light): self._light}.values():
            sp.changed.connect(self.update)
        self.setVisible(self._dark.valid)

    def setVisible(self, visible: bool) -> None:  # noqa: N802
        super().setVisible(visible and self._dark.valid)

    def setMotion(self, allowed: bool, reset: bool = False) -> None:  # noqa: N802
        for sp in {id(self._dark): self._dark, id(self._light): self._light}.values():
            sp.set_playing(allowed and self.isVisible(), reset and not allowed)

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        (self._dark if PAL["name"] == "Dark" else self._light).paint(p, QRectF(self.rect()))


class BackdropCard(QFrame):
    """The log/tabs card. Paints an optional backdrop illustration BEHIND its content (bottom-right/left).

    Sources: the bundled animated art, a custom PNG/JPG/WEBP/SVG, or nothing. Raster art is loaded once and
    scaled (SmoothTransformation) once per size, only when a resize has settled (200 ms debounce).
    """

    MIN_W = 520

    def __init__(self, engine: MotionEngine, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.mode = "default"
        self.path = ""
        self.opacity_pct: int | None = None  # None -> theme default (22 % dark / 14 % light)
        self.side = "right"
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
    def configure(self, mode: str, path: str = "", opacity_pct: int | None = None, side: str = "right") -> bool:
        """Returns False when a custom image could not be loaded (the backdrop is then switched off).

        The art is rebuilt only when the mode or path changes; opacity / side changes are repaint-only."""
        from PySide6.QtGui import QImageReader
        rebuild = (not self._built) or mode != self.mode or path != self.path
        self.opacity_pct, self.side = opacity_pct, side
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

    def _target_size(self) -> tuple[int, int]:
        h = max(220.0, min(520.0, self.height() * 0.85))
        h = min(h, self.height() - 8.0)
        w = h * self._aspect()
        max_w = self.width() * 0.7
        if w > max_w:
            w, h = max_w, max_w / self._aspect()
        return max(1, int(w)), max(1, int(h))

    def _place(self, w: int, h: int) -> QRect:
        x = self.width() - w - 8 if self.side == "right" else 8
        return QRect(x, self.height() - h - 4, w, h)

    def _art_rect(self) -> QRect | None:
        if not self.has_art() or self.width() < self.MIN_W or self.height() < 200:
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
        scaled = self._image.scaled(int(key[0] * dpr), int(key[1] * dpr), Qt.KeepAspectRatio, Qt.SmoothTransformation)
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
        clip.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 5, 5)
        p.setClipPath(clip)
        p.setOpacity(self.effective_opacity())
        if self._sprite is not None:
            self._sprite.paint(p, QRectF(rect))
        elif self._image is not None:
            if self._cache is None:
                self._rebuild_cache()
            if self._cache is not None:  # stale size while a resize is in flight: draw as-is, rescale on settle
                sz = self._cache.deviceIndependentSize()
                r = self._place(int(sz.width()), int(sz.height()))
                p.drawPixmap(r.topLeft(), self._cache)


class WheelGuard(QObject):
    """App-wide filter: the mouse wheel never changes a combo box, slider or spin box unless the user clicked it first.

    Without this, scrolling the settings panel with the pointer over a dropdown or slider silently changes its value.
    The wheel event is handed to the nearest scroll area instead, so the panel keeps scrolling.
    """

    GUARDED = (QComboBox, QAbstractSlider, QAbstractSpinBox)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() != QEvent.Wheel or not isinstance(obj, self.GUARDED) or obj.hasFocus():
            return False
        parent = obj.parentWidget()
        while parent is not None and not isinstance(parent, QAbstractScrollArea):
            parent = parent.parentWidget()
        if parent is not None:
            QApplication.sendEvent(parent.verticalScrollBar(), event)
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
        self._final_mascot = "idle"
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
        self._set_petals(self.act_petals.isChecked())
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
        if hasattr(self, "petal_host"):
            self.petal_host.layer.set_theme(name == "Dark")
        self._refresh_empty_state()
        if hasattr(self, "tabs_card"):
            self.tabs_card.update()
        if hasattr(self, "emblem"):
            self.emblem.update()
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
            self.theme_btn.setDark(dark)
            other = "light" if dark else "dark"
            suffix = f" (following system: {PAL['name'].lower()})" if self._theme_mode == "System" else ""
            self.theme_btn.setToolTip(f"Switch to {other} theme  (Ctrl+Shift+T){suffix}\nRight-click for System / Dark / Light")
            self.theme_btn.setAccessibleName(f"Theme: {self._theme_mode}. Switch to {other} theme")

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

    def _set_petals(self, on: bool) -> None:
        self.qsettings.setValue("headerPetals", on)
        if hasattr(self, "petal_host"):
            self.petal_host.layer.setVisible(on and self.petal_host.layer.valid)
            self.engine.refresh()

    def _set_reduce_motion(self, on: bool) -> None:
        global REDUCE_MOTION
        REDUCE_MOTION = on
        self.qsettings.setValue("reduceMotion", on)
        self.engine.set_reduce(on)
        if hasattr(self, "act_reduce"):
            self.act_reduce.setChecked(on)
        self._sync_speed_lines()
        self.update()

    # ------------------------------------------------------------------- menu
    def _act(self, text: str, slot: Any, keys: list[str] | str | None = None, menu: QMenu | None = None,
             checkable: bool = False) -> QAction:
        act = QAction(text, self, checkable=checkable)
        if keys:
            seqs = [QKeySequence(k) for k in ([keys] if isinstance(keys, str) else keys)]
            act.setShortcuts(seqs)
        act.triggered.connect(slot)
        if menu is not None:
            menu.addAction(act)
        return act

    def _build_menu(self) -> None:
        bar = self.menuBar()
        run = bar.addMenu("&Run")
        self.act_start = self._act("Start", lambda: self._start_run(), ["Ctrl+Return", "Ctrl+Enter"], run)
        self.act_toggle_pause = self._act("Pause", self._toggle_pause, "Ctrl+P", run)
        self.act_stop = self._act("Stop", lambda: self._stop_run(), "Ctrl+.", run)
        run.addSeparator()
        self.act_open_folder = self._act("Open output folder", lambda: self._open_output_folder(), "Ctrl+O", run)

        logm = bar.addMenu("&Log")
        self._act("Clear logs", lambda: self._clear_logs(), "Ctrl+L", logm)
        self._act("Save log…", lambda: self._save_log(), "Ctrl+S", logm)
        self._act("Copy log", lambda: self._copy_log(), None, logm)

        view = bar.addMenu("&View")
        theme_menu = view.addMenu("Theme")
        group = QActionGroup(self)
        group.setExclusive(True)
        self.theme_actions: dict[str, QAction] = {}
        for mode, label in (("System", "System (follow Windows)"), ("Dark", "Dark — Dusk"), ("Light", "Light — Washi")):
            act = QAction(label, self, checkable=True)
            group.addAction(act)
            theme_menu.addAction(act)
            act.triggered.connect(lambda _=False, m=mode: self.set_theme_mode(m))
            self.theme_actions[mode] = act
        self.theme_actions[self._theme_mode].setChecked(True)
        self.theme_popup = theme_menu  # shared by the header button's dropdown / right-click
        self._act("Toggle theme", lambda: self._toggle_theme(), "Ctrl+Shift+T", view)
        self.act_reduce = self._act("Reduce motion", self._set_reduce_motion, None, view, checkable=True)
        self.act_reduce.setChecked(REDUCE_MOTION)
        self.act_petals = self._act("Header petals", self._set_petals, None, view, checkable=True)
        self.act_petals.setChecked(bool(self.qsettings.value("headerPetals", True, type=bool)))
        view.addSeparator()
        for i, name in enumerate(("Activity log", "Errors && warnings", "Summary")):
            self._act(name.replace("&&", "&"), lambda _=False, i=i: self.tabs.setCurrentIndex(i), f"Ctrl+{i + 1}", view)
        self._act("Focus settings", lambda: self._focus_settings(), "Ctrl+,", view)
        view.addSeparator()
        self._act("Reset layout", lambda: self._reset_layout(), None, view)

        helpm = bar.addMenu("&Help")
        self.act_check_update = self._act("Check for updates…", lambda: self._check_updates(manual=True), "F5", helpm)
        self._act("Keyboard shortcuts", lambda: self._show_shortcuts(), None, helpm)
        self._act("About", lambda: self._show_about(), None, helpm)

    # --------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        root.addWidget(self._build_toolbar())

        body = QWidget()
        body_l = QVBoxLayout(body)
        body_l.setContentsMargins(12, 12, 12, 12)
        self.hsplit = GripSplitter(Qt.Horizontal)
        self.hsplit.setChildrenCollapsible(False)
        self.hsplit.setHandleWidth(6)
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

        self.petal_host = PetalHost(self.engine)
        row = QHBoxLayout(self.petal_host)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(10)
        mark = QLabel()
        mark.setFixedSize(30, 30)
        mark.setAlignment(Qt.AlignCenter)
        _mark_pix = QPixmap(resource_path("assets/icon_256.png"))
        if not _mark_pix.isNull():
            _mark_pix.setDevicePixelRatio(1.0)
            mark.setPixmap(_mark_pix.scaled(30, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            mark.setText("B")
            mark.setObjectName("appMark")
        name = QLabel(APP_NAME)
        name.setObjectName("appName")
        self.version_label = QLabel(f"v{APP_VERSION}")
        self.version_label.setObjectName("appVersion")
        self.subtitle = ElidedLabel("Multi-keyword search  ·  variation dimensions  ·  Excel exports")
        self.subtitle.setObjectName("subtitle")
        self.status_badge = PulseBadge("Ready")
        self.status_badge.setObjectName("badge")
        self.status_badge.setAlignment(Qt.AlignCenter)
        self.status_badge.setMinimumSize(130, 26)
        self.theme_btn = ThemeButton(self.engine)
        self.theme_btn.clicked.connect(lambda: self._toggle_theme())
        self.theme_btn.contextRequested.connect(lambda pos: self.theme_popup.exec(pos))
        self.theme_menu_btn = QToolButton()
        self.theme_menu_btn.setObjectName("themeArrow")
        self.theme_menu_btn.setText("▾")
        self.theme_menu_btn.setFixedSize(18, 32)
        self.theme_menu_btn.setCursor(Qt.PointingHandCursor)
        self.theme_menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.theme_menu_btn.setMenu(self.theme_popup)
        self.theme_menu_btn.setToolTip("Theme mode: System / Dark / Light")
        self.theme_menu_btn.setAccessibleName("Theme mode menu")
        row.addWidget(mark)
        row.addWidget(name)
        row.addWidget(self.version_label)
        row.addSpacing(8)
        row.addWidget(self.subtitle, 100)
        row.addStretch(1)
        row.addWidget(self.status_badge)
        row.addSpacing(2)
        row.addWidget(self.theme_btn)
        row.addWidget(self.theme_menu_btn)
        outer.addWidget(self.petal_host)

        # Update banner slot
        self.update_banner = QFrame()
        self.update_banner.setObjectName("updateBanner")
        ub = QHBoxLayout(self.update_banner)
        ub.setContentsMargins(16, 5, 10, 5)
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
        self.hazard = HazardStripe(3)
        outer.addWidget(self.hazard)
        return header

    # ---- toolbar
    def _tool_button(self, glyph: str, label: str, name: str, slot: Any, keys: str = "") -> QPushButton:
        btn = PrimaryButton(f"{glyph}  {label}") if name == "primary" else QPushButton(f"{glyph}  {label}")
        if name != "primary":
            btn.setObjectName(name)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setMinimumHeight(36)
        btn.setToolTip(f"{label}  ({keys})" if keys else label)
        btn.setAccessibleName(label)
        btn.clicked.connect(slot)
        self._toolbar_buttons[btn] = (glyph, label)
        return btn

    def _build_toolbar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("toolbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(8)
        self.chrome_dots = DotsWidget()
        row.addWidget(self.chrome_dots)
        row.addSpacing(6)
        self.start_button = self._tool_button("▶", "Start", "primary", lambda: self._start_run(), "Ctrl+Enter")
        self.pause_button = self._tool_button("⏸", "Pause", "warn", lambda: self._pause_run(), "Ctrl+P")
        self.resume_button = self._tool_button("⏵", "Resume", "ok", lambda: self._resume_run(), "Ctrl+P")
        self.stop_button = self._tool_button("⏹", "Stop", "danger", lambda: self._stop_run(), "Ctrl+.")
        for b in (self.start_button, self.pause_button, self.resume_button, self.stop_button):
            row.addWidget(b)
        row.addSpacing(4)
        row.addWidget(vline())
        row.addSpacing(4)
        self.open_folder_button = self._tool_button("📂", "Open output folder", "", lambda: self._open_output_folder(), "Ctrl+O")
        self.settings_button = self._tool_button("⚙", "Settings", "", lambda: self._toggle_settings_panel(), "Ctrl+,")
        self.settings_button.setCheckable(True)
        self.settings_button.setVisible(False)
        row.addWidget(self.open_folder_button)
        row.addWidget(self.settings_button)
        row.addStretch(1)
        self.toolbar_hint = ElidedLabel("Pause takes effect after the current browser action.  Resume also continues after a CAPTCHA.")
        self.toolbar_hint.setObjectName("muted")
        row.addWidget(self.toolbar_hint, 1)
        return bar

    # ---- settings panel
    def _section(self, layout: QVBoxLayout, text: str, first: bool = False) -> None:
        if not first:
            layout.addSpacing(10)
        lbl = QLabel(text.upper())
        lbl.setObjectName("section")
        f = lbl.font()
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
        lbl.setFont(f)
        layout.addWidget(lbl)
        layout.addWidget(hline())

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
        lbl.setWordWrap(True)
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
            d = wrapped_label(description)
            d.setContentsMargins(46, 0, 0, 0)
            layout.addWidget(d)
        self.setting_widgets.append(sw)
        self.toggles.append(sw)
        return sw

    def _build_settings_panel(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setMinimumWidth(280)
        scroll.setMaximumWidth(620)
        inner = QWidget()
        inner.setObjectName("settingsInner")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(4)

        title = QLabel("Settings")
        title.setObjectName("panelTitle")
        lay.addWidget(title)
        lay.addSpacing(6)

        # Search
        self._section(lay, "Search", first=True)
        form = self._form()
        self.platform_combo = QComboBox()
        self.platform_combo.addItems(list(PLATFORMS))
        self.platform_combo.setCurrentText(DEFAULT_PLATFORM)
        self.platform_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.platform_combo.setMinimumContentsLength(8)
        self.platform_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setting_widgets.append(self.platform_combo)
        form.addRow(self._flabel("Amazon marketplace"), self.platform_combo)
        self.mode_combo = QComboBox()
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
        kform.addRow(self._flabel("Brand / search terms (comma or line separated)"), self.brand_edit)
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
        kb.addWidget(wrapped_label("Multiple keywords run sequentially, generating a separate output file for each."))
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
        aform.addRow(self._flabel("ASINs or product links (one per line)"), self.asin_edit)
        ab.addLayout(aform)
        arow = QHBoxLayout()
        arow.setContentsMargins(0, 0, 0, 0)
        arow.setSpacing(8)
        self.asin_import_btn = QPushButton("Import Excel/CSV…")
        self.asin_import_btn.clicked.connect(self._import_asin_file)
        self.setting_widgets.append(self.asin_import_btn)
        self.asin_chip = QLabel("No ASINs")
        self.asin_chip.setObjectName("kwChip")
        self.asin_chip.setProperty("state", "empty")
        self.asin_chip.setAccessibleName("ASIN count")
        arow.addWidget(self.asin_import_btn)
        arow.addWidget(self.asin_chip)
        arow.addStretch(1)
        ab.addLayout(arow)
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
        self._section(lay, "Limits")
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
        self._section(lay, "Output")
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

        # Filtering & browser
        self._section(lay, "Filtering & browser")
        self.filter_switch = self._switch(lay, "Filter search cards to brand text", "Loose keyword match on each search card.")
        self.strict_switch = self._switch(lay, "Strict brand check on product page", "Rejects pages whose detected brand is not an exact match.")
        self.headless_switch = self._switch(lay, "Run browser in background", "Headless mode. Leave off if you may need to solve a CAPTCHA.")
        lay.addSpacing(6)
        lay.addWidget(wrapped_label("To include other brands returned by Amazon, leave both brand-filter options off."))
        self.filter_switch.setChecked(DEFAULT_FILTER_BY_BRAND)
        self.strict_switch.setChecked(DEFAULT_STRICT_BRAND_MATCH)
        self.headless_switch.setChecked(DEFAULT_HEADLESS)

        # Appearance (not locked during a run)
        self._section(lay, "Appearance")
        form = self._form()
        self.backdrop_combo = QComboBox()
        self.backdrop_combo.addItems(["Default (Kitsu)", "Custom image…", "None"])
        self.backdrop_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.backdrop_combo.setAccessibleName("Backdrop image")
        form.addRow(self._flabel("Backdrop image"), self.backdrop_combo)
        orow = QHBoxLayout()
        orow.setSpacing(8)
        self.backdrop_slider = QSlider(Qt.Horizontal)
        self.backdrop_slider.setRange(5, 60)
        self.backdrop_slider.setAccessibleName("Backdrop opacity")
        self.backdrop_value = QLabel("22%")
        self.backdrop_value.setObjectName("muted")
        self.backdrop_value.setMinimumWidth(34)
        orow.addWidget(self.backdrop_slider, 1)
        orow.addWidget(self.backdrop_value)
        form.addRow(self._flabel("Backdrop opacity"), orow)
        self.backdrop_pos = QComboBox()
        self.backdrop_pos.addItems(["Bottom right", "Bottom left"])
        self.backdrop_pos.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.backdrop_pos.setAccessibleName("Backdrop position")
        form.addRow(self._flabel("Backdrop position"), self.backdrop_pos)
        lay.addLayout(form)
        lay.addWidget(wrapped_label("Shown behind the log card when it is wide enough. Custom art stays on this PC."))
        self._backdrop_loading = True
        self._load_backdrop_settings()
        self._backdrop_loading = False
        self.backdrop_combo.currentIndexChanged.connect(self._on_backdrop_mode)
        self.backdrop_slider.valueChanged.connect(self._on_backdrop_changed)
        self.backdrop_slider.sliderReleased.connect(self._persist_backdrop)
        self.backdrop_pos.currentIndexChanged.connect(self._on_backdrop_changed)

        # Preferences
        self._section(lay, "Preferences")
        self.remember_switch = self._switch(lay, "Remember these settings", "Restore the values above the next time the app opens.")
        lay.addSpacing(10)
        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(self._reset_defaults)
        self.setting_widgets.append(reset)
        lay.addWidget(reset)
        lay.addStretch(1)

        self.mode_combo.currentIndexChanged.connect(lambda _i: self._apply_mode())
        self._apply_mode()

        scroll.setWidget(inner)
        self.settings_scroll = scroll
        return scroll

    # ---- right side
    def _metric_card(self, title: str, value: str, sub: str, accent: str = "yellow", count: bool = True) -> tuple[QFrame, QLabel, QLabel]:
        card = MetricCard(accent)
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(0)
        t = ElidedLabel(title.upper())
        t.setObjectName("metricTitle")
        v = CountUpLabel(value) if count else ElidedLabel(value)
        v.setObjectName("metricValue")
        s = ElidedLabel(sub)
        s.setObjectName("metricSub")
        for w in (t, v, s):
            lay.addWidget(w)
        return card, v, s

    def _build_right_side(self) -> QWidget:
        self.vsplit = GripSplitter(Qt.Vertical)
        self.vsplit.setChildrenCollapsible(False)
        self.vsplit.setHandleWidth(6)
        self.vsplit.setMinimumWidth(420)
        self.vsplit.addWidget(self._build_top_pane())
        self.vsplit.addWidget(self._build_tabs_card())
        self.vsplit.setStretchFactor(0, 0)
        self.vsplit.setStretchFactor(1, 1)
        return self.vsplit

    def _build_top_pane(self) -> QWidget:
        pane = QWidget()
        self.top_pane = pane
        lay = QVBoxLayout(pane)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # metrics
        self.metrics_host = QWidget()
        self.metrics_grid = QGridLayout(self.metrics_host)
        self.metrics_grid.setContentsMargins(0, 0, 0, 0)
        self.metrics_grid.setHorizontalSpacing(8)
        self.metrics_grid.setVerticalSpacing(8)
        c1, self.products_lbl, _ = self._metric_card("Products collected", "0", "Search cards kept")
        c2, self.variations_lbl, _ = self._metric_card("Variation rows", "0", "Child ASIN rows captured")
        c3, self.rejected_lbl, _ = self._metric_card("Strictly rejected", "0", "Failed exact brand check")
        c4, self.elapsed_lbl, self.eta_lbl = self._metric_card("Elapsed", "00:00:00", "ETA —", "blue", count=False)
        self.metric_cards = [c1, c2, c3, c4]
        lay.addWidget(self.metrics_host)

        # progress card
        card = QFrame()
        card.setObjectName("card")
        pl = QVBoxLayout(card)
        pl.setContentsMargins(16, 14, 16, 14)
        pl.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(12)
        left = QVBoxLayout()
        left.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        for name in STEPS:
            chip = QLabel(f"○  {name}")
            chip.setObjectName("chip")
            chip.setProperty("state", "idle")
            chip.setAlignment(Qt.AlignCenter)
            chip.setMinimumHeight(26)
            top.addWidget(chip)
            self.step_chips.append(chip)
        top.addStretch(1)
        left.addLayout(top)
        self.stage_lbl = ElidedLabel("Idle")
        self.stage_lbl.setObjectName("stage")
        left.addWidget(self.stage_lbl)
        self.message_lbl = QLabel("Configure the settings, then select Start.")
        self.message_lbl.setWordWrap(True)
        self.message_lbl.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.message_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)
        lh = self.message_lbl.fontMetrics().lineSpacing()
        self.message_lbl.setMinimumHeight(lh * 2 + 2)
        self.message_lbl.setMaximumHeight(lh * 3 + 4)
        left.addWidget(self.message_lbl)
        head.addLayout(left, 1)
        self.mascot = KitsuMascot(96, self.engine)
        head.addWidget(self.mascot, 0, Qt.AlignVCenter)
        self.percent_lbl = QLabel("0%")
        self.percent_lbl.setObjectName("percent")
        self.percent_lbl.setMinimumWidth(64)
        self.percent_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        head.addWidget(self.percent_lbl, 0, Qt.AlignVCenter)
        pl.addLayout(head)
        self.progress_bar = SpeedLineProgress(self.engine)
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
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
        box.viewport().setAutoFillBackground(False)  # let the card backdrop show through
        return box

    def _build_tabs_card(self) -> QWidget:
        card = BackdropCard(self.engine)
        self.tabs_card = card
        card.setMinimumHeight(150)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 4, 12, 10)
        lay.setSpacing(6)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.tabBar().setDrawBase(False)
        self.log_edit = self._make_log()
        self.error_edit = self._make_log()
        self.tabs.addTab(self.log_edit, "Activity log")
        self.tabs.addTab(self.error_edit, "Errors && warnings")

        self.summary_scroll = QScrollArea()
        self.summary_scroll.setObjectName("summaryScroll")
        self.summary_scroll.setWidgetResizable(True)
        self.summary_scroll.setFrameShape(QFrame.NoFrame)
        self.summary_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.summary_inner = QWidget()
        self.summary_inner.setObjectName("summaryInner")
        self.summary_layout = QVBoxLayout(self.summary_inner)
        self.summary_layout.setContentsMargins(0, 10, 4, 4)
        self.summary_layout.setSpacing(6)
        self.summary_scroll.setWidget(self.summary_inner)
        self.summary_scroll.viewport().setAutoFillBackground(False)
        self.tabs.addTab(self.summary_scroll, "Summary")
        lay.addWidget(self.tabs, 1)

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
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(200)
        self._filter_timer.timeout.connect(self._apply_log_filter)
        self.log_filter.textChanged.connect(lambda _t: self._filter_timer.start())
        frow.addWidget(self.log_filter, 1)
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
        footer.setSpacing(6)
        self.counter_lbl = ElidedLabel("Warnings 0   ·   Errors 0")
        self.counter_lbl.setObjectName("muted")
        footer.addWidget(self.counter_lbl, 1)
        copy_btn = QPushButton("Copy")
        copy_btn.setToolTip("Copy the visible log to the clipboard")
        self.copy_btn = copy_btn
        save_btn = QPushButton("Save log…")
        save_btn.setToolTip("Save log  (Ctrl+S)")
        clear_btn = QPushButton("Clear logs")
        clear_btn.setToolTip("Clear logs  (Ctrl+L)")
        for b, slot in ((copy_btn, self._copy_log), (save_btn, self._save_log), (clear_btn, self._clear_logs)):
            b.setObjectName("small")
            b.clicked.connect(slot)
            footer.addWidget(b)
        lay.addLayout(footer)
        self._summary_placeholder()
        return card

    def _build_statusbar(self) -> None:
        """34 px brand strip: status on the left; counters, emblem and wordmark on the right."""
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        sb.setFixedHeight(34)
        self.status_text = ElidedLabel("Ready")
        self.status_text.setContentsMargins(10, 0, 0, 0)
        self.status_counter = QLabel("Warnings 0   ·   Errors 0")
        self.status_counter.setContentsMargins(0, 0, 14, 0)
        self.emblem = EmblemLabel(22)
        self.engine.add_sprite(self.emblem)
        self.wordmark = QLabel("BRAND CAPTURE")
        self.wordmark.setObjectName("wordmark")
        f = self.wordmark.font()
        f.setBold(True)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 2.0)
        self.wordmark.setFont(f)
        self.wordmark.setContentsMargins(8, 0, 12, 0)
        sb.addWidget(QWidget(), 0)
        sb.addWidget(self.status_text, 1)
        sb.addPermanentWidget(self.status_counter)
        sb.addPermanentWidget(self.emblem)
        sb.addPermanentWidget(self.wordmark)

    # ------------------------------------------------------------ responsive
    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_tier()
        if self.isVisible():  # freeze petals / speed lines / sprites until the resize settles
            self.engine.suspend("resizing", True)
            self._resize_timer.start()
        if self._fade_overlay is not None:
            self._fade_overlay.setGeometry(self.rect())

    def _on_resize_settled(self) -> None:
        self.engine.suspend("resizing", False)
        self._refresh_empty_state(force=False)  # swap illustration size only after the resize ends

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
        w = self.width()
        tier = (w >= 1200, w < 900, w < 1000)
        if tier == self._tier:
            return
        old = self._tier
        self._tier = tier
        wide, narrow, compact = tier
        self.toolbar_hint.setVisible(wide)
        self.subtitle.setVisible(not compact)
        side = 64 if narrow else 96
        if self.mascot.width() != side:
            self.mascot.setFixedSize(side, side)
        if old is None or old[2] != compact:
            for btn, (glyph, label) in self._toolbar_buttons.items():
                btn.setText(glyph if compact else f"{glyph}  {label}")
                btn.setMinimumWidth(40 if compact else 0)
        if old is None or old[1] != narrow:
            self.settings_button.setVisible(narrow)
            if narrow:
                self._panel_open_narrow = False
                self.settings_button.setChecked(False)
                self._show_narrow_panel(False)
            else:
                self.settings_scroll.setMaximumWidth(620)
                self.vsplit.setVisible(True)
                self.settings_scroll.setVisible(True)
                self._restore_left_width()
        self._apply_metric_cols()

    def _apply_metric_cols(self) -> None:
        if self._tier is None:
            return
        wide, narrow, _ = self._tier
        cols = 4 if (wide or narrow) else 2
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
        self.vsplit.setVisible(not open_)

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
        QTimer.singleShot(0, lambda: self._refresh_empty_state(force=False))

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
        self.status_text.setText(text)
        if hasattr(self, "mascot"):
            self._refresh_run_visuals()

    def _refresh_run_visuals(self) -> None:
        """Mascot state, speed lines, window title and taskbar progress follow the run state."""
        if self.working:
            state = "alert" if (self.paused or self.captcha_waiting) else "working"
        else:
            state = self._final_mascot
        self.mascot.setState(state)
        self._sync_speed_lines()
        self._update_title()

    def _sync_speed_lines(self) -> None:
        self.progress_bar.setStreaking(
            self.working and not self.paused and not self.captcha_waiting and not self.stopping and not REDUCE_MOTION)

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
                chip.setText(f"✓  {STEPS[index]}")
                set_prop(chip, "state", "done")
            elif index == active:
                chip.setText(f"●  {STEPS[index]}")
                set_prop(chip, "state", "active")
            else:
                chip.setText(f"○  {STEPS[index]}")
                set_prop(chip, "state", "idle")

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
        self.backdrop_pos.setCurrentIndex(1 if str(q.value("backdropPos", "right")) == "left" else 0)
        self.backdrop_value.setText(f"{self.backdrop_slider.value()}%")

    def _apply_backdrop(self, persist: bool = True) -> None:
        mode = ("default", "custom", "none")[self.backdrop_combo.currentIndex()]
        pct = self.backdrop_slider.value() if self._backdrop_opacity_set else None
        side = "left" if self.backdrop_pos.currentIndex() == 1 else "right"
        ok = self.tabs_card.configure(mode, self._backdrop_path if mode == "custom" else "", pct, side)
        if not ok:
            self.backdrop_combo.blockSignals(True)
            self.backdrop_combo.setCurrentIndex(2)
            self.backdrop_combo.blockSignals(False)
            mode = "none"
        self.backdrop_slider.setEnabled(mode != "none")
        self.backdrop_pos.setEnabled(mode != "none")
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
        q.setValue("backdropPos", "left" if self.backdrop_pos.currentIndex() == 1 else "right")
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
        is_slider = self.sender() is self.backdrop_slider
        if is_slider:
            self._backdrop_opacity_set = True
        self.backdrop_value.setText(f"{self.backdrop_slider.value()}%")
        self._apply_backdrop(persist=not is_slider)
        if is_slider and not self.backdrop_slider.isSliderDown():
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

            self._final_mascot = "idle"
            self.products_lbl.setValue(0, animate=False)
            self.variations_lbl.setValue(0, animate=False)
            self.rejected_lbl.setValue(0, animate=False)
            self.elapsed_lbl.setText("00:00:00")
            self.eta_lbl.setText("ETA calculating…")
            self.progress_bar.setValue(0)
            self.percent_lbl.setText("0%")
            self.stage_lbl.setText("Starting")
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
        self.stage_lbl.setText("Stopping")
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
        self.stage_lbl.setText(stage)
        self.message_lbl.setText(message)
        self.progress_bar.setValue(int(max(0.0, min(100.0, pct)) * 10))
        self.percent_lbl.setText(f"{int(pct)}%")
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
        self._final_mascot = {"complete": "success", "cancelled": "idle", "no_products": "error"}.get(status, "error")
        try:  # presentation only: a bad summary must not skip the visuals refresh / run log / close-after-run below
            self.elapsed_lbl.setText(self._clock(elapsed))
            self.products_lbl.setValue(int(summary.get("products", 0) or 0))
            self.variations_lbl.setValue(int(summary.get("variations", 0) or 0))
            self.rejected_lbl.setValue(int(summary.get("rejected", 0) or 0))

            if status == "complete":
                self._set_status("Completed", "ok")
                self.stage_lbl.setText("Complete")
                self.message_lbl.setText("Completed successfully.")
                self.progress_bar.setValue(1000)
                self.percent_lbl.setText("100%")
                self.eta_lbl.setText("Finished")
                self._update_steps(len(STEPS), all_done=True)
                self._write_log("Run completed successfully.", "success")
                self.status_badge.pulse_once()
            elif status == "cancelled":
                self._set_status("Stopped", "warn")
                self.stage_lbl.setText("Stopped")
                self.message_lbl.setText("Run stopped. Any available partial results have been saved.")
                self.eta_lbl.setText("Stopped")
                self._write_log("Run stopped; partial output may be available in the output folder.", "warning")
            elif status == "no_products":
                self._set_status("No products", "warn")
                self.stage_lbl.setText("No products")
                self.message_lbl.setText(
                    "No product pages could be captured. Check the ASINs and the Errors & warnings tab."
                    if self._summary_is_asin(summary)
                    else "No products were found. Check the search phrase and diagnostic HTML.")
                self.eta_lbl.setText("Finished")
                self._write_log("No products found.", "warning")
            else:
                self._set_status("Error", "error")
                self.stage_lbl.setText("Error")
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
            self._empty_mode_cur = self._empty_mode()
            self.summary_layout.addWidget(EmptyState(
                self.engine, PAL["name"] == "Dark", "Ready when you are — add keywords and press Start",
                mode=self._empty_mode_cur))
            self._empty_state_shown = True
        else:
            self._empty_state_shown = False
            lbl = wrapped_label(text, "muted")
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setContentsMargins(0, 40, 0, 40)
            self.summary_layout.addWidget(lbl)
        self.summary_layout.addStretch(1)

    def _empty_mode(self) -> str:
        h = self.tabs_card.height() - 130  # card minus tab bar, filter row and footer
        return "full" if h >= 270 else "compact" if h >= 190 else "mini" if h >= 100 else "text"

    def _refresh_empty_state(self, force: bool = True) -> None:
        """Reload the theme-specific empty-state art after a theme change."""
        if getattr(self, "_empty_state_shown", False) and hasattr(self, "summary_layout"):
            mode = self._empty_mode()
            if force or mode != getattr(self, "_empty_mode_cur", None):
                self._empty_mode_cur = mode
                self._summary_placeholder()

    def _show_summary(self, summary: dict[str, Any], elapsed: float) -> None:
        self._clear_summary()
        self._empty_state_shown = False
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
