"""Regression test for the 1.1.0 startup crash: the mouse wheel must never recurse through WheelGuard.

1.1.0 forwarded wheel events to a scroll bar, which is itself a slider, so WheelGuard caught its own event
again and again until Python's stack overflowed (0xC00000FD) and the app closed. Any scroll in the window
triggered it. This test sends a real wheel event to every input in the main window.

Needs PySide6 (installed in the Windows build job); skipped elsewhere.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import (
        QAbstractSlider, QAbstractSpinBox, QApplication, QComboBox, QPlainTextEdit, QScrollArea, QScrollBar,
        QTextBrowser,
    )
except ImportError:  # pragma: no cover - PySide6 is not installed in the Linux test job
    QApplication = None  # type: ignore[assignment]


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class WheelGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import brand_capture_gui as g

        cls.g = g
        cls.tmp = tempfile.TemporaryDirectory()
        ini = os.path.join(cls.tmp.name, "settings.ini")
        orig = g.QSettings

        class IsolatedSettings(orig):  # never touch the real user settings
            def __init__(self, *_a) -> None:
                super().__init__(ini, QSettings.IniFormat)

        g.QSettings = IsolatedSettings
        g.SETTINGS_FILE = Path(cls.tmp.name) / "settings.json"
        g.app_updater = None
        g.CrashReporter.install = lambda self: None  # let errors surface in the test

        cls.app = QApplication.instance() or QApplication(sys.argv)
        cls.guard = g.WheelGuard(cls.app)
        cls.depth = 0
        cls.max_depth = 0
        original_filter = g.WheelGuard.eventFilter

        def counting_filter(guard, obj, event):  # type: ignore[no-untyped-def]
            if event.type() != g.QEvent.Wheel:
                return original_filter(guard, obj, event)
            cls.depth += 1
            cls.max_depth = max(cls.max_depth, cls.depth)
            try:
                if cls.depth > 20:
                    return True  # stop a runaway loop here so the test fails instead of crashing
                return original_filter(guard, obj, event)
            finally:
                cls.depth -= 1

        g.WheelGuard.eventFilter = counting_filter
        cls.app.installEventFilter(cls.guard)
        cls.window = g.MainWindow()
        cls.window.resize(1280, 720)
        cls.window.show()
        cls.app.processEvents()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.app.removeEventFilter(cls.guard)
        cls.window.hide()
        cls.window.deleteLater()
        cls.app.processEvents()

    def wheel(self, widget, dy: int = -120) -> None:  # type: ignore[no-untyped-def]
        pos = QPointF(widget.width() / 2, widget.height() / 2)
        event = QWheelEvent(
            pos, QPointF(widget.mapToGlobal(pos.toPoint())), QPoint(0, 0), QPoint(0, dy),
            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False,
        )
        QApplication.sendEvent(widget, event)
        self.app.processEvents()

    def test_wheel_never_recurses_and_never_edits_unfocused_inputs(self) -> None:
        w = self.window
        targets = (
            w.findChildren(QComboBox) + w.findChildren(QAbstractSlider) + w.findChildren(QAbstractSpinBox)
            + w.findChildren(QPlainTextEdit) + w.findChildren(QTextBrowser)
        )
        self.assertGreater(len(targets), 10)
        for target in targets:
            before = self._value(target)
            self.wheel(target)
            if not isinstance(target, QScrollBar):
                self.assertEqual(before, self._value(target), f"wheel changed unfocused {type(target).__name__}")
        self.assertLessEqual(self.max_depth, 3, "WheelGuard re-entered itself (stack-overflow crash in 1.1.0)")

    def test_wheel_never_edits_inputs_even_with_focus(self) -> None:
        # 1.1.1 let the wheel through once an input had focus, and Qt focuses combos and spin boxes on a real
        # wheel event before filters run, so hovering and scrolling still changed values.
        w = self.window
        targets = [
            t for t in w.findChildren(QComboBox) + w.findChildren(QAbstractSlider) + w.findChildren(QAbstractSpinBox)
            if not isinstance(t, QScrollBar)
        ]
        for target in targets:
            self.assertNotEqual(
                target.focusPolicy(), Qt.WheelFocus, f"{type(target).__name__} {target.objectName()} takes wheel focus",
            )
            target.setFocus(Qt.MouseFocusReason)
            self.app.processEvents()
            before = self._value(target)
            self.wheel(target)
            self.wheel(target, 120)
            self.assertEqual(before, self._value(target), f"wheel changed focused {type(target).__name__}")

    def test_wheel_over_dropdown_scrolls_the_settings_panel(self) -> None:
        combo = self.window.backdrop_combo
        area = combo.parentWidget()
        while not isinstance(area, QScrollArea):
            area = area.parentWidget()
        bar = area.verticalScrollBar()
        bar.setValue(bar.maximum() // 2)
        start, index = bar.value(), combo.currentIndex()
        self.wheel(combo, -360)
        self.assertNotEqual(start, bar.value(), "the settings panel did not scroll")
        self.assertEqual(index, combo.currentIndex())

    @staticmethod
    def _value(widget):  # type: ignore[no-untyped-def]
        if isinstance(widget, QComboBox):
            return widget.currentIndex()
        if isinstance(widget, (QAbstractSlider, QAbstractSpinBox)) and not isinstance(widget, QScrollBar):
            return widget.value() if hasattr(widget, "value") else widget.text()
        return None


if __name__ == "__main__":
    unittest.main()
