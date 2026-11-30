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
from collections import deque
from datetime import datetime
from pathlib import Path
from string import Template
from typing import Any

from PySide6.QtCore import QObject, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QPixmap,
    QAction, QActionGroup, QColor, QFont, QFontMetrics, QIcon, QPainter, QPalette, QPen, QTextOption,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QProgressDialog, QPushButton, QScrollArea, QSizePolicy, QSplitter, QSplitterHandle, QTabWidget, QTextBrowser,
    QVBoxLayout, QWidget,
)

from app_version import APP_VERSION
from scraper_engine import (
    DEFAULT_BRAND_NAME, DEFAULT_FILTER_BY_BRAND, DEFAULT_HEADLESS, DEFAULT_MAX_PDP,
    DEFAULT_OUTPUT_DIR, DEFAULT_PAGES, DEFAULT_PLATFORM, DEFAULT_STRICT_BRAND_MATCH,
    DEFAULT_ZIP_CODE, PLATFORMS, AmazonScraper, parse_keywords,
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


def resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, rel)


# =============================================================================
#                                   THEME
# =============================================================================
def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def tint(hex_color: str, alpha: float) -> str:
    r, g, b = _rgb(hex_color)
    return f"rgba({r},{g},{b},{int(round(255 * alpha))})"


def build_palette(name: str) -> dict[str, str]:
    if name == "Light":
        p = {
            "bg": "#F6F7FB", "surface": "#FFFFFF", "raised": "#EEF1F7", "input": "#F6F7FB",
            "border": "#E3E6EE", "track": "#C5CBD9", "text": "#151821", "muted": "#5F6B7F",
            "accent_fg": "#2B6BE0", "success_fg": "#1B9A55", "warning_fg": "#B26A00",
            "danger_fg": "#D12F2F", "log_info": "#2A3042", "log_time": "#8A93A6",
        }
    else:
        p = {
            "bg": "#0F1115", "surface": "#161A21", "raised": "#1C212B", "input": "#0F1115",
            "border": "#262C38", "track": "#3A4254", "text": "#E6E8EE", "muted": "#8A93A6",
            "accent_fg": "#7FA8FF", "success_fg": "#2FBF71", "warning_fg": "#F2A93B",
            "danger_fg": "#F05252", "log_info": "#D5D9E3", "log_time": "#6B7488",
        }
    p.update({
        "name": name,
        "accent": "#4F8CFF", "accent_hover": "#6A9DFF", "on_accent": "#FFFFFF",
        "success": "#2FBF71", "warning": "#F2A93B", "danger": "#F05252",
    })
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
QMenuBar::item { background: transparent; padding: 4px 10px; border-radius: 6px; }
QMenuBar::item:selected { background: $hover; }
QMenu { background: $surface; border: 1px solid $border; padding: 6px; border-radius: 8px; }
QMenu::item { padding: 6px 28px 6px 20px; border-radius: 6px; }
QMenu::item:selected { background: $accent_soft; }
QMenu::separator { height: 1px; background: $border; margin: 4px 8px; }

QFrame#header { background: $surface; border-bottom: 1px solid $border; }
QFrame#toolbar { background: $bg; border-bottom: 1px solid $border; }
QFrame#updateBanner { background: $accent_soft; border-top: 1px solid $accent_line; }
QLabel#updateText { color: $text; font-weight: 600; }
QLabel#appMark { background: $accent; color: $on_accent; border-radius: 8px; font-size: 13pt; font-weight: 700; }
QLabel#appName { font-size: 12pt; font-weight: 600; }
QLabel#appVersion { color: $muted; }
QLabel#subtitle { color: $muted; }
QLabel#muted, QLabel#hint { color: $muted; }
QLabel#hint { font-size: 9pt; }
QLabel#fieldLabel { color: $muted; font-size: 9pt; }
QLabel#section { color: $muted; font-size: 8pt; font-weight: 700; }
QLabel#panelTitle { font-size: 12pt; font-weight: 600; }
QFrame#hline { background: $border; max-height: 1px; min-height: 1px; border: none; }
QFrame#vline { background: $border; max-width: 1px; min-width: 1px; border: none; }

QFrame#card { background: $surface; border: 1px solid $border; border-radius: 10px; }
QFrame#metricCard, QFrame#statCard, QFrame#fileRow { background: $surface; border: 1px solid $border; border-radius: 10px; }
QFrame#statCard, QFrame#fileRow { background: $raised; border-color: $raised; border-radius: 8px; }
QLabel#metricTitle { color: $muted; font-size: 8pt; font-weight: 600; }
QLabel#metricValue { font-size: 20pt; font-weight: 600; }
QLabel#metricSub { color: $muted; font-size: 9pt; }
QLabel#percent { font-size: 20pt; font-weight: 700; }
QLabel#stage { font-weight: 600; }
QLabel#rowTitle { font-weight: 600; }

QScrollArea#settingsScroll { background: $surface; border: 1px solid $border; border-radius: 10px; }
QScrollArea#settingsScroll > QWidget > QWidget { background: transparent; }
QWidget#settingsInner, QWidget#summaryInner { background: transparent; }
QScrollArea#summaryScroll { background: transparent; border: none; }
QScrollArea#summaryScroll > QWidget > QWidget { background: transparent; }

QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox {
    background: $input; border: 1px solid $border; border-radius: 8px; padding: 6px 10px;
    selection-background-color: $accent; selection-color: $on_accent;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: $accent; }
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled { color: $dim; background: $raised; }
QPlainTextEdit#logView { border: 1px solid $border; border-radius: 8px; padding: 6px 8px; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url($chevron); width: 12px; height: 12px; }
QComboBox QAbstractItemView {
    background: $surface; border: 1px solid $border; selection-background-color: $accent_soft;
    selection-color: $text; outline: 0; padding: 4px;
}

QPushButton {
    background: $raised; border: 1px solid $border; border-radius: 8px; padding: 7px 14px; color: $text;
}
QPushButton:hover { border-color: $accent; background: $hover; }
QPushButton:pressed { background: $accent_soft; }
QPushButton:disabled { color: $dim; background: transparent; border-color: $border; }
QPushButton:checked { background: $accent_soft; border-color: $accent; color: $accent_fg; }
QPushButton#primary { background: $accent; border: 1px solid $accent; color: $on_accent; font-weight: 600; }
QPushButton#primary:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#primary:disabled { background: $raised; border-color: $border; color: $dim; }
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
QPushButton#bannerBtn { padding: 3px 12px; font-size: 9pt; }
QPushButton#bannerClose { background: transparent; border: none; padding: 2px 8px; color: $muted; font-size: 11pt; }
QPushButton#bannerClose:hover { color: $text; background: $hover; }

QTabWidget::pane { border: none; border-top: 1px solid $border; top: -1px; }
QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: $muted; padding: 8px 14px; border: none; border-bottom: 2px solid transparent; margin-right: 4px; }
QTabBar::tab:selected { color: $text; border-bottom: 2px solid $accent; font-weight: 600; }
QTabBar::tab:hover:!selected { color: $text; }

QLabel#chip { background: $raised; color: $muted; border: 1px solid transparent; border-radius: 13px; padding: 3px 12px; }
QLabel#chip[state="active"] { background: $accent_soft; color: $accent_fg; border-color: $accent_line; font-weight: 600; }
QLabel#chip[state="done"] { background: $success_soft; color: $success_fg; border-color: $success_line; }

QLabel#badge { background: $raised; color: $muted; border-radius: 13px; padding: 4px 14px; font-weight: 600; }
QLabel#badge[state="running"] { background: $accent_soft; color: $accent_fg; }
QLabel#badge[state="warn"] { background: $warning_soft; color: $warning_fg; }
QLabel#badge[state="ok"] { background: $success_soft; color: $success_fg; }
QLabel#badge[state="error"] { background: $danger_soft; color: $danger_fg; }

QFrame#banner { border-radius: 10px; border: 1px solid $border; background: $raised; }
QFrame#banner[tone="ok"] { background: $success_soft; border-color: $success_line; }
QFrame#banner[tone="warn"] { background: $warning_soft; border-color: $warning_line; }
QFrame#banner[tone="error"] { background: $danger_soft; border-color: $danger_line; }
QLabel#bannerTitle { font-size: 12pt; font-weight: 600; }
QLabel#bannerTitle[tone="ok"] { color: $success_fg; }
QLabel#bannerTitle[tone="warn"] { color: $warning_fg; }
QLabel#bannerTitle[tone="error"] { color: $danger_fg; }

QProgressBar { background: $input; border: 1px solid $border; border-radius: 6px; min-height: 10px; max-height: 10px; }
QProgressBar::chunk { background: $accent; border-radius: 5px; }
QProgressDialog QProgressBar { min-height: 14px; max-height: 14px; }

QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar::handle:vertical { background: $track; border-radius: 4px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background: $muted; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 2px; }
QScrollBar::handle:horizontal { background: $track; border-radius: 4px; min-width: 32px; }
QScrollBar::handle:horizontal:hover { background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }


QStatusBar { background: $surface; border-top: 1px solid $border; }
QStatusBar::item { border: none; }
QStatusBar QLabel { color: $muted; }
""")


def _chevron_path() -> str:
    """Render a small chevron PNG for the combo-box arrow (QSS needs an image file)."""
    import tempfile
    from PySide6.QtGui import QPixmap
    path = Path(tempfile.gettempdir()) / f"brandcapture_chevron_{PAL['name']}.png"
    try:
        pm = QPixmap(24, 24)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(PAL["muted"]), 2.6)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.drawLine(6, 9, 12, 15)
        p.drawLine(12, 15, 18, 9)
        p.end()
        pm.save(str(path), "PNG")
    except Exception:
        pass
    return path.as_posix()


def build_qss() -> str:
    return QSS_TEMPLATE.substitute(dict(PAL, chevron=_chevron_path()))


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
    p.setColor(QPalette.Highlight, c(PAL["accent"]))
    p.setColor(QPalette.HighlightedText, c("#FFFFFF"))
    p.setColor(QPalette.PlaceholderText, c(PAL["muted"]))
    p.setColor(QPalette.Link, c(PAL["accent_fg"]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, c(PAL["muted"]))
    return p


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
#                                MAIN WINDOW
# =============================================================================
class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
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

        self.start_time = 0.0
        self.end_time: float | None = None
        self.pause_started = 0.0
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

        theme = str(self.qsettings.value("theme", "Dark"))
        self._set_palette(theme if theme in ("Dark", "Light") else "Dark")

        self._build_menu()
        self._build_ui()
        self._load_settings()
        self._connect_bridge()
        self._sync_buttons()
        self._restore_layout()

        self.tick_timer = QTimer(self)
        self.tick_timer.setInterval(500)
        self.tick_timer.timeout.connect(self._tick)
        self.tick_timer.start()
        QTimer.singleShot(1500, self._startup_update_check)

    # ------------------------------------------------------------------ theme
    def _set_palette(self, name: str) -> None:
        global PAL
        PAL = build_palette(name)

    def _apply_theme(self, name: str, persist: bool = True) -> None:
        self._set_palette(name)
        app = QApplication.instance()
        app.setPalette(build_qpalette())
        app.setStyleSheet(build_qss())
        for t in self.toggles:
            t.update()
        self._rerender_logs()
        apply_dark_titlebar(self, name == "Dark")
        if persist:
            self.qsettings.setValue("theme", name)
        if hasattr(self, "act_dark"):
            (self.act_dark if name == "Dark" else self.act_light).setChecked(True)

    # ------------------------------------------------------------------- menu
    def _build_menu(self) -> None:
        bar = self.menuBar()
        view = bar.addMenu("&View")
        group = QActionGroup(self)
        group.setExclusive(True)
        self.act_dark = QAction("Dark theme", self, checkable=True)
        self.act_light = QAction("Light theme", self, checkable=True)
        for act in (self.act_dark, self.act_light):
            group.addAction(act)
            view.addAction(act)
        (self.act_dark if PAL["name"] == "Dark" else self.act_light).setChecked(True)
        self.act_dark.triggered.connect(lambda: self._apply_theme("Dark"))
        self.act_light.triggered.connect(lambda: self._apply_theme("Light"))
        view.addSeparator()
        act_reset = QAction("Reset layout", self)
        act_reset.triggered.connect(self._reset_layout)
        view.addAction(act_reset)

        helpm = bar.addMenu("&Help")
        self.act_check_update = QAction("Check for updates…", self)
        self.act_check_update.triggered.connect(lambda: self._check_updates(manual=True))
        helpm.addAction(self.act_check_update)
        act_about = QAction("About", self)
        act_about.triggered.connect(self._show_about)
        helpm.addAction(act_about)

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

        row = QHBoxLayout()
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
        self.status_badge = QLabel("Ready")
        self.status_badge.setObjectName("badge")
        self.status_badge.setAlignment(Qt.AlignCenter)
        self.status_badge.setMinimumSize(130, 26)
        row.addWidget(mark)
        row.addWidget(name)
        row.addWidget(self.version_label)
        row.addSpacing(8)
        row.addWidget(self.subtitle, 100)
        row.addStretch(1)
        row.addWidget(self.status_badge)
        outer.addLayout(row)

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
        btn_go = QPushButton("Update now")
        btn_go.setObjectName("primary")
        btn_go.setProperty("compact", True)
        btn_go.clicked.connect(self._update_now)
        btn_close = QPushButton("×")
        btn_close.setObjectName("bannerClose")
        btn_close.setToolTip("Dismiss")
        btn_close.clicked.connect(lambda: self.update_banner.setVisible(False))
        ub.addWidget(self.update_text, 1)
        ub.addWidget(btn_new)
        ub.addWidget(btn_go)
        ub.addWidget(btn_close)
        self.update_banner.setVisible(False)
        outer.addWidget(self.update_banner)
        return header

    # ---- toolbar
    def _tool_button(self, glyph: str, label: str, name: str, slot: Any) -> QPushButton:
        btn = QPushButton(f"{glyph}  {label}")
        btn.setObjectName(name)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setMinimumHeight(36)
        btn.setToolTip(label)
        btn.clicked.connect(slot)
        self._toolbar_buttons[btn] = (glyph, label)
        return btn

    def _build_toolbar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("toolbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(8)
        self.start_button = self._tool_button("▶", "Start", "primary", self._start_run)
        self.pause_button = self._tool_button("⏸", "Pause", "warn", self._pause_run)
        self.resume_button = self._tool_button("⏵", "Resume", "ok", self._resume_run)
        self.stop_button = self._tool_button("⏹", "Stop", "danger", self._stop_run)
        for b in (self.start_button, self.pause_button, self.resume_button, self.stop_button):
            row.addWidget(b)
        row.addSpacing(4)
        row.addWidget(vline())
        row.addSpacing(4)
        self.open_folder_button = self._tool_button("📂", "Open output folder", "", self._open_output_folder)
        self.settings_button = self._tool_button("⚙", "Settings", "", self._toggle_settings_panel)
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
        self.brand_edit = QPlainTextEdit(DEFAULT_BRAND_NAME)
        self.brand_edit.setFixedHeight(88)
        self.brand_edit.setTabChangesFocus(True)
        self.brand_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setting_widgets.append(self.brand_edit)
        form.addRow(self._flabel("Brand / search terms (comma or line separated)"), self.brand_edit)
        lay.addLayout(form)
        lay.addWidget(wrapped_label("Multiple keywords run sequentially, generating a separate output file for each."))
        form = self._form()
        self.zip_edit = self._line_edit(DEFAULT_ZIP_CODE)
        form.addRow(self._flabel("Delivery ZIP / postal code"), self.zip_edit)
        lay.addLayout(form)

        # Limits
        self._section(lay, "Limits")
        form = self._form()
        self.pages_edit = self._line_edit(str(DEFAULT_PAGES))
        self.max_pdp_edit = self._line_edit(str(DEFAULT_MAX_PDP))
        form.addRow(self._flabel("Search pages"), self.pages_edit)
        form.addRow(self._flabel("Max product pages (0 = all)"), self.max_pdp_edit)
        lay.addLayout(form)

        # Output
        self._section(lay, "Output")
        form = self._form()
        folder_row = QHBoxLayout()
        folder_row.setSpacing(6)
        self.outdir_edit = self._line_edit(DEFAULT_OUTPUT_DIR)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse_folder)
        self.setting_widgets.append(browse)
        folder_row.addWidget(self.outdir_edit, 1)
        folder_row.addWidget(browse)
        form.addRow(self._flabel("Output folder"), folder_row)
        lay.addLayout(form)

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

        # Preferences
        self._section(lay, "Preferences")
        self.remember_switch = self._switch(lay, "Remember these settings", "Restore the values above the next time the app opens.")
        lay.addSpacing(10)
        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(self._reset_defaults)
        self.setting_widgets.append(reset)
        lay.addWidget(reset)
        lay.addStretch(1)

        scroll.setWidget(inner)
        self.settings_scroll = scroll
        return scroll

    # ---- right side
    def _metric_card(self, title: str, value: str, sub: str) -> tuple[QFrame, QLabel, QLabel]:
        card = QFrame()
        card.setObjectName("metricCard")
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(0)
        t = ElidedLabel(title.upper())
        t.setObjectName("metricTitle")
        v = ElidedLabel(value)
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
        c4, self.elapsed_lbl, self.eta_lbl = self._metric_card("Elapsed", "00:00:00", "ETA —")
        self.metric_cards = [c1, c2, c3, c4]
        lay.addWidget(self.metrics_host)

        # progress card
        card = QFrame()
        card.setObjectName("card")
        pl = QVBoxLayout(card)
        pl.setContentsMargins(16, 14, 16, 14)
        pl.setSpacing(6)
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
        self.percent_lbl = QLabel("0%")
        self.percent_lbl.setObjectName("percent")
        top.addWidget(self.percent_lbl)
        pl.addLayout(top)
        self.stage_lbl = ElidedLabel("Idle")
        self.stage_lbl.setObjectName("stage")
        pl.addWidget(self.stage_lbl)
        self.message_lbl = QLabel("Configure the settings, then select Start.")
        self.message_lbl.setWordWrap(True)
        self.message_lbl.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.message_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)
        lh = self.message_lbl.fontMetrics().lineSpacing()
        self.message_lbl.setMinimumHeight(lh * 2 + 2)
        self.message_lbl.setMaximumHeight(lh * 3 + 4)
        pl.addWidget(self.message_lbl)
        self.progress_bar = QProgressBar()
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
        return box

    def _build_tabs_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("card")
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
        self.tabs.addTab(self.summary_scroll, "Summary")
        lay.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.counter_lbl = QLabel("Warnings 0   ·   Errors 0")
        self.counter_lbl.setObjectName("muted")
        footer.addWidget(self.counter_lbl)
        footer.addStretch(1)
        save_btn = QPushButton("Save log…")
        clear_btn = QPushButton("Clear logs")
        for b, slot in ((save_btn, self._save_log), (clear_btn, self._clear_logs)):
            b.setObjectName("small")
            b.clicked.connect(slot)
            footer.addWidget(b)
        lay.addLayout(footer)
        self._summary_placeholder()
        return card

    def _build_statusbar(self) -> None:
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        self.status_text = ElidedLabel("Ready")
        self.status_text.setContentsMargins(10, 0, 0, 0)
        self.status_counter = QLabel("Warnings 0   ·   Errors 0")
        self.status_counter.setContentsMargins(0, 0, 10, 0)
        sb.addWidget(self.status_text, 1)
        sb.addPermanentWidget(self.status_counter)

    # ------------------------------------------------------------ responsive
    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_tier()

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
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

    def _restore_layout(self) -> None:
        s = self.qsettings
        geo = s.value("geometry")
        if geo:
            try:
                self.restoreGeometry(geo)
            except Exception:
                geo = None
        if not geo:
            self.resize(1280, 840)
        hs, vs = s.value("splitterH"), s.value("splitterV")
        ok = False
        try:
            if hs and vs:
                ok = bool(self.hsplit.restoreState(hs)) and bool(self.vsplit.restoreState(vs))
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
        s.setValue("theme", PAL["name"])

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
        self.brand_edit.setPlainText(DEFAULT_BRAND_NAME)
        self.zip_edit.setText(DEFAULT_ZIP_CODE)
        self.pages_edit.setText(str(DEFAULT_PAGES))
        self.max_pdp_edit.setText(str(DEFAULT_MAX_PDP))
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
        for key, edit in (("zip", self.zip_edit), ("pages", self.pages_edit),
                          ("max_pdp", self.max_pdp_edit), ("outdir", self.outdir_edit)):
            if key in data:
                edit.setText(str(data[key]))
                edit.setCursorPosition(0)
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
                    "zip": self.zip_edit.text(),
                    "pages": self.pages_edit.text(),
                    "max_pdp": self.max_pdp_edit.text(),
                    "outdir": self.outdir_edit.text(),
                    "filter": self.filter_switch.isChecked(),
                    "strict": self.strict_switch.isChecked(),
                    "headless": self.headless_switch.isChecked(),
                }, indent=2), encoding="utf-8")
            elif SETTINGS_FILE.exists():
                SETTINGS_FILE.write_text(json.dumps({"remember": False}), encoding="utf-8")
        except Exception:
            pass

    def _lock_settings(self, locked: bool) -> None:
        for w in self.setting_widgets:
            w.setEnabled(not locked)

    def _read_config(self) -> dict[str, Any] | None:
        raw_brand = self.brand_edit.toPlainText().strip()
        keywords = parse_keywords(raw_brand)
        outdir = self.outdir_edit.text().strip()
        zip_code = self.zip_edit.text().strip()
        if not keywords:
            QMessageBox.warning(self, "Missing search terms", "Enter at least one brand or search phrase.")
            return None
        try:
            pages = int(self.pages_edit.text().strip())
            max_pdp = int(self.max_pdp_edit.text().strip())
            if pages < 1:
                raise ValueError
            if max_pdp < 0:
                raise ValueError
        except ValueError:
            QMessageBox.warning(
                self, "Invalid number",
                "Search pages must be at least 1. Max product pages must be 0 or a positive integer.")
            return None
        if not outdir:
            QMessageBox.warning(self, "Missing output folder", "Choose an output folder.")
            return None
        try:
            os.makedirs(outdir, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, "Output folder error", f"Cannot use this output folder:\n{exc}")
            return None
        return {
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
        can_pause = self.working and not self.paused and not self.stopping
        can_resume = self.working and (self.paused or self.captcha_waiting) and not self.stopping
        self.start_button.setEnabled(not self.working)
        self.pause_button.setEnabled(can_pause)
        self.resume_button.setEnabled(can_resume)
        self.stop_button.setEnabled(self.working and not self.stopping)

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

        self.cancel_event = threading.Event()
        self.resume_event = threading.Event()
        self.pause_event = threading.Event()
        self.last_config = config
        self.working = True
        self.paused = False
        self.stopping = False
        self.captcha_waiting = False
        self.start_time = time.time()
        self.end_time = None
        self.paused_total = 0.0
        self.last_percent = 0.0
        self.warning_count = 0
        self.error_count = 0
        self._update_counter()
        self._clear_box("err")

        self.products_lbl.setText("0")
        self.variations_lbl.setText("0")
        self.rejected_lbl.setText("0")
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
        self._lock_settings(True)
        self._sync_buttons()
        self._write_log("Run started. The browser will open in a separate window unless headless mode is selected.", "info")

        self.worker = threading.Thread(target=self._worker_main, args=(config,), daemon=True)
        self.worker.start()

    def _worker_main(self, config: dict[str, Any]) -> None:
        """Runs on the worker thread. Only emits signals; never touches widgets."""
        cancel_event, resume_event, pause_event = self.cancel_event, self.resume_event, self.pause_event
        bridge = self.bridge
        try:
            scraper = AmazonScraper(
                platform=config["platform"],
                zip_code=config["zip"],
                brands=config.get("keywords") or [config["brand"]],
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
        except Exception as exc:
            bridge.error.emit(str(exc), traceback.format_exc())

    def _pause_run(self) -> None:
        if not self.working or self.paused or self.stopping:
            return
        self.paused = True
        self.pause_started = time.time()
        self.pause_event.set()
        self._set_status("Pausing…", "warn")
        self._write_log("Pause requested. The scraper will hold after its current browser action finishes.", "info")
        self._sync_buttons()

    def _resume_run(self) -> None:
        if not self.working or self.stopping:
            return
        if self.captcha_waiting:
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
        self.cancel_event.set()
        self.resume_event.set()
        self.pause_event.clear()
        self._set_status("Stopping…", "warn")
        self.stage_lbl.setText("Stopping")
        self.message_lbl.setText("Stop requested; waiting for the current browser action to finish…")
        self._write_log("Stop requested.", "warning")
        self._sync_buttons()

    # ----------------------------------------------------------------- events
    def _on_captcha(self, msg: str) -> None:
        if self.working and not self.stopping:
            self.captcha_waiting = True
            self._set_status("CAPTCHA required", "warn")
            self.message_lbl.setText("CAPTCHA detected — solve it in the browser window, then click Resume.")
            self._sync_buttons()

    def _on_paused(self) -> None:
        if self.working and self.paused and not self.stopping:
            self._set_status("Paused", "warn")
            self.message_lbl.setText("Paused. Click Resume to continue.")

    def _on_error(self, error: str, trace: str) -> None:
        self._write_log(f"Fatal error: {error}", "error")
        self._write_log(trace, "error")
        self.tabs.setCurrentIndex(1)
        self._finish_run({
            "status": "error",
            "products": self._to_int(self.products_lbl.text()),
            "variations": self._to_int(self.variations_lbl.text()),
            "rejected": self._to_int(self.rejected_lbl.text()),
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
        self.products_lbl.setText(str(products))
        self.variations_lbl.setText(str(variations))
        self.rejected_lbl.setText(str(rejected))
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
        return max(0.0, now - self.start_time - self.paused_total - paused_now)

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

    def _tick(self) -> None:
        if not self.working:
            return
        elapsed = self._elapsed()
        self.elapsed_lbl.setText(self._clock(elapsed))
        if self.paused:
            self.eta_lbl.setText("Paused")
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
            for ts, msg, level, prefix in self._entries[key]:
                box.appendHtml(self._line_html(ts, msg, level, prefix))
            box.verticalScrollBar().setValue(box.verticalScrollBar().maximum())
            box.setUpdatesEnabled(True)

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
        if self.paused:
            self.paused_total += time.time() - self.pause_started
        self.end_time = time.time()
        self.working = False
        self.paused = False
        self.stopping = False
        self.captcha_waiting = False
        self.pause_event.clear()
        self._lock_settings(False)
        self._sync_buttons()

        elapsed = self._elapsed()
        self.elapsed_lbl.setText(self._clock(elapsed))
        self.products_lbl.setText(str(summary.get("products", 0)))
        self.variations_lbl.setText(str(summary.get("variations", 0)))
        self.rejected_lbl.setText(str(summary.get("rejected", 0)))
        status = summary.get("status", "error")

        if status == "complete":
            self._set_status("Completed", "ok")
            self.stage_lbl.setText("Complete")
            self.message_lbl.setText("Completed successfully.")
            self.progress_bar.setValue(1000)
            self.percent_lbl.setText("100%")
            self.eta_lbl.setText("Finished")
            self._update_steps(len(STEPS), all_done=True)
            self._write_log("Run completed successfully.", "success")
        elif status == "cancelled":
            self._set_status("Stopped", "warn")
            self.stage_lbl.setText("Stopped")
            self.message_lbl.setText("Run stopped. Any available partial results have been saved.")
            self.eta_lbl.setText("Stopped")
            self._write_log("Run stopped; partial output may be available in the output folder.", "warning")
        elif status == "no_products":
            self._set_status("No products", "warn")
            self.stage_lbl.setText("No products")
            self.message_lbl.setText("No products were found. Check the search phrase and diagnostic HTML.")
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
        if self.close_after_run:
            QTimer.singleShot(200, self.close)

    # ---------------------------------------------------------------- summary
    def _clear_summary(self) -> None:
        lay = self.summary_layout
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _summary_placeholder(self, text: str = "The completion summary will appear here when a run finishes.") -> None:
        self._clear_summary()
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
            btn = QPushButton("Open folder" if folder else "Open file")
            btn.setObjectName("primary")
            btn.setProperty("compact", True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, p=path: self._open_path(p))
            hl.addWidget(btn)
        self.summary_layout.addWidget(row)

    # ------------------------------------------------------------------ files
    def _open_path(self, path: str) -> None:
        try:
            if hasattr(os, "startfile"):
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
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
        if self.working:
            answer = QMessageBox.question(
                self, "Scraper is running",
                "Cancel the current run and close the application after it stops?")
            if answer == QMessageBox.Yes:
                self.close_after_run = True
                self.stopping = True
                if self.paused:
                    self.paused = False
                    self.paused_total += time.time() - self.pause_started
                self.cancel_event.set()
                self.resume_event.set()
                self.pause_event.clear()
                self._set_status("Stopping before close…", "warn")
                self._sync_buttons()
            event.ignore()
            return
        self._save_settings()
        self._save_layout()
        event.accept()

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
        dlg = QProgressDialog(f"Downloading version {info.version}…", "", 0, 100, self)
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
            dlg.close()
            dlg.deleteLater()
        if err:
            QMessageBox.critical(self, "Update failed", err)
            return
        try:
            app_updater.launch_installer(Path(path), silent=True)
        except Exception as exc:
            QMessageBox.critical(self, "Update failed", f"Could not start the installer:\n{exc}")
            return
        self._save_settings()
        self._save_layout()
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

    window = MainWindow()
    if not icon.isNull():
        window.setWindowIcon(icon)
    window._apply_theme(PAL["name"], persist=False)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
