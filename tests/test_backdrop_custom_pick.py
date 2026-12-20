"""Offscreen test: picking "Custom image…" never opens the file dialog inside the dropdown's own click handler.

The dialog runs a nested event loop. Opened from inside ComboPopup's item click, the popup (WA_DeleteOnClose) and its
list could be deleted while that loop ran, and Qt then returned into the freed list: a native access violation in
Qt6Widgets.dll that no Python excepthook sees (Brand Capture 1.1.4 crashed this way on every custom image upload).
"""
import inspect
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class BackdropCustomPickTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import brand_capture_gui as g

        cls.g = g
        cls.tmp = tempfile.TemporaryDirectory()
        ini = os.path.join(cls.tmp.name, "settings.ini")

        class IsolatedSettings(g.QSettings):
            def __init__(self, *_a) -> None:
                super().__init__(ini, QSettings.IniFormat)

        cls._orig = (g.QSettings, g.SETTINGS_FILE, g.app_updater, g.CrashReporter.install, g.QFileDialog)
        g.QSettings = IsolatedSettings
        g.SETTINGS_FILE = Path(cls.tmp.name) / "settings.json"
        g.app_updater = None
        g.CrashReporter.install = lambda self: None
        cls.app = QApplication.instance() or QApplication(sys.argv)
        cls.image = os.path.join(cls.tmp.name, "logo.png")
        img = QImage(400, 300, QImage.Format_ARGB32)
        img.fill(QColor(200, 30, 30))
        img.save(cls.image)

    @classmethod
    def tearDownClass(cls) -> None:
        g = cls.g
        g.QSettings, g.SETTINGS_FILE, g.app_updater, g.CrashReporter.install, g.QFileDialog = cls._orig
        cls.tmp.cleanup()

    def setUp(self) -> None:
        self.w = self.g.MainWindow()
        self.addCleanup(self.w.deleteLater)
        self.w.resize(1600, 900)
        self.w.show()
        self.w.set_backdrop("default")  # settings are shared between tests: start every test from Default
        self.settle()
        self.calls: list[dict] = []
        test = self

        class FakeDialog:
            @staticmethod
            def getOpenFileName(*_a, **_k):
                names = [f.function for f in inspect.stack()]
                test.calls.append({"inside_popup": "_choose" in names, "popup_open": test.w.backdrop_combo._popup})
                return test.image, ""

        self.g.QFileDialog = FakeDialog

    def settle(self) -> None:
        for _ in range(10):
            self.app.processEvents()

    def click_custom(self) -> None:
        combo = self.w.backdrop_combo
        combo.showPopup()
        popup = combo._popup
        self.assertIsNotNone(popup)
        item = popup.list.item(1)
        self.assertEqual(item.text(), "Custom image…")
        QTest.mouseClick(popup.list.viewport(), Qt.LeftButton, Qt.NoModifier, popup.list.visualItemRect(item).center())
        self.settle()

    def test_dialog_opens_after_the_popup_is_gone(self):
        self.click_custom()
        self.assertEqual(len(self.calls), 1, "the file dialog opens exactly once")
        self.assertFalse(self.calls[0]["inside_popup"], "file dialog must not open inside the popup's click handler")
        self.assertIsNone(self.calls[0]["popup_open"], "the dropdown must be closed before the dialog opens")
        self.assertEqual(self.w.backdrop_combo.currentIndex(), 1)
        self.assertEqual(self.w.tabs_card.mode, "custom")
        self.assertTrue(self.w.tabs_card.has_art())

    def test_keyboard_choice_is_deferred_too(self):
        combo = self.w.backdrop_combo
        combo.showPopup()
        popup = combo._popup
        popup.list.setCurrentRow(1)
        QTest.keyClick(popup.list, Qt.Key_Return)
        self.settle()
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.calls[0]["inside_popup"])
        self.assertEqual(self.w.tabs_card.mode, "custom")


if __name__ == "__main__":
    unittest.main()
