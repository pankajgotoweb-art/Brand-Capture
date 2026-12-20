"""Offscreen tests: the sidebar keeps one width in both run modes, and the custom dropdown works."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QScrollArea
except ImportError:  # pragma: no cover
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class SidebarAndDropdownTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import brand_capture_gui as g

        cls.g = g
        cls.tmp = tempfile.TemporaryDirectory()
        ini = os.path.join(cls.tmp.name, "settings.ini")

        class IsolatedSettings(g.QSettings):
            def __init__(self, *_a) -> None:
                super().__init__(ini, QSettings.IniFormat)

        cls._orig = (g.QSettings, g.SETTINGS_FILE, g.app_updater, g.CrashReporter.install)
        g.QSettings = IsolatedSettings
        g.SETTINGS_FILE = Path(cls.tmp.name) / "settings.json"
        g.app_updater = None
        g.CrashReporter.install = lambda self: None
        cls.app = QApplication.instance() or QApplication(sys.argv)

    @classmethod
    def tearDownClass(cls) -> None:
        g = cls.g
        g.QSettings, g.SETTINGS_FILE, g.app_updater, g.CrashReporter.install = cls._orig
        cls.tmp.cleanup()

    def setUp(self) -> None:
        self.w = self.g.MainWindow()
        self.addCleanup(self.w.deleteLater)
        self.w.resize(1600, 900)
        self.w.show()
        self.settle()

    def settle(self) -> None:
        for _ in range(10):
            self.app.processEvents()

    def scroll_area(self) -> QScrollArea:
        sa = self.w.mode_combo
        while not isinstance(sa, QScrollArea):
            sa = sa.parentWidget()
        return sa

    def test_sidebar_width_is_the_same_in_both_modes(self):
        sa = self.scroll_area()
        widths = {}
        for index, text in ((0, ""), (1, "\n".join(f"B0{i:08d}" for i in range(13734)))):
            self.w.asin_edit.setPlainText(text)
            self.w.mode_combo.setCurrentIndex(index)
            self.settle()
            widths[index] = (self.w.settings_scroll.width(), sa.widget().width())
            self.assertLessEqual(sa.widget().width(), sa.viewport().width(),
                                 f"mode {index}: settings content is wider than the sidebar")
        self.assertEqual(widths[0], widths[1])

    def test_dropdown_opens_filters_and_selects(self):
        combo = self.w.backdrop_pos
        self.assertIsInstance(combo, self.g.PillComboBox)
        combo.showPopup()
        popup = combo._popup
        self.assertIsNotNone(popup)
        self.assertIsNotNone(popup.search, "long lists get a search box")
        QTest.keyClicks(popup.search, "top")
        visible = [popup.list.item(r).text() for r in popup._visible_rows()]
        self.assertEqual(visible, ["Top right", "Top left", "Top center"])
        QTest.keyClick(popup.search, Qt.Key_Down)
        QTest.keyClick(popup.search, Qt.Key_Return)
        self.settle()
        self.assertIsNone(combo._popup)
        self.assertEqual(combo.currentText(), "Top left")

    def test_short_dropdown_has_no_search_and_escape_closes(self):
        combo = self.w.mode_combo
        combo.showPopup()
        popup = combo._popup
        self.assertIsNone(popup.search)
        QTest.keyClick(popup.list, Qt.Key_Escape)
        self.settle()
        self.assertIsNone(combo._popup)
        self.assertEqual(combo.currentIndex(), 0)


if __name__ == "__main__":
    unittest.main()
