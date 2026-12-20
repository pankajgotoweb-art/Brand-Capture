"""Offscreen tests for the backdrop image options (position, fit, size, effects, saving)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QRect, QSettings
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover - PySide6 is optional for the engine-only CI job
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class BackdropStyleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import brand_capture_gui as g

        cls.g = g
        cls.tmp = tempfile.TemporaryDirectory()
        cls.ini = os.path.join(cls.tmp.name, "settings.ini")
        ini = cls.ini

        class IsolatedSettings(g.QSettings):  # never touch the real user settings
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

    def window(self):
        w = self.g.MainWindow()
        self.addCleanup(w.deleteLater)
        return w

    def test_old_left_setting_is_migrated(self):
        QSettings(self.ini, QSettings.IniFormat).setValue("backdropPos", "left")
        w = self.window()
        self.assertEqual(w._backdrop_style()["position"], "bottom-left")

    def test_style_is_saved_and_restored(self):
        w = self.window()
        style = dict(self.g.BACKDROP_STYLE_DEFAULTS, position="top-center", fit="fill", size=140,
                     blur=3, gray=True, flip=True, area="card")
        w._set_backdrop_style(style)
        w._apply_backdrop()
        w2 = self.window()
        self.assertEqual(w2._backdrop_style(), style)
        self.assertFalse(w2.backdrop_size.isEnabled(), "size only applies to Fit")
        w2._reset_backdrop_style()
        self.assertEqual(w2._backdrop_style(), self.g.BACKDROP_STYLE_DEFAULTS)

    def test_positions_and_fit(self):
        card = self.g.BackdropCard(self.g.MotionEngine())
        self.addCleanup(card.deleteLater)
        card.resize(1000, 600)
        b = card._bounds()
        for pos, check in (
            ("top-left", lambda r: r.left() == b.left() + 8 and r.top() == b.top() + 4),
            # QRect.right()/bottom() are inclusive: same placement as the original bottom-right art
            ("bottom-right", lambda r: r.right() == b.right() - 9 and r.bottom() == b.bottom() - 5),
            ("center", lambda r: abs(r.center().x() - b.center().x()) <= 1),
        ):
            card.style = dict(self.g.BACKDROP_STYLE_DEFAULTS, position=pos)
            self.assertTrue(check(card._place(100, 80)), pos)
        card.style = dict(self.g.BACKDROP_STYLE_DEFAULTS, fit="fill")
        self.assertEqual(card._target_size(), (b.width(), b.height()))
        card.style = dict(self.g.BACKDROP_STYLE_DEFAULTS, size=50)
        half = card._target_size()
        card.style = dict(self.g.BACKDROP_STYLE_DEFAULTS, size=100)
        full = card._target_size()
        self.assertAlmostEqual(half[1], full[1] / 2, delta=2)

    def test_effects_keep_alpha_and_flip(self):
        card = self.g.BackdropCard(self.g.MotionEngine())
        self.addCleanup(card.deleteLater)
        img = QImage(4, 1, QImage.Format_ARGB32)
        img.fill(QColor(0, 0, 0, 0))
        img.setPixelColor(0, 0, QColor(255, 0, 0, 255))
        card.style = dict(self.g.BACKDROP_STYLE_DEFAULTS, gray=True, flip=True)
        out = card._effects(img)
        px = out.pixelColor(3, 0)
        self.assertEqual(px.alpha(), 255)
        self.assertEqual(px.red(), px.green())  # grey
        self.assertEqual(out.pixelColor(0, 0).alpha(), 0)


if __name__ == "__main__":
    unittest.main()
