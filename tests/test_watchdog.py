"""Offline tests for the browser watchdog (no real browser, no network).

The real failure: SeleniumBase's CDP mode waits forever for a reply Chrome never sends, inside
``loop.run_until_complete(...)``. Stop could not interrupt it and closing Chrome did not help.
These tests reproduce that with a fake browser whose event loop never finishes.
"""
import asyncio
import contextlib
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scraper_engine  # noqa: E402

ASINS = ["B000000001", "B000000002", "B000000003"]


class _FakeCdp:
    def __init__(self):
        self.loop = asyncio.new_event_loop()


class _FakeBrowser:
    def __init__(self):
        self.cdp = _FakeCdp()


def _fake_sb_factory(sessions):
    """Return an ``SB`` replacement that records each fake browser session it opens."""

    @contextlib.contextmanager
    def fake_sb(**_kwargs):
        browser = _FakeBrowser()
        sessions.append(browser)
        try:
            yield browser
        finally:
            browser.cdp.loop.close()

    return fake_sb


def _hang_in_event_loop(scraper):
    """Block the way SeleniumBase does: an awaited CDP reply that never arrives."""
    scraper.sb.cdp.loop.run_until_complete(asyncio.sleep(3600))


class WatchdogTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.logs = []
        self.sessions = []
        self.kills = []
        patcher = mock.patch.object(scraper_engine, "SB", _fake_sb_factory(self.sessions))
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_scraper(self, step=None, *, step_timeout=0.6, stop_grace=60.0):
        scraper = scraper_engine.AmazonScraper(
            platform="Amazon.in",
            zip_code="",
            outdir=self.tmp.name,
            asin_items=[{"ASIN": a} for a in ASINS],
            on_log=lambda message, level="info": self.logs.append((level, message)),
        )
        scraper.step_timeout = step_timeout
        scraper.stop_grace = stop_grace
        scraper.restart_delay = (0.0, 0.0)
        scraper._next_break_at = 10_000  # no human-like breaks in tests
        scraper._kill_browser_processes = lambda: self.kills.append(time.monotonic())

        def process(item, n, total, _scraper=scraper):
            if step is not None:
                step(_scraper, item, n)
            _scraper.asin_rows.append(
                _scraper._asin_row(item, _scraper._asin_url(item), {"Title": "ok"}, status="OK")
            )
            return True

        scraper._process_asin = process
        return scraper

    def call_with_deadline(self, fn, deadline=10.0):
        """Run ``fn`` in a thread so a regression fails the test instead of hanging it."""
        result = {}

        def target():
            try:
                result["value"] = fn()
            except BaseException as exc:  # noqa: BLE001 - re-raised for assertions
                result["error"] = exc

        thread = threading.Thread(target=target, daemon=True)
        started = time.monotonic()
        thread.start()
        thread.join(deadline)
        self.assertFalse(thread.is_alive(), f"engine still hung after {deadline}s")
        result["elapsed"] = time.monotonic() - started
        return result


class TestHungBrowserStep(WatchdogTestCase):
    def test_hung_cdp_wait_becomes_browser_crash(self):
        def step(scraper, item, n):
            if n == 2:
                _hang_in_event_loop(scraper)

        scraper = self.make_scraper(step)
        result = self.call_with_deadline(lambda: scraper._run_session(pages=1))

        self.assertIsInstance(result.get("error"), scraper_engine.BrowserCrashed)
        self.assertIn("stopped responding", str(result["error"]))
        self.assertTrue(self.kills, "the hung browser should be force-closed")
        # Product 1 was kept; the hung product is retried, not recorded as failed.
        self.assertEqual(scraper._asin_next_index, 1)
        self.assertEqual([r["Status"] for r in scraper.asin_rows], ["OK"])

    def test_hang_outside_event_loop_recovers_once_browser_is_killed(self):
        released = threading.Event()

        def step(scraper, item, n):
            if n == 1:
                # e.g. a blocked HTTP call to chromedriver: only killing the browser frees it
                released.wait(30)
                raise ConnectionResetError("connection refused")

        scraper = self.make_scraper(step)
        scraper._kill_browser_processes = lambda: (self.kills.append(1), released.set())
        result = self.call_with_deadline(lambda: scraper._run_session(pages=1))

        self.assertIsInstance(result.get("error"), scraper_engine.BrowserCrashed)
        self.assertEqual(scraper.asin_rows, [], "the hung product must not be recorded as Failed")
        self.assertEqual(scraper._asin_next_index, 0)

    def test_stop_during_hang_finishes_quickly(self):
        def step(scraper, item, n):
            threading.Timer(0.2, scraper.cancel_event.set).start()
            _hang_in_event_loop(scraper)

        scraper = self.make_scraper(step, step_timeout=600, stop_grace=0.5)
        result = self.call_with_deadline(lambda: scraper._run_session(pages=1))

        self.assertIsInstance(result.get("error"), scraper_engine.BrowserCrashed)
        self.assertLess(result["elapsed"], 5)
        self.assertTrue(scraper.is_cancelled())

    def test_stop_during_hang_saves_partial_results(self):
        def step(scraper, item, n):
            if n == 2:
                threading.Timer(0.2, scraper.cancel_event.set).start()
                _hang_in_event_loop(scraper)

        scraper = self.make_scraper(step, step_timeout=600, stop_grace=0.5)
        result = self.call_with_deadline(lambda: scraper.run(pages=1))

        self.assertEqual(result["value"]["status"], "cancelled")
        partial = list(Path(self.tmp.name).glob("amazon_scraped_data_partial_*.xlsx"))
        self.assertEqual(len(partial), 1, "Stop should still write the partial workbook")


class TestNoFalseAlarms(WatchdogTestCase):
    def test_normal_run_is_not_interrupted(self):
        scraper = self.make_scraper(lambda s, item, n: s._sleep(0.3))
        result = self.call_with_deadline(lambda: scraper.run(pages=1))

        self.assertEqual(result["value"]["status"], "complete")
        self.assertEqual(self.kills, [])
        self.assertEqual(len(scraper.asin_rows), 3)

    def test_paused_time_does_not_count(self):
        def step(scraper, item, n):
            if n == 1:
                scraper.pause_event.set()
                threading.Timer(1.5, scraper.pause_event.clear).start()
                scraper._sleep(0.1)  # holds while paused, well past step_timeout

        scraper = self.make_scraper(step)
        result = self.call_with_deadline(lambda: scraper.run(pages=1))

        self.assertEqual(result["value"]["status"], "complete")
        self.assertEqual(self.kills, [])

    def test_long_planned_wait_does_not_count(self):
        # Cool-downs and breaks use _sleep, which is not a hang.
        scraper = self.make_scraper(lambda s, item, n: s._sleep(1.5) if n == 1 else None)
        result = self.call_with_deadline(lambda: scraper.run(pages=1))

        self.assertEqual(result["value"]["status"], "complete")
        self.assertEqual(self.kills, [])


class TestRestartAndResume(WatchdogTestCase):
    def test_run_restarts_browser_and_resumes_at_hung_product(self):
        hung = []

        def step(scraper, item, n):
            if n == 2 and not hung:
                hung.append(n)
                _hang_in_event_loop(scraper)

        scraper = self.make_scraper(step)
        result = self.call_with_deadline(lambda: scraper.run(pages=1))

        summary = result["value"]
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(summary["browser_restarts"], 1)
        self.assertEqual(len(self.sessions), 2)
        self.assertEqual([r["ASIN"] for r in scraper.asin_rows], ASINS)

    def test_occasional_hangs_do_not_use_up_restart_budget(self):
        # A 15,000-product run can hit several unrelated hangs; each one after
        # real progress should get a fresh restart allowance.
        many = [f"B0000000{i:02d}" for i in range(10, 10 + scraper_engine.MAX_BROWSER_RESTARTS + 3)]
        hung = set()

        def step(scraper, item, n):
            if n not in hung:
                hung.add(n)
                _hang_in_event_loop(scraper)

        scraper = self.make_scraper(step, step_timeout=0.4)
        scraper.asin_items = [{"ASIN": a} for a in many]
        result = self.call_with_deadline(lambda: scraper.run(pages=1), deadline=30)

        self.assertEqual(result["value"]["status"], "complete")
        self.assertEqual(len(scraper.asin_rows), len(many))

    def test_restarted_browser_sets_delivery_location_again(self):
        # Found in a real run: the new incognito browser starts without the pincode, and the
        # restarted session skipped "Setting delivery location", so rows came back with 110084.
        hung = []
        zip_calls = []

        def step(scraper, item, n):
            if n == 2 and not hung:
                hung.append(n)
                _hang_in_event_loop(scraper)

        scraper = self.make_scraper(step)
        scraper.zip = "110005"

        def fake_set_zip(_scraper=scraper):
            zip_calls.append(len(self.sessions))
            _scraper.zip_verified = True

        scraper.set_zip = fake_set_zip
        result = self.call_with_deadline(lambda: scraper.run(pages=1))

        self.assertEqual(result["value"]["status"], "complete")
        self.assertEqual(zip_calls, [1, 2], "each new browser session must set the pincode")

    def test_hung_browser_shutdown_does_not_add_long_wait_after_trip(self):
        release = threading.Event()

        @contextlib.contextmanager
        def sb_with_stuck_shutdown(**_kwargs):
            browser = _FakeBrowser()
            self.sessions.append(browser)
            yield browser
            release.wait(60)  # quitting a dead browser can hang too

        def step(scraper, item, n):
            if n == 1:
                _hang_in_event_loop(scraper)

        scraper = self.make_scraper(step)
        scraper.session_close_timeout = 30.0
        self.addCleanup(release.set)
        with mock.patch.object(scraper_engine, "SB", sb_with_stuck_shutdown):
            result = self.call_with_deadline(lambda: scraper._run_session(pages=1))

        self.assertIsInstance(result.get("error"), scraper_engine.BrowserCrashed)
        self.assertLess(result["elapsed"], scraper.step_timeout + 6,
                        "once the watchdog has killed the browser, don't wait the full close timeout")

    def test_repeated_hangs_without_progress_still_give_up(self):
        scraper = self.make_scraper(lambda s, item, n: _hang_in_event_loop(s), step_timeout=0.4)
        result = self.call_with_deadline(lambda: scraper.run(pages=1), deadline=30)

        self.assertEqual(result["value"]["status"], "error")
        self.assertEqual(scraper.browser_restarts, scraper_engine.MAX_BROWSER_RESTARTS + 1)


if __name__ == "__main__":
    unittest.main()
