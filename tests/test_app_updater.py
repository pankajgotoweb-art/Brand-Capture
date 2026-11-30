"""Offline tests for app_updater (no network, no real installer launches)."""
import hashlib
import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app_updater  # noqa: E402

REPO = app_updater.UPDATES_REPOSITORY
BASE = f"https://github.com/{REPO}/releases/download"


def release(tag, *, digest="a" * 64, asset_name=None, draft=False, url=None, state="uploaded"):
    asset = {
        "name": asset_name or app_updater.INSTALLER_ASSET_NAME,
        "state": state,
        "browser_download_url": url or f"{BASE}/{tag}/{app_updater.INSTALLER_ASSET_NAME}",
    }
    if digest is not None:
        asset["digest"] = f"sha256:{digest}"
    return {"tag_name": tag, "name": f"Release {tag}", "body": "notes", "draft": draft, "assets": [asset]}


class VersionTests(unittest.TestCase):
    def test_ordering_with_prereleases(self):
        order = ["1.0.0-beta.1", "1.0.0-beta.2", "1.0.0", "1.0.1"]
        keys = [app_updater._version_key(v) for v in order]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(len(set(keys)), 4)

    def test_v_prefix_and_numeric_comparison(self):
        self.assertLess(app_updater._version_key("v9.9.9"), app_updater._version_key("10.0.0"))

    def test_invalid_versions_rejected(self):
        for bad in ("", "not-a-version", "1.0", "1.0.0-", "01.0.0", "1.0.0-beta..1", "1.0.0-01"):
            self.assertIsNone(app_updater._version_key(bad), bad)


class TrustedUrlTests(unittest.TestCase):
    def test_accepts_release_download_url(self):
        self.assertTrue(app_updater._trusted_download_url(f"{BASE}/v1.0.1/a.exe"))

    def test_rejects_untrusted_urls(self):
        for url in (
            f"http://github.com/{REPO}/releases/download/v1/a.exe",
            f"https://evil.example/{REPO}/releases/download/v1/a.exe",
            f"https://github.com.evil.example/{REPO}/releases/download/v1/a.exe",
            "https://github.com/other/repo/releases/download/v1/a.exe",
            f"https://github.com/{REPO}/archive/v1.zip",
            f"https://user:pw@github.com/{REPO}/releases/download/v1/a.exe",
            "",
        ):
            self.assertFalse(app_updater._trusted_download_url(url), url)


class StartupCheckTests(unittest.TestCase):
    def test_due_record_and_interval(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"APPDATA": tmp}):
            self.assertTrue(app_updater.startup_check_due())
            app_updater.record_startup_check()
            self.assertTrue((Path(tmp) / "BrandCapture" / "update_state.json").is_file())
            self.assertFalse(app_updater.startup_check_due())
            with patch("app_updater.time.time", return_value=time.time() + 25 * 3600):
                self.assertTrue(app_updater.startup_check_due())

    def test_corrupt_state_is_due(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"APPDATA": tmp}):
            path = Path(tmp) / "BrandCapture" / "update_state.json"
            path.parent.mkdir(parents=True)
            for content in ("{not json", "[]", '{"last_check_epoch": "abc"}'):
                path.write_text(content, encoding="utf-8")
                self.assertTrue(app_updater.startup_check_due(), content)


class CheckForUpdateTests(unittest.TestCase):
    def check(self, releases, current="1.0.0-beta.1"):
        with patch("app_updater._fetch_releases", return_value=releases):
            return app_updater.check_for_update(current)

    def test_newest_release_is_picked(self):
        update = self.check([release("v1.0.1"), release("v1.0.3"), release("v1.0.2")])
        self.assertEqual(update.version, "1.0.3")
        self.assertEqual(update.sha256, "a" * 64)
        self.assertTrue(update.download_url.endswith("/BrandCapture_Setup.exe"))

    def test_none_when_up_to_date_or_older(self):
        self.assertIsNone(self.check([release("v1.0.0-beta.1"), release("v0.9.0")]))

    def test_skips_invalid_candidates(self):
        releases = [
            release("v9.0.0", draft=True),
            release("not-a-version"),
            release("v8.0.0", asset_name="other.exe"),
            release("v7.0.0", digest=None),
            release("v6.0.0", digest="xyz"),
            release("v5.0.0", url="https://evil.example/BrandCapture_Setup.exe"),
            release("v4.0.0", state="starter"),
            {"tag_name": "v3.0.0", "assets": "bad"},
            release("v1.0.1"),
        ]
        self.assertEqual(self.check(releases).version, "1.0.1")

    def test_stable_install_ignores_prerelease_updates(self):
        self.assertIsNone(self.check([release("v1.1.0-beta.1")], current="1.0.0"))
        self.assertEqual(self.check([release("v1.1.0-beta.1"), release("v1.0.1")], current="1.0.0").version, "1.0.1")

    def test_beta_install_receives_stable(self):
        self.assertEqual(self.check([release("v1.0.0")]).version, "1.0.0")

    def test_invalid_installed_version(self):
        with self.assertRaises(app_updater.UpdateError):
            app_updater.check_for_update("bogus")


class FakeResponse(io.BytesIO):
    def __init__(self, data, length=True, url=None):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))} if length else {}
        self._url = url or f"{BASE}/v1.0.1/BrandCapture_Setup.exe"

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class DownloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch("app_updater.tempfile.gettempdir", return_value=tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = Path(tmp.name)

    def info(self, data, sha=None):
        return app_updater.UpdateInfo(
            version="1.0.1", release_title="t", release_notes="",
            download_url=f"{BASE}/v1.0.1/BrandCapture_Setup.exe",
            sha256=sha or hashlib.sha256(data).hexdigest(),
        )

    def test_success_with_progress(self):
        data = b"x" * (600 * 1024)
        calls = []
        with patch("app_updater.urlopen", return_value=FakeResponse(data)):
            path = app_updater.download_and_verify(self.info(data), lambda r, t: calls.append((r, t)))
        self.assertEqual(path.read_bytes(), data)
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(calls[-1], (len(data), len(data)))
        self.assertEqual([c[0] for c in calls], sorted(c[0] for c in calls))

    def test_default_without_callback(self):
        data = b"abc"
        with patch("app_updater.urlopen", return_value=FakeResponse(data)):
            self.assertTrue(app_updater.download_and_verify(self.info(data)).is_file())

    def test_callback_error_does_not_abort(self):
        data = b"abc"
        with patch("app_updater.urlopen", return_value=FakeResponse(data)):
            path = app_updater.download_and_verify(self.info(data), MagicMock(side_effect=RuntimeError("ui")))
        self.assertTrue(path.is_file())

    def test_checksum_mismatch_raises_and_cleans_up(self):
        data = b"payload"
        with patch("app_updater.urlopen", return_value=FakeResponse(data)):
            with self.assertRaises(app_updater.UpdateError):
                app_updater.download_and_verify(self.info(data, sha="0" * 64))
        self.assertEqual(list(self.tmp.rglob("*.exe*")), [])

    def test_untrusted_redirect_rejected(self):
        data = b"payload"
        resp = FakeResponse(data, url="https://evil.example/a.exe")
        with patch("app_updater.urlopen", return_value=resp):
            with self.assertRaises(app_updater.UpdateError):
                app_updater.download_and_verify(self.info(data))

    def test_untrusted_url_and_bad_digest_rejected(self):
        bad_url = app_updater.UpdateInfo("1", "t", "", "https://evil.example/a.exe", "a" * 64)
        with self.assertRaises(app_updater.UpdateError):
            app_updater.download_and_verify(bad_url)
        bad_sha = app_updater.UpdateInfo("1", "t", "", f"{BASE}/v1/a.exe", "nothex")
        with self.assertRaises(app_updater.UpdateError):
            app_updater.download_and_verify(bad_sha)

    def test_empty_download_rejected(self):
        with patch("app_updater.urlopen", return_value=FakeResponse(b"")):
            with self.assertRaises(app_updater.UpdateError):
                app_updater.download_and_verify(self.info(b"", sha="a" * 64))

    def test_size_limit(self):
        with patch("app_updater._MAX_INSTALLER_SIZE", 4), \
                patch("app_updater.urlopen", return_value=FakeResponse(b"123456789")):
            with self.assertRaises(app_updater.UpdateError):
                app_updater.download_and_verify(self.info(b"123456789"))


class LaunchInstallerTests(unittest.TestCase):
    def test_silent_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "Setup.exe"
            exe.write_bytes(b"MZ")
            with patch("app_updater.subprocess.Popen") as popen:
                app_updater.launch_installer(exe)
            args, kwargs = popen.call_args
            self.assertEqual(
                args[0],
                [str(exe), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/CLOSEAPPLICATIONS"],
            )
            self.assertTrue(kwargs["close_fds"])
            self.assertFalse(kwargs.get("shell", False))

    def test_non_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "Setup.exe"
            exe.write_bytes(b"MZ")
            with patch("app_updater.subprocess.Popen") as popen:
                app_updater.launch_installer(exe, silent=False)
            self.assertEqual(popen.call_args[0][0], [str(exe)])

    def test_rejects_missing_or_non_exe(self):
        with tempfile.TemporaryDirectory() as tmp:
            txt = Path(tmp) / "a.txt"
            txt.write_text("x")
            with patch("app_updater.subprocess.Popen") as popen:
                for p in (Path(tmp) / "missing.exe", txt):
                    with self.assertRaises(app_updater.UpdateError):
                        app_updater.launch_installer(p)
                popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
