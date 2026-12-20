"""Brand Capture scraping engine (UI-independent) — Amazon brand & product variation scraper.

Extracted unchanged from AMAZON_V19.py; the desktop UI lives in brand_capture_gui.py.


What's new in V18:
- MULTI-KEYWORD SEARCH SUPPORT: Enter multiple search phrases (comma-separated,
  semicolon-separated, or one per line, e.g. "campus male, campus female").
- SEQUENTIAL WORKBOOK GENERATION: The scraper processes each search keyword
  sequentially and generates a separate, complete Excel file for each keyword
  (e.g. Variations_Amazon.in_campus_male_...xlsx followed by
   Variations_Amazon.in_campus_female_...xlsx).
- MULTI-FILE COMPLETION SUMMARY: The Summary tab lists each generated workbook
  with an individual "Open file" button and itemized product/variation counts.
- COMPOSITE PROGRESS TRACKING: Progress bar, ETA, and activity logs track
  overall batch progress smoothly across all keywords.
- PRESERVED STABILITY: Retains all anti-bot mitigations, three-tier fallback
  typing, deep variation extraction, and crash recovery.

Install:
    pip install -r requirements.txt

Notes:
- Enter one or multiple keywords in the search field (separated by commas or new lines).
- Leave both brand-filter options unchecked to include search results from other brands.
- Use this tool only in accordance with Amazon's terms and applicable law.

ASIN list mode:
- Pass ``asin_items`` (see ``parse_asin_input`` / ``load_asin_file``) to skip keyword
  search entirely: each ASIN or product link is opened directly (only that page: no
  variations are followed) and its title, price, stock status, delivery date, delivery
  charge and delivery pincode are exported to one ``amazon_scraped_data_<time>.xlsx``
  workbook with the same columns and values as the original amazon_v1_undetected.py
  script (columns: ``ASIN_COLUMNS``; missing values are "N/A").
"""

from __future__ import annotations

import asyncio
import os
import re
import csv
import json
import random
import time
import queue
import threading
import traceback
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus, urlparse
from typing import Any, Callable

from bs4 import BeautifulSoup
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill, Border, Side, Alignment
from openpyxl.utils import get_column_letter
from seleniumbase import SB
from selenium.common.exceptions import InvalidSessionIdException, NoSuchWindowException
from selenium.webdriver.common.keys import Keys


# ----------------------------- DEFAULT SETTINGS -----------------------------
from app_version import APP_VERSION  # noqa: E402


def parse_keywords(raw: str) -> list[str]:
    """Parse raw input into a list of distinct, non-empty search keyword strings.

    Supports:
    - Comma-separated: "campus male, campus female"
    - Semicolon-separated: "campus male; campus female"
    - Line-separated: one per line
    - Quotes around terms (e.g. "campus male", "campus female") are cleanly stripped
    """
    if not raw:
        return []
    keywords: list[str] = []
    seen: set[str] = set()
    for line in raw.splitlines():
        for item in re.split(r"[,;]+", line):
            cleaned = item.strip().strip('"').strip("'").strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                keywords.append(cleaned)
    return keywords


_ASIN_URL_RE = re.compile(
    r"(?:/dp/|/gp/product/|/gp/aw/d/|/product/|/d/|[?&]asin=)([A-Za-z0-9]{10})(?=$|[/?&#])",
    re.IGNORECASE,
)
_ASIN_BARE_RE = re.compile(r"^(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{10}$")  # real ASINs always contain a digit
_ASIN_ASIN_HEADERS = {"asin", "asins", "child asin"}
_ASIN_LINK_HEADERS = {"links", "link", "url", "urls", "product url", "product link"}


def extract_asin(text: Any) -> str:
    """Return an uppercase 10-character ASIN from a bare ASIN or an Amazon product link, else ""."""
    if text is None:
        return ""
    value = str(text).strip().strip('"').strip("'").strip()
    if not value or value.lower() == "nan":
        return ""
    match = _ASIN_URL_RE.search(value)
    if match:
        return match.group(1).upper()
    if _ASIN_BARE_RE.match(value):
        return value.upper()
    return ""


def _asin_item(token: Any) -> dict[str, str] | None:
    asin = extract_asin(token)
    if not asin:
        return None
    value = str(token).strip()
    return {"ASIN": asin, "URL": value if value.lower().startswith("http") else ""}


def _dedupe_asin_items(items: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for item in items:
        if item["ASIN"] not in seen:
            seen.add(item["ASIN"])
            unique.append(item)
    return unique


def parse_asin_input(raw: str) -> list[dict[str, str]]:
    """Parse pasted ASINs and/or product links (newline, comma, semicolon, tab or space separated).

    Returns ``[{"ASIN": "B0...", "URL": "<link or empty>"}]`` de-duplicated by ASIN, in input order.
    """
    if not raw:
        return []
    items: list[dict[str, str]] = []
    for token in re.split(r"[\s,;]+", str(raw)):
        item = _asin_item(token)
        if item:
            items.append(item)
    return _dedupe_asin_items(items)


def load_asin_file(path: str) -> list[dict[str, str]]:
    """Load ASINs / product links from an .xlsx/.xlsm or .csv file (see parse_asin_input for output)."""
    ext = os.path.splitext(str(path))[1].lower()
    rows: list[list[Any]] = []
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb.worksheets[0] if wb.worksheets else None
            if ws is not None:
                rows = [list(row) for row in ws.iter_rows(values_only=True)]
        finally:
            wb.close()
    elif ext == ".csv":
        with open(path, newline="", encoding="utf-8-sig") as handle:
            rows = [list(row) for row in csv.reader(handle)]
    else:
        raise ValueError(f"Unsupported file type '{ext or path}'; use .xlsx or .csv")

    def cell_text(cell: Any) -> str:
        return "" if cell is None else str(cell).strip()

    rows = [row for row in rows if any(cell_text(c) for c in row)]
    if not rows:
        return []

    header = [cell_text(c).lower() for c in rows[0]]
    asin_cols = [i for i, h in enumerate(header) if h in _ASIN_ASIN_HEADERS]
    link_cols = [i for i, h in enumerate(header) if h in _ASIN_LINK_HEADERS]
    items: list[dict[str, str]] = []
    if asin_cols or link_cols:
        for row in rows[1:]:
            asin_cell = cell_text(row[asin_cols[0]]) if asin_cols and asin_cols[0] < len(row) else ""
            link_cell = cell_text(row[link_cols[0]]) if link_cols and link_cols[0] < len(row) else ""
            asin = extract_asin(asin_cell) or extract_asin(link_cell)
            if asin:
                items.append({"ASIN": asin, "URL": link_cell if link_cell.lower().startswith("http") else ""})
    else:
        for row in rows:
            for cell in row:
                item = _asin_item(cell_text(cell))
                if item:
                    items.append(item)
    return _dedupe_asin_items(items)


DEFAULT_OUTPUT_DIR = str(Path.home() / "Documents" / "Amazon Scraper")
DEFAULT_BRAND_NAME = "roadster"
DEFAULT_ZIP_CODE = "110005"
DEFAULT_PLATFORM = "Amazon.in"
DEFAULT_PAGES = 20
DEFAULT_MAX_PDP = 0
DEFAULT_FILTER_BY_BRAND = False
DEFAULT_STRICT_BRAND_MATCH = False
DEFAULT_HEADLESS = False
DEFAULT_PACING = "Normal"
DEFAULT_DEEP_VARIATIONS = True

PLATFORMS = {
    "Amazon.ae": "https://www.amazon.ae",
    "Amazon.in": "https://www.amazon.in",
    "Amazon.sa": "https://www.amazon.sa",
    "Amazon.com": "https://www.amazon.com",
}

PLATFORM_CURRENCY = {
    "Amazon.in": "₹",
    "Amazon.ae": "AED",
    "Amazon.sa": "SAR",
    "Amazon.com": "$",
}

PACING_PROFILES: dict[str, dict[str, Any]] = {
    "Fast": {"mult": 0.6, "break_every": (35, 60), "break_len": (6.0, 12.0)},
    "Normal": {"mult": 0.85, "break_every": (20, 35), "break_len": (10.0, 22.0)},
    "Careful": {"mult": 1.6, "break_every": (12, 22), "break_len": (18.0, 40.0)},
}

PAGE_LOAD_ATTEMPTS = 3
MAX_BROWSER_RESTARTS = 3
MAX_CRASHES_PER_PRODUCT = 2
CONSECUTIVE_FAILURE_COOLDOWN = 3
CHECKPOINT_EVERY = 25
ZIP_ATTEMPTS = 3

# Watchdog. SeleniumBase's UC mode drives Chrome over CDP, and most of its CDP calls wait for
# Chrome's reply with no time limit; one lost reply used to freeze a run (and Stop) for good.
# The engine logs or reports progress at every step, so this long without either means it is
# stuck inside a browser call: the watchdog then force-closes the browser and the run resumes
# at the same product in a fresh one. Pauses, CAPTCHA waits and planned breaks do not count.
STEP_WATCHDOG_SECONDS = 180.0
STOP_ABORT_GRACE_SECONDS = 20.0  # after Stop, how long a browser call may take to give up
SESSION_CLOSE_TIMEOUT = 30.0  # closing the browser can hang too; force it after this
TRIPPED_CLOSE_TIMEOUT = 3.0  # after a watchdog trip the browser is already dead
WATCHDOG_POLL_SECONDS = 0.25
RESTART_DELAY_SECONDS = (3.0, 6.0)
_BROWSER_PROCESS_NAMES = ("chrome", "chromedriver", "uc_driver")

GRID_CARD = "div[data-component-type='s-search-result']"
SEARCH_BOX = "#twotabsearchtextbox"
PDP_READY = "#productTitle, #title, #dp-container"
ZIP_INPUT = "#GLUXZipUpdateInput"
ZIP_APPLY = (
    "#GLUXZipUpdate input.a-button-input",
    "input[aria-labelledby='GLUXZipUpdate-announce']",
    "#GLUXZipUpdate-announce",
    "#GLUXZipUpdate",
)
ZIP_CONFIRM = (
    "#GLUXConfirmClose",
    "span#GLUXConfirmClose input",
    "button[name='glowDoneButton']",
    "input[name='glowDoneButton']",
    ".a-popover-footer #GLUXConfirmClose",
    ".a-popover-footer .a-button-primary input",
)
LOCATION_LINK = (
    "#nav-global-location-popover-link",
    "#glow-ingress-block",
    "#nav-global-location-slot",
)

ROW_PRICE_COLUMNS = [
    "Currency", "MRP (MSRP)", "Current Price", "Discount %", "Discount Amount",
    "Coupon", "Discounted Price", "Deal Badge",
]
ROW_DELIVERY_COLUMNS = [
    "Delivery Time", "Delivery Charge", "Fastest Delivery", "Deliver To", "Ships From", "Sold By",
]
ROW_VALUE_COLUMNS = ["MRP Value", "Current Price Value", "Discounted Price Value"]
DETAIL_COLUMNS = [
    "ASIN", "Parent ASIN", "Listing ASIN", "Title", "PDP Brand", "Rating", "Review Count",
    "Currency", "MRP Label", "MRP (MSRP)", "Current Price", "Discount %", "Discount Amount",
    "Coupon", "Discounted Price", "Deal Badge", "Shipping Charge", "Price Per Unit",
    "Availability", "Delivery Time", "Delivery Charge", "Delivery Message", "Fastest Delivery",
    "Order Within", "Delivery Program", "Deliver To", "Ships From", "Sold By",
    "MRP Value", "Current Price Value", "Discounted Price Value", "Discount % Value",
    "Product URL", "Captured At",
]
ASIN_MODE_LABEL = "ASIN list"
# ASIN list output: exactly the columns of the original amazon_v1_undetected.py script.
ASIN_COLUMNS: list[str] = [
    "ASIN", "Original_URL", "Current_URL", "Title", "Price", "Stock_Status",
    "Delivery_Time", "Delivery_Price", "Pincode", "Scraped_At", "Error",
]
ASIN_OUTPUT_PREFIX = "amazon_scraped_data"
ASIN_NA = "N/A"
PRICE_HEADERS = set(ROW_PRICE_COLUMNS + ROW_VALUE_COLUMNS + [
    "MRP Label", "Shipping Charge", "Price Per Unit", "Discount % Value", "Price Source",
])
DELIVERY_HEADERS = set(ROW_DELIVERY_COLUMNS + [
    "Delivery Message", "Order Within", "Delivery Program", "Availability", "Availability (PDP)",
])

_DEAD_SESSION_MARKERS = (
    "invalid session id",
    "no such window",
    "no such session",
    "chrome not reachable",
    "session deleted",
    "target window already closed",
    "web view not found",
    "not connected to devtools",
    "disconnected: unable to receive message",
    "max retries exceeded",
    "failed to establish a new connection",
    "connection refused",
    "connectionreseterror",
    "remote end closed connection",
)
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")

_SMOOTH_SCROLL_JS = """
var dy = arguments[0], dur = Math.max(220, arguments[1]);
var startY = window.pageYOffset || document.documentElement.scrollTop || 0;
var targetY = startY + dy;
var startT = null;
function ease(t) {
    return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
}
function step(now) {
    if (startT === null) startT = now;
    var p = Math.min(1, (now - startT) / dur);
    var y = startY + (targetY - startY) * ease(p);
    window.scrollTo({top: y, left: 0, behavior: 'auto'});
    if (p < 1) { window.requestAnimationFrame(step); }
}
window.requestAnimationFrame(step);
"""


# ------------------ ASIN list extraction (same rules as the script) -----------------
def _script_clean(text: Any) -> str:
    """Normalize whitespace and strip non-breaking spaces (clean_text in the script)."""
    if not text:
        return ""
    return re.sub(r"\s+", " ", str(text).replace("‌", "").replace("\xa0", " ")).strip()


def _script_text(node: Any) -> str:
    return _script_clean(node.get_text(" ")) if node is not None else ""


def _script_money(text: str) -> str:
    return text.replace("₹", "").replace("$", "").replace(",", "").replace(" ", "").strip()


def script_title(soup: BeautifulSoup) -> str:
    return _script_text(soup.select_one("#productTitle")) or ASIN_NA


def script_price(soup: BeautifulSoup) -> str:
    # 1) data-csa-c-price-to-pay attribute
    for el in soup.select("div[data-csa-c-price-to-pay]"):
        val = el.get("data-csa-c-price-to-pay")
        if val:
            try:
                return f"{float(val):.2f}"
            except ValueError:
                pass
    # 2) apex pricetopay span (full value in a-offscreen)
    offscreen = soup.select_one("span.apex-pricetopay-value span.a-offscreen")
    if offscreen is not None:
        txt = _script_text(offscreen)
        if txt:
            return _script_money(txt)
    # 3) generic selectors
    for selector in (
        "span.a-price.aok-align-center.reinventPricePriceToPayMargin.priceToPay span.a-price-whole",
        "span.a-price span.a-offscreen",
        "#priceblock_ourprice",
        "#priceblock_dealprice",
        "span#price_inside_buybox",
    ):
        el = soup.select_one(selector)
        if el is None:
            continue
        price = _script_money(_script_text(el))
        if not price:
            continue
        price = price.rstrip(".")  # a-price-whole renders as "599."
        if "." not in price:
            frac = _script_text(soup.select_one("span.a-price-fraction"))
            if frac:
                price += "." + frac
        return price
    return ASIN_NA


def script_stock_status(soup: BeautifulSoup) -> str:
    for el in soup.select("span.primary-availability-message"):
        text = _script_text(el)
        if text:
            return text
    for el in soup.select("div#availability"):
        text = _script_text(el)
        if text:
            return text
    if soup.select("input#add-to-cart-button, button#add-to-cart-button"):
        return "In Stock"
    return ASIN_NA


def script_pincode(soup: BeautifulSoup) -> str:
    for el in soup.select("#contextualIngressPtLabel_deliveryShortLine"):
        match = re.search(r"\b(\d{6})\b", _script_text(el))
        if match:
            return match.group(1)
    for el in soup.select("#contextualIngressPtLink"):
        match = re.search(r"\b(\d{6})\b", _script_clean(el.get("aria-label") or ""))
        if match:
            return match.group(1)
    return ASIN_NA


def script_delivery(soup: BeautifulSoup) -> tuple[str, str]:
    """Return (delivery_time, delivery_price)."""
    delivery_time = delivery_price = ASIN_NA
    for el in soup.select("span[data-csa-c-delivery-time]"):
        t = el.get("data-csa-c-delivery-time")
        p = el.get("data-csa-c-delivery-price")
        if t:
            delivery_time = _script_clean(t)
        if p:
            delivery_price = _script_clean(p)
        if delivery_time != ASIN_NA or delivery_price != ASIN_NA:
            break
    block = soup.select_one("#mir-layout-DELIVERY_BLOCK-slot-PRIMARY_DELIVERY_MESSAGE_LARGE")
    if block is not None:
        if delivery_time == ASIN_NA:
            bold = block.select_one("span.a-text-bold")
            delivery_time = (_script_text(bold) if bold is not None else _script_text(block)) or ASIN_NA
        if delivery_price == ASIN_NA and "free delivery" in _script_text(block).lower():
            delivery_price = "FREE"
    return delivery_time, delivery_price


def script_fields(soup: BeautifulSoup) -> dict[str, str]:
    """Title, Price, Stock_Status, Delivery_Time, Delivery_Price and Pincode of a product page."""
    delivery_time, delivery_price = script_delivery(soup)
    return {
        "Title": script_title(soup),
        "Price": script_price(soup),
        "Stock_Status": script_stock_status(soup),
        "Delivery_Time": delivery_time,
        "Delivery_Price": delivery_price,
        "Pincode": script_pincode(soup),
    }


class BrowserCrashed(RuntimeError):
    """Raised when the browser session is gone and must be restarted."""


class _BrowserWatchdog:
    """Force-closes a browser session whose engine thread has stopped making progress.

    The engine thread calls :meth:`beat` (via ``AmazonScraper.log``/``progress``/``_sleep``).
    If no beat arrives for ``scraper.step_timeout`` seconds, or Stop was requested and the
    engine has not returned within ``scraper.stop_grace`` seconds, :attr:`reason` is set and the
    browser is torn down until the session ends, which turns the hang into a ``BrowserCrashed``.
    """

    def __init__(self, scraper: "AmazonScraper") -> None:
        self._scraper = scraper
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._last_beat = time.monotonic()
        self._thread: threading.Thread | None = None
        self.reason = ""

    @property
    def active(self) -> bool:
        return not self._stopped.is_set()

    def beat(self) -> None:
        self._last_beat = time.monotonic()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="browser-watchdog", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._stopped.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)

    def _trip_reason(self, now: float, cancelled_at: float | None) -> str:
        scraper = self._scraper
        if cancelled_at is not None and now - cancelled_at >= scraper.stop_grace:
            return "Stop was requested but the browser did not respond"
        idle = now - self._last_beat
        if idle >= scraper.step_timeout:
            return f"the browser stopped responding (no progress for {idle:.0f}s)"
        return ""

    def _run(self) -> None:
        scraper = self._scraper
        cancelled_at: float | None = None
        while not self._stopped.wait(WATCHDOG_POLL_SECONDS):
            now = time.monotonic()
            if cancelled_at is None and scraper.is_cancelled():
                cancelled_at = now
            reason = self._trip_reason(now, cancelled_at)
            if not reason:
                continue
            with self._lock:
                if self._stopped.is_set():
                    return
                self.reason = reason
            try:
                scraper.log(f"Watchdog: {reason}. Closing the browser so the run can recover…", "warning")
            except Exception:
                pass
            # Keep tearing down until the engine thread leaves the session: a cancelled
            # CDP wait can be followed by another untimed browser call.
            while True:
                scraper._abort_browser(self)
                if self._stopped.wait(5.0):
                    return


class AmazonScraper:
    """Scrape product cards, variations, pricing and delivery, reporting status to the UI."""

    def __init__(
        self,
        *,
        platform: str,
        zip_code: str,
        brand: str = "",
        brands: list[str] | None = None,
        outdir: str,
        filter_by_brand: bool = False,
        strict: bool = False,
        max_pdp: int = 0,
        headless: bool = False,
        pacing: str = DEFAULT_PACING,
        deep_variations: bool = DEFAULT_DEEP_VARIATIONS,
        asin_items: list[dict[str, str]] | None = None,
        cancel_event: threading.Event | None = None,
        resume_event: threading.Event | None = None,
        pause_event: threading.Event | None = None,
        on_log: Callable[[str, str], None] | None = None,
        on_progress: Callable[[str, float, str, int, int, int], None] | None = None,
        on_captcha: Callable[[str], None] | None = None,
        on_paused: Callable[[], None] | None = None,
    ) -> None:
        self.platform = platform
        self.base = PLATFORMS[platform]
        self.zip = zip_code.strip()
        self.outdir = os.path.abspath(os.path.expanduser(outdir.strip()))

        # Support multiple search keywords
        if brands:
            self.brands = [b.strip() for b in brands if b.strip()]
        elif brand:
            self.brands = parse_keywords(brand)
        else:
            self.brands = [DEFAULT_BRAND_NAME]
        if not self.brands:
            self.brands = [DEFAULT_BRAND_NAME]

        self.asin_items: list[dict[str, str]] = [dict(i) for i in (asin_items or []) if i.get("ASIN")]
        self.asin_mode = bool(self.asin_items)
        self.asin_rows: list[dict[str, Any]] = []
        self._asin_next_index = 0
        self._asin_exported = False
        self._asin_host_warned = False
        if self.asin_mode:
            self.brands = [ASIN_MODE_LABEL]

        self._current_brand_idx = 0
        self.brand = self.brands[0]
        self.output_files: list[dict[str, Any]] = []
        self.all_completed_products = 0
        self.all_completed_variations = 0
        self.all_completed_rejected = 0
        self.filter_by_brand = filter_by_brand
        self.strict = strict
        self.max_pdp = max_pdp
        self.headless = headless
        self.pacing = pacing if pacing in PACING_PROFILES else DEFAULT_PACING
        self.profile = PACING_PROFILES[self.pacing]
        self.deep_variations = deep_variations

        self.cancel_event = cancel_event or threading.Event()
        self.resume_event = resume_event or threading.Event()
        self.pause_event = pause_event or threading.Event()
        self.on_log = on_log or (lambda message, level="info": print(message))
        self.on_progress = on_progress or (
            lambda stage, pct, message, products, variations, rejected: None
        )
        self.on_captcha = on_captcha or (lambda message: None)
        self.on_paused = on_paused or (lambda: None)

        self.sb = None
        self._watchdog: _BrowserWatchdog | None = None
        self.step_timeout = STEP_WATCHDOG_SECONDS
        self.stop_grace = STOP_ABORT_GRACE_SECONDS
        self.session_close_timeout = SESSION_CLOSE_TIMEOUT
        self.restart_delay = RESTART_DELAY_SECONDS
        self.timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.matched: dict[str, str] = {}
        self.rejected: list[dict[str, Any]] = []
        self.products: list[dict[str, Any]] = []
        self.variation_rows: list[dict[str, Any]] = []
        self.pdp_details: dict[str, dict[str, Any]] = {}
        self.products_file = ""
        self.variations_file = ""

        self._grid_seen: set[str] = set()
        self._grid_next_page = 1
        self._grid_done = False
        self._pdp_started = False
        self._pdp_next_index = 0
        self._done_parents: set[str] = set()
        self._crash_counts: dict[str, int] = {}
        self._finished = False
        self._actions_since_break = 0
        self._next_break_at = random.randint(*self.profile["break_every"])
        self._last_pct = 0.0
        self.browser_restarts = 0
        self.retries = 0
        self.zip_verified = False
        os.makedirs(self.outdir, exist_ok=True)

    # -------------------------------- HELPERS --------------------------------
    def log(self, message: str, level: str = "info") -> None:
        self._beat()
        self.on_log(message, level)

    # ------------------------------ WATCHDOG ---------------------------------
    def _beat(self) -> None:
        """Tell the watchdog the engine is still making progress."""
        watchdog = self._watchdog
        if watchdog is not None:
            watchdog.beat()

    def _watchdog_reason(self) -> str:
        watchdog = self._watchdog
        return watchdog.reason if watchdog is not None else ""

    def _abort_browser(self, watchdog: _BrowserWatchdog) -> None:
        """Free an engine thread stuck in a browser call (runs on the watchdog thread)."""
        loop = None
        try:
            loop = getattr(getattr(self.sb, "cdp", None), "loop", None)
        except Exception:
            loop = None
        if isinstance(loop, asyncio.AbstractEventLoop) and not loop.is_closed():
            def cancel_pending() -> None:
                # Queued callbacks can run later; never cancel work of a session that has moved on.
                if not watchdog.active:
                    return
                for task in asyncio.all_tasks(loop):
                    task.cancel()

            try:
                loop.call_soon_threadsafe(cancel_pending)
            except Exception:
                pass
        self._kill_browser_processes()

    def _kill_browser_processes(self) -> None:
        """Kill the Chrome / chromedriver processes this app started (its own child processes)."""
        try:
            import psutil
        except ImportError:
            return
        try:
            children = psutil.Process().children(recursive=True)
        except Exception:
            return
        for child in children:
            try:
                name = (child.name() or "").lower()
                if any(marker in name for marker in _BROWSER_PROCESS_NAMES):
                    child.kill()
            except Exception:
                pass

    def _close_session(self, context: Any, timeout: float) -> None:
        """Run the browser's own shutdown, but never let it hang the run."""
        done = threading.Event()

        def close() -> None:
            try:
                context.__exit__(None, None, None)
            except BaseException:
                pass
            finally:
                done.set()

        threading.Thread(target=close, name="browser-close", daemon=True).start()
        if not done.wait(timeout):
            if timeout >= self.session_close_timeout:
                self.log("The browser did not close in time; force-closing it.", "warning")
            self._kill_browser_processes()

    def _progress_marker(self) -> tuple:
        """Changes when something was actually captured; used to tell a browser that keeps
        dying from occasional hangs. Products skipped as Failed do not count as progress."""
        return (
            self._current_brand_idx,
            self._grid_next_page,
            len(self.products),
            len(self.variation_rows),
            sum(1 for row in self.asin_rows if row.get("Status") == "OK"),
        )

    def progress(
        self,
        stage: str,
        percent: float,
        message: str,
        products: int | None = None,
        variations: int | None = None,
        rejected: int | None = None,
    ) -> None:
        self._beat()
        percent = max(0.0, min(100.0, percent))
        self._last_pct = percent
        self.on_progress(
            stage,
            percent,
            message,
            len(self.products) if products is None else products,
            len(self.variation_rows) if variations is None else variations,
            len(self.rejected) if rejected is None else rejected,
        )

    def is_cancelled(self) -> bool:
        return self.cancel_event.is_set()

    @staticmethod
    def _short(exc: BaseException | str, limit: int = 180) -> str:
        text = str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__
        return text[:limit]

    # ---------------------------- PACING / PAUSE ------------------------------
    def _hold_if_paused(self) -> None:
        if self.pause_event.is_set() and not self.is_cancelled():
            self.on_paused()
            while self.pause_event.is_set() and not self.is_cancelled():
                self._beat()  # paused on purpose, not hung
                time.sleep(0.15)

    def _sleep(self, seconds: float) -> None:
        end = time.time() + max(0.0, seconds)
        while not self.is_cancelled():
            self._beat()  # a planned wait, not a hung browser call
            self._hold_if_paused()
            remaining = end - time.time()
            if remaining <= 0:
                break
            time.sleep(min(0.1, remaining))

    def delay(self, lo: float = 1.0, hi: float = 2.5) -> None:
        self._hold_if_paused()
        if hi < lo:
            lo, hi = hi, lo
        base = random.triangular(lo, hi, lo + (hi - lo) * 0.4)
        if random.random() < 0.05:
            base += random.uniform(0.25, 0.85)
        self._sleep(base * self.profile["mult"])

    def _backoff(self, attempt: int, label: str = "") -> None:
        wait = min(30.0, 3.0 * (2 ** max(0, attempt - 1))) * random.uniform(0.8, 1.3)
        self.log(f"Waiting {wait:.0f}s before retrying{(' ' + label) if label else ''}…")
        self._sleep(wait)

    def maybe_take_break(self) -> None:
        self._actions_since_break += 1
        if self._actions_since_break < self._next_break_at or self.is_cancelled():
            return
        self._actions_since_break = 0
        self._next_break_at = random.randint(*self.profile["break_every"])
        seconds = random.uniform(*self.profile["break_len"])
        self.log(f"Taking a short human-like break ({seconds:.0f}s)…")
        self._sleep(seconds)

    # ------------------------------ BROWSER ----------------------------------
    @staticmethod
    def _is_dead(exc: BaseException) -> bool:
        if isinstance(exc, (BrowserCrashed, InvalidSessionIdException, NoSuchWindowException)):
            return True
        message = str(exc).lower()
        return any(marker in message for marker in _DEAD_SESSION_MARKERS)

    def _raise_if_dead(self, exc: BaseException) -> None:
        reason = self._watchdog_reason()
        if reason:
            raise BrowserCrashed(reason) from exc
        if self._is_dead(exc):
            raise BrowserCrashed(self._short(exc)) from exc

    def page_source(self) -> str:
        try:
            return self.sb.get_page_source() or ""
        except Exception as exc:
            self._raise_if_dead(exc)
            return ""

    def soup(self) -> BeautifulSoup:
        return BeautifulSoup(self.page_source(), "lxml")

    def _visible(self, selector: str) -> bool:
        try:
            return bool(self.sb.is_element_visible(selector))
        except Exception as exc:
            self._raise_if_dead(exc)
            return False

    def _click_first(self, selectors: tuple[str, ...] | list[str], timeout: float = 2) -> bool:
        for selector in selectors:
            try:
                if self.sb.is_element_visible(selector):
                    self.sb.click(selector, timeout=timeout)
                    return True
            except Exception as exc:
                self._raise_if_dead(exc)
        return False

    # ------------------------------ SCROLLING --------------------------------
    def _eval_js(self, body_js: str) -> Any:
        """Execute a JS IIFE body safely in both SeleniumBase CDP and WebDriver modes."""
        one_line = " ".join(line.strip() for line in body_js.splitlines() if line.strip())
        return self.sb.execute_script(f"return (function(){{ {one_line} }})()")

    def smooth_scroll_by(self, dy: int, duration_ms: int | None = None) -> None:
        duration_ms = duration_ms or random.randint(500, 1000)
        try:
            if self.headless:
                self._eval_js(f"window.scrollBy({{top: {int(dy)}, left: 0, behavior: 'smooth'}}); return true;")
            else:
                self._eval_js(
                    f"var dy = {int(dy)}, dur = Math.max(220, {int(duration_ms)}); "
                    "var startY = window.pageYOffset || document.documentElement.scrollTop || 0; "
                    "var targetY = startY + dy; var startT = null; "
                    "function ease(t) { return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2; } "
                    "function step(now) { if (startT === null) startT = now; "
                    "var p = Math.min(1, (now - startT) / dur); "
                    "var y = startY + (targetY - startY) * ease(p); "
                    "window.scrollTo({top: y, left: 0, behavior: 'auto'}); "
                    "if (p < 1) { window.requestAnimationFrame(step); } } "
                    "window.requestAnimationFrame(step); return true;"
                )
        except Exception as exc:
            self._raise_if_dead(exc)
            return
        self._sleep(duration_ms / 1000.0 + random.uniform(0.06, 0.16))

    def _at_bottom(self) -> bool:
        try:
            return bool(self._eval_js(
                "return (window.innerHeight + window.pageYOffset) >= "
                "(document.documentElement.scrollHeight - 120);"
            ))
        except Exception as exc:
            self._raise_if_dead(exc)
            return True

    def human_scroll(self, steps: int | None = None) -> None:
        steps = steps or random.randint(3, 6)
        for index in range(steps):
            if self.is_cancelled():
                return
            if index > 0 and random.random() < 0.15:
                self.smooth_scroll_by(-random.randint(120, 320))
            else:
                self.smooth_scroll_by(random.randint(300, 680))
            self.delay(0.22, 0.65)
            if self._at_bottom():
                break

    def scroll(self, n: int = 3) -> None:
        self.human_scroll(n)

    def scroll_to_top(self) -> None:
        try:
            y = int(self._eval_js("return window.pageYOffset || 0;") or 0)
        except Exception as exc:
            self._raise_if_dead(exc)
            return
        if y > 0:
            self.smooth_scroll_by(-y, random.randint(600, 1100))

    def maybe_hover(self, selectors: tuple[str, ...], chance: float = 0.35) -> None:
        if random.random() > chance or self.is_cancelled():
            return
        for selector in selectors:
            try:
                if self.sb.is_element_visible(selector):
                    self.sb.hover(selector)
                    self.delay(0.2, 0.6)
                    return
            except Exception as exc:
                self._raise_if_dead(exc)

    # --------------------------- PAGE STATE / CAPTCHA -------------------------
    @staticmethod
    def _page_state(src: str) -> str:
        if not src:
            return "error"
        low = src.lower()
        if (
            "captchacharacters" in low
            or "enter the characters you see below" in low
            or "type the characters you see in this image" in low
        ):
            return "captcha"
        if "/errors/validatecaptcha" in low:
            return "interstitial"
        if "sorry! something went wrong" in low or "dogsofamazon" in low:
            return "error"
        if "looking for something?" in low and "not a functioning page" in low:
            return "notfound"
        return "ok"

    def _captcha_present(self) -> bool:
        return self._page_state(self.page_source()) == "captcha"

    def _handle_interstitial(self) -> bool:
        selectors = (
            "form[action*='validateCaptcha'] button[type='submit']",
            "form[action*='validateCaptcha'] input[type='submit']",
            "button.a-button-text",
        )
        self.delay(0.4, 0.9)
        if self._click_first(selectors):
            self.log("Clicked Amazon's 'Continue shopping' interstitial.")
            self.delay(1.0, 1.7)
            return True
        return False

    def check_captcha(self) -> None:
        tries = 0
        while not self.is_cancelled() and self._captcha_present():
            tries += 1
            if self.headless:
                if tries > 3:
                    self.log(
                        "CAPTCHA persists in headless mode; continuing without solving it. "
                        "Turn off 'Run browser in background' to solve CAPTCHAs manually.",
                        "error",
                    )
                    return
                wait = random.uniform(45, 90)
                self.log(f"CAPTCHA detected in headless mode. Cooling down {wait:.0f}s, then reloading…", "warning")
                self._sleep(wait)
                try:
                    self.sb.refresh()
                except Exception as exc:
                    self._raise_if_dead(exc)
                self._sleep(2.0)
                continue
            self.resume_event.clear()
            msg = "CAPTCHA detected. Solve it in the opened browser, then click Resume in this app."
            self.log(msg, "warning")
            self.on_captcha(msg)
            while not self.is_cancelled() and not self.resume_event.wait(0.25):
                self._beat()  # waiting for the user to solve the CAPTCHA
            if self.is_cancelled():
                return
            self._sleep(1.0)
            if self._captcha_present():
                self.log("CAPTCHA still appears to be present. Solve it and click Resume again.", "warning")

    def _settle_page(self) -> str:
        for _ in range(4):
            if self.is_cancelled():
                return "cancelled"
            state = self._page_state(self.page_source())
            if state == "interstitial":
                if not self._handle_interstitial():
                    self.check_captcha()
                continue
            if state == "captcha":
                self.check_captcha()
                continue
            return state
        return self._page_state(self.page_source())

    def open_page(
        self,
        url: str,
        wait_for: str | None = None,
        timeout: float = 12,
        attempts: int = PAGE_LOAD_ATTEMPTS,
        label: str = "page",
    ) -> str:
        for attempt in range(1, attempts + 1):
            if self.is_cancelled():
                return "cancelled"
            if attempt > 1:
                self.retries += 1
                self._backoff(attempt - 1, label)
                if self.is_cancelled():
                    return "cancelled"
            try:
                self.sb.open(url)
            except Exception as exc:
                self._raise_if_dead(exc)
                self.log(f"Could not load {label} (attempt {attempt}/{attempts}): {self._short(exc)}", "warning")
                continue
            self.delay(0.9, 1.7)
            state = self._settle_page()
            if state == "cancelled":
                return "cancelled"
            if state == "notfound":
                return "notfound"
            if state != "ok":
                self.log(f"Amazon returned an error page for {label} (attempt {attempt}/{attempts}).", "warning")
                continue
            if wait_for:
                try:
                    self.sb.wait_for_element_present(wait_for, timeout=timeout)
                except Exception as exc:
                    self._raise_if_dead(exc)
                    if attempt < attempts:
                        self.log(f"{label.capitalize()} did not finish loading (attempt {attempt}/{attempts}).", "warning")
                        continue
                    return "missing"
            return "ok"
        return "failed"

    # ------------------------------- TEXT ------------------------------------
    @staticmethod
    def normalize(value: str | None) -> str:
        return re.sub(r"[^a-z0-9]", "", (value or "").lower())

    def brand_ok(self, text: str) -> bool:
        words = re.findall(r"[a-z0-9]+", self.brand.lower())
        if not words:
            return True
        normalized_text = (text or "").lower()
        return all(word in normalized_text for word in words)

    @staticmethod
    def text(node: Any) -> str:
        if not node:
            return ""
        value = _ZERO_WIDTH_RE.sub("", node.get_text(" ", strip=True))
        value = re.sub(r"\s+", " ", value)
        return re.sub(r"\s+([.,:;])", r"\1", value).strip()

    @staticmethod
    def parse_money(text: Any) -> float | None:
        if text is None or text == "":
            return None
        if isinstance(text, (int, float)):
            return float(text)
        match = re.search(r"\d[\d,]*(?:\.\d+)?", str(text).replace("\u00a0", " "))
        if not match:
            return None
        try:
            return float(match.group(0).replace(",", ""))
        except ValueError:
            return None

    @staticmethod
    def _attr_money(node: Any, attr: str) -> float | None:
        if node is None:
            return None
        raw = (node.get(attr) or "").strip()
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    @staticmethod
    def _currency_of(text: str) -> str:
        if not text:
            return ""
        match = re.match(r"\s*([^\d\s.,\-]+)", text)
        if match:
            return match.group(1)
        match = re.search(r"([^\d\s.,\-]+)\s*$", text)
        return match.group(1) if match else ""

    @staticmethod
    def fmt_money(currency: str, value: float | None) -> str:
        if value is None:
            return ""
        sep = " " if currency and currency[-1:].isalpha() else ""
        return f"{currency}{sep}{value:,.2f}"

    def price_text(self, node: Any) -> str:
        if node is None:
            return ""
        offscreen = node.select_one("span.a-offscreen")
        value = self.text(offscreen)
        if value and re.search(r"\d", value):
            return value
        hidden = node.select_one("span[aria-hidden='true']")
        if hidden is not None:
            value = re.sub(r"\s+", "", hidden.get_text("", strip=True))
            if re.search(r"\d", value):
                return value.rstrip(".")
        whole = self.text(node.select_one(".a-price-whole")).replace(" ", "").rstrip(".")
        if whole:
            symbol = self.text(node.select_one(".a-price-symbol"))
            fraction = self.text(node.select_one(".a-price-fraction"))
            return f"{symbol}{whole}{'.' + fraction if fraction else ''}"
        value = self.text(node)
        return value if re.search(r"\d", value) else ""

    def debug_dump(self, name: str) -> str:
        path = os.path.join(self.outdir, f"debug_{name}_{self.timestamp}.html")
        try:
            with open(path, "w", encoding="utf-8") as file:
                file.write(self.page_source())
            self.log(f"Saved diagnostic HTML: {path}", "info")
        except BrowserCrashed:
            raise
        except Exception as exc:
            self.log(f"Could not save diagnostic HTML: {exc}", "warning")
        return path

    # ------------------------------- EXCEL -----------------------------------
    def _xlsx(self, sheets: dict[str, list[dict[str, Any]]], prefix: str, keyword: str | None = None) -> str:
        valid_sheets = [(name, rows) for name, rows in sheets.items() if rows]
        if not valid_sheets:
            self.log(f"Skipped {prefix} export because there were no rows to write.", "warning")
            return ""

        kw = keyword if keyword is not None else self.brand
        safe_parts = [self.platform, kw, self.zip]
        safe_parts = [re.sub(r'[<>:"/\\|?*\s]+', "_", str(part)).strip(" ._") for part in safe_parts]
        filename = f"{prefix}_{'_'.join(p for p in safe_parts if p)}_{self.timestamp}.xlsx"
        path = os.path.join(self.outdir, filename)

        wb = Workbook()
        default_ws = wb.active
        wb.remove(default_ws)

        header_fill = PatternFill("solid", fgColor="1F4E78")
        price_fill = PatternFill("solid", fgColor="375623")
        delivery_fill = PatternFill("solid", fgColor="7030A0")
        header_font = Font(name="Segoe UI", bold=True, color="FFFFFF", size=10)
        body_font = Font(name="Segoe UI", size=10, color="202124")
        bottom_border = Border(bottom=Side(style="thin", color="D9E2F3"))

        for sheet_name, rows in valid_sheets:
            ws = wb.create_sheet(title=re.sub(r"[\\/*?:\[\]]", "_", sheet_name)[:31] or "Data")
            headers: list[str] = []
            for row in rows:
                for key in row.keys():
                    if key not in headers:
                        headers.append(str(key))
            if not headers:
                continue

            ws.append(headers)
            for cell, header in zip(ws[1], headers):
                cell.fill = (
                    price_fill if header in PRICE_HEADERS
                    else delivery_fill if header in DELIVERY_HEADERS
                    else header_fill
                )
                cell.font = header_font
                cell.alignment = Alignment(vertical="center", wrap_text=True)
            ws.row_dimensions[1].height = 24

            for row in rows:
                ws.append([self._excel_value(row.get(header, "")) for header in headers])
                row_num = ws.max_row
                for cell in ws[row_num]:
                    cell.font = body_font
                    cell.border = bottom_border
                    cell.alignment = Alignment(vertical="top", wrap_text=False)

            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for idx, header in enumerate(headers, 1):
                width = min(max(len(header) + 2, 12), 34)
                for row_idx in range(2, min(ws.max_row, 151) + 1):
                    val = ws.cell(row_idx, idx).value
                    if val is not None:
                        width = min(max(width, len(str(val)) + 2), 48)
                ws.column_dimensions[get_column_letter(idx)].width = width

        if not wb.sheetnames:
            wb.close()
            self.log(f"Skipped {prefix} export because there were no usable worksheets.", "warning")
            return ""

        tmp_path = path + ".tmp"
        try:
            wb.save(tmp_path)
            try:
                os.replace(tmp_path, path)
            except PermissionError:
                alt = path[:-5] + f"_{datetime.now().strftime('%H%M%S')}.xlsx"
                os.replace(tmp_path, alt)
                self.log(f"'{os.path.basename(path)}' is open or locked; saved as {os.path.basename(alt)} instead.", "warning")
                path = alt
        except Exception as exc:
            self.log(f"Could not save Excel file {path}: {exc}", "error")
            return ""
        finally:
            wb.close()
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
        self.log(f"Excel saved: {path}", "success")
        return path

    @staticmethod
    def _excel_value(value: Any) -> Any:
        if value is None:
            return ""
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value
        text = ILLEGAL_CHARACTERS_RE.sub("", str(value))
        return text[:32000]

    # ------------------------------ LOCATION ---------------------------------
    def _location_text(self) -> str:
        try:
            return _ZERO_WIDTH_RE.sub("", self.sb.get_text("#glow-ingress-line2", timeout=4) or "").strip()
        except Exception as exc:
            self._raise_if_dead(exc)
            return ""

    def _location_matches(self) -> bool:
        return bool(self.zip) and self.normalize(self.zip) in self.normalize(self._location_text())

    # ================================================================
    #  V10.2 ELEMENT + TYPING  (never touches self.sb.driver)
    # ================================================================
    def _usable_element(self, selector: str, timeout: float = 8):
        """Return an element whose ``send_keys`` is callable, or None.

        V10.2: only uses ``self.sb.find_element``.  Accessing ``self.sb.driver``
        directly (as V10.1 did) killed the UC-mode chromedriver connection with
        a ``HTTPConnectionPool / Max retries exceeded`` error.
        """
        try:
            element = self.sb.find_element(selector, timeout=timeout)
        except Exception as exc:
            self._raise_if_dead(exc)
            return None
        if element is None:
            return None
        try:
            if callable(getattr(element, "send_keys", None)):
                return element
        except Exception:
            pass
        return None

    def _js_set_value(self, selector: str, value: str) -> bool:
        """Set an input's value via JavaScript and dispatch input/change events.

        Used as the last-resort fallback when every element-based approach
        (``find_element`` + ``send_keys``, ``sb.type``) returns a broken proxy
        or raises ``TypeError: 'NoneType' object is not callable``.  Because
        JavaScript runs inside the page, Selenium's WebElement system is
        bypassed entirely.
        """
        try:
            ok = self._eval_js(
                f"var el = document.querySelector({json.dumps(selector)}); "
                "if (!el) { return false; } "
                "el.focus(); el.value = ''; "
                f"el.value = {json.dumps(value)}; "
                "el.dispatchEvent(new Event('input', {bubbles: true})); "
                "el.dispatchEvent(new Event('change', {bubbles: true})); "
                "return true;"
            )
            self.delay(0.2, 0.4)
            return bool(ok)
        except Exception as exc:
            self._raise_if_dead(exc)
            self.log(f"JS value injection failed: {self._short(exc)}", "warning")
            return False

    def _human_type(self, selector: str, value: str) -> bool:
        """Type ``value`` into ``selector`` with three progressively safer fallbacks.

        Path 1 — per-character typing via ``find_element`` + ``send_keys``
                 (used only when the element's ``send_keys`` is callable).
        Path 2 — ``sb.type(selector, value)`` (SeleniumBase's reliable path).
        Path 3 — pure JavaScript value injection + ``input``/``change`` events.
        """
        # --- Path 1: per-character typing --------------------------------
        element = self._usable_element(selector, timeout=8)
        if element is not None:
            try:
                try:
                    element.click()
                except Exception:
                    pass
                self.delay(0.2, 0.4)
                try:
                    element.clear()
                except Exception:
                    pass
                self.delay(0.1, 0.2)

                for char in value:
                    if self.is_cancelled():
                        return False
                    element.send_keys(char)
                    self._sleep(random.uniform(0.05, 0.11) * self.profile["mult"])
                    if random.random() < 0.07:
                        self._sleep(random.uniform(0.10, 0.22) * self.profile["mult"])

                self.delay(0.2, 0.4)
                try:
                    typed = (element.get_attribute("value") or "").strip()
                except Exception:
                    typed = ""
                if typed == value:
                    return True
                self.log(
                    f"Per-char typed '{typed}'; falling back to sb.type().",
                    "warning",
                )
            except (TypeError, AttributeError) as exc:
                self.log(
                    f"Per-char typing failed ({self._short(exc)}); falling back to sb.type().",
                    "warning",
                )
            except Exception as exc:
                self._raise_if_dead(exc)
                self.log(
                    f"Per-char typing error ({self._short(exc)}); falling back to sb.type().",
                    "warning",
                )

        # --- Path 2: sb.type ---------------------------------------------
        try:
            self.sb.clear(selector)
        except Exception:
            pass
        try:
            self.sb.type(selector, value, timeout=8)
            self.delay(0.2, 0.4)
            try:
                typed = (self.sb.get_value(selector) or "").strip()
                if typed == value:
                    return True
                self.log(
                    f"sb.type read back '{typed}'; falling back to JS injection.",
                    "warning",
                )
            except Exception:
                return True  # optimistically assume success
        except (TypeError, AttributeError) as exc:
            self.log(
                f"sb.type failed ({self._short(exc)}); falling back to JS injection.",
                "warning",
            )
        except Exception as exc:
            self._raise_if_dead(exc)
            self.log(
                f"sb.type error ({self._short(exc)}); falling back to JS injection.",
                "warning",
            )

        # --- Path 3: JS injection ----------------------------------------
        return self._js_set_value(selector, value)

    def _type_brand_and_search(self) -> bool:
        """Type the brand into the Amazon search bar and submit it."""
        typed = False

        # --- Path 1: per-character typing --------------------------------
        element = self._usable_element(SEARCH_BOX, timeout=8)
        if element is not None:
            try:
                try:
                    element.click()
                except Exception:
                    pass
                self.delay(0.2, 0.45)
                try:
                    element.clear()
                except Exception:
                    pass
                self.delay(0.1, 0.25)

                for char in self.brand:
                    if self.is_cancelled():
                        return False
                    element.send_keys(char)
                    self._sleep(random.uniform(0.05, 0.10) * self.profile["mult"])
                    if random.random() < 0.06:
                        self._sleep(random.uniform(0.08, 0.18) * self.profile["mult"])

                self.delay(0.25, 0.6)
                try:
                    val = (element.get_attribute("value") or "").strip()
                    if val == self.brand:
                        typed = True
                except Exception:
                    pass
            except (TypeError, AttributeError) as exc:
                self.log(
                    f"Per-char brand typing failed ({self._short(exc)}); using sb.type().",
                    "warning",
                )
            except Exception as exc:
                self._raise_if_dead(exc)
                self.log(
                    f"Per-char brand typing error ({self._short(exc)}); using sb.type().",
                    "warning",
                )

        # --- Path 2: sb.type ---------------------------------------------
        if not typed:
            try:
                self.sb.clear(SEARCH_BOX)
            except Exception:
                pass
            try:
                self.sb.type(SEARCH_BOX, self.brand, timeout=8)
                self.delay(0.25, 0.6)
                typed = True
            except (TypeError, AttributeError) as exc:
                self.log(
                    f"sb.type failed ({self._short(exc)}); using JS injection.",
                    "warning",
                )
            except Exception as exc:
                self._raise_if_dead(exc)
                self.log(
                    f"sb.type error ({self._short(exc)}); using JS injection.",
                    "warning",
                )

        # --- Path 3: JS injection ----------------------------------------
        if not typed:
            if not self._js_set_value(SEARCH_BOX, self.brand):
                return False

        # Submit (Enter key; fall back to form.submit via JS)
        try:
            self.sb.press_keys(SEARCH_BOX, Keys.ENTER)
            return True
        except Exception as exc:
            self._raise_if_dead(exc)
            try:
                self._eval_js(
                    f"var el = document.querySelector({json.dumps(SEARCH_BOX)}); "
                    "if (el) { var form = el.closest('form'); if (form) { form.submit(); return true; } } "
                    "return false;"
                )
                return True
            except Exception as exc2:
                self._raise_if_dead(exc2)
                self.log(f"Search form submission failed: {self._short(exc2)}", "warning")
                return False

    # -------------------------- ZIP / LOCATION FLOW --------------------------
    def _enter_zip_once(self) -> str:
        self.maybe_hover(LOCATION_LINK, chance=0.8)
        self.delay(0.25, 0.6)
        if not self._click_first(LOCATION_LINK, timeout=4):
            self.log("Could not find the delivery-location link in the Amazon header.", "warning")
            return "failed"
        try:
            self.sb.wait_for_element_visible(ZIP_INPUT, timeout=8)
        except Exception as exc:
            self._raise_if_dead(exc)
            if self._visible("#GLUXCityList") or self._visible("#GLUXCountryList") or self._visible("select[name='city']"):
                return "unsupported"
            return "failed"

        self.delay(0.35, 0.7)
        if not self._human_type(ZIP_INPUT, self.zip):
            return "failed"
        self.delay(0.25, 0.6)

        if not self._click_first(ZIP_APPLY, timeout=3):
            try:
                self.sb.find_element(ZIP_INPUT, timeout=2).send_keys(Keys.ENTER)
            except Exception as exc:
                self._raise_if_dead(exc)
                return "failed"

        deadline = time.time() + 10
        while time.time() < deadline and not self.is_cancelled():
            try:
                if self.sb.is_element_visible("#GLUXZipError"):
                    return "invalid"
                if self.sb.is_element_visible("#GLUXZipServerError"):
                    return "unavailable"
                for selector in ZIP_CONFIRM:
                    if self.sb.is_element_visible(selector):
                        self.delay(0.25, 0.6)
                        self.sb.click(selector, timeout=2)
                        self.delay(1.0, 1.7)
                        return "applied"
                if not self.sb.is_element_visible(ZIP_INPUT):
                    self.delay(1.0, 1.7)
                    return "applied"
            except Exception as exc:
                self._raise_if_dead(exc)
            self._sleep(0.3)
        return "applied"

    def _verify_location(self) -> bool:
        for attempt in range(3):
            if self.is_cancelled():
                return False
            if self._location_matches():
                return True
            self._sleep(1.0)
            if attempt == 1:
                try:
                    self.sb.refresh()
                except Exception as exc:
                    self._raise_if_dead(exc)
                self.delay(1.0, 1.7)
        return self._location_matches()

    def set_zip(self) -> None:
        state = self.open_page(self.base, wait_for="#nav-belt, #navbar, #nav-logo", label="Amazon home page")
        if state == "cancelled" or self.is_cancelled():
            return
        if not self.zip:
            self.log("No ZIP/pincode supplied; using Amazon's default delivery location.")
            return
        if self.platform == "Amazon.in" and not re.fullmatch(r"\d{6}", self.zip):
            self.log(f"'{self.zip}' does not look like a 6-digit Indian pincode; trying anyway.", "warning")
        self.human_scroll(steps=random.randint(1, 2))
        self.scroll_to_top()

        if self._location_matches():
            self.zip_verified = True
            self.log(f"Delivery location already matches {self.zip}: {self._location_text()}", "success")
            return

        for attempt in range(1, ZIP_ATTEMPTS + 1):
            if self.is_cancelled():
                return
            result = self._enter_zip_once()
            if result == "unsupported":
                self.log(f"{self.platform} uses a city/area picker instead of a ZIP field; keeping the current location.", "warning")
                return
            if result == "invalid":
                self.log(f"Amazon rejected '{self.zip}' as an invalid pincode/ZIP. Check the value in Settings.", "error")
                self._click_first(("button[data-action='a-popover-close']", ".a-popover-header .a-button-close"))
                return
            if result == "unavailable":
                self.log(f"Amazon reports pincode {self.zip} is currently not available (attempt {attempt}/{ZIP_ATTEMPTS}).", "warning")
            if result in ("applied", "unavailable") and self._verify_location():
                self.zip_verified = True
                self.log(f"Delivery location set and verified: {self._location_text()}", "success")
                return
            if attempt < ZIP_ATTEMPTS:
                self.retries += 1
                self.log(f"Delivery location not confirmed yet (attempt {attempt}/{ZIP_ATTEMPTS}); retrying…", "warning")
                self.open_page(self.base, wait_for="#nav-belt, #navbar, #nav-logo", label="Amazon home page")
        self.log(
            f"Could not verify delivery location {self.zip}; continuing with '{self._location_text() or 'unknown'}'. "
            "Check the 'Deliver To' column in the output.",
            "warning",
        )

    # ------------------------------ STEP 1 -----------------------------------
    def scrape_grid(self, pages: int) -> list[dict[str, Any]]:
        products = self.products
        seen = self._grid_seen

        for page_num in range(self._grid_next_page, pages + 1):
            if self.is_cancelled():
                break

            if page_num == 1 and self._grid_next_page == 1:
                current_url = ""
                try:
                    current_url = self.sb.get_current_url() or ""
                except Exception:
                    pass
                if not current_url or not current_url.startswith(self.base) or "/dp/" in current_url:
                    self.open_page(self.base, wait_for="#nav-belt, #navbar, #nav-logo", timeout=10, attempts=2, label="Amazon home")
                if self.is_cancelled():
                    break

                self.log(f"Typing '{self.brand}' into the Amazon search box…")
                self.progress("Searching products", 4, f"Typing search: {self.brand}")
                if self._type_brand_and_search():
                    try:
                        self.sb.wait_for_element_present(GRID_CARD, timeout=15)
                        self.delay(1.0, 1.7)
                        state = "ok"
                    except Exception as exc:
                        self._raise_if_dead(exc)
                        state = "failed"
                else:
                    state = "failed"
                if state != "ok":
                    self.log("Search box submission did not return results; using direct URL.", "warning")
                    url = f"{self.base}/s?k={quote_plus(self.brand)}&page=1"
                    state = self.open_page(url, wait_for=GRID_CARD, timeout=10,
                                           attempts=2, label="search page 1")
            else:
                url = f"{self.base}/s?k={quote_plus(self.brand)}&page={page_num}"
                self.log(f"Searching results page {page_num} of {pages}…")
                self.progress(
                    "Searching products",
                    4 + 40 * (page_num - 1) / max(pages, 1),
                    f"Loading search page {page_num}/{pages}",
                    products=len(products),
                )
                state = self.open_page(url, wait_for=GRID_CARD, timeout=10,
                                       attempts=2, label=f"search page {page_num}")

            if state == "cancelled":
                break
            if state != "ok":
                self.log(f"No search cards found on page {page_num}; stopping grid search.", "warning")
                if page_num == 1:
                    self.debug_dump("grid_page1")
                self._grid_done = True
                break

            self.maybe_hover((f"{GRID_CARD} h2", f"{GRID_CARD} img.s-image"))
            self.human_scroll(steps=random.randint(4, 7))
            soup = self.soup()
            cards = soup.select(f"{GRID_CARD}[data-asin]")
            new_kept = 0
            filtered_out = 0

            for card in cards:
                asin = (card.get("data-asin") or "").strip()
                if not asin or asin in seen:
                    continue
                seen.add(asin)

                title = self.text(card.select_one("h2"))
                brand_node = card.select_one(
                    "h2 ~ div span.a-size-base-plus, span.a-size-base-plus.a-color-base"
                )
                brand_text = self.text(brand_node)

                if self.filter_by_brand and not self.brand_ok(f"{brand_text} {title}"):
                    filtered_out += 1
                    continue

                card_text = self.text(card)
                price = ""
                for p_node in card.select(
                    "[data-cy='price-recipe'] span.a-price:not(.a-text-price), "
                    "span.a-price:not(.a-text-price)"
                ):
                    price = self.price_text(p_node)
                    if price:
                        break
                if not price:
                    sec_offer = card.select_one("[data-cy='secondary-offer-recipe'] .a-color-base")
                    if sec_offer is not None and re.search(r"\d", self.text(sec_offer)):
                        price = self.text(sec_offer)
                mrp = ""
                for m_node in card.select("span.a-price.a-text-price"):
                    mrp = self.price_text(m_node)
                    if mrp:
                        break
                discount_match = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%\s*off", card_text, re.IGNORECASE)
                discount = f"{discount_match.group(1)}%" if discount_match else ""
                if not discount:
                    p_val, m_val = self.parse_money(price), self.parse_money(mrp)
                    if p_val is not None and m_val and m_val > p_val:
                        discount = f"{round((m_val - p_val) / m_val * 100)}%"
                rating = card.select_one("span.a-icon-alt")
                reviews = card.select_one("span.s-underline-text, a[href*='customerReviews'] span")
                image_node = card.select_one("img.s-image")
                delivery = ""
                for d_sel in (
                    "div[data-cy='delivery-recipe']",
                    "div.udm-primary-delivery-message",
                    "span[aria-label*='delivery' i]",
                    "span[aria-label*='Delivery' i]",
                ):
                    d_node = card.select_one(d_sel)
                    if d_node is not None and self.text(d_node):
                        delivery = self.text(d_node)
                        break

                products.append({
                    "ASIN": asin,
                    "Title": title,
                    "Brand": brand_text,
                    "Price": price,
                    "MRP": mrp,
                    "Discount % (search)": discount,
                    "Rating": rating.get_text(strip=True).split(" ")[0] if rating else "",
                    "Reviews": reviews.get_text(strip=True) if reviews else "",
                    "Sponsored": "Yes" if "Sponsored" in card_text else "No",
                    "Delivery (search)": delivery[:160],
                    "Image URL": image_node.get("src", "") if image_node else "",
                    "Product URL": f"{self.base}/dp/{asin}",
                    "Page": page_num,
                    "Platform": self.platform,
                    "ZIP": self.zip,
                })
                new_kept += 1

            self._grid_next_page = page_num + 1
            suffix = f", {filtered_out} filtered out" if self.filter_by_brand else ", other brands included"
            self.log(f"Page {page_num}: {len(cards)} cards, {new_kept} new products; {len(products)} total{suffix}.")
            self.progress(
                "Searching products",
                4 + 40 * page_num / max(pages, 1),
                f"Collected {len(products)} products from page {page_num}/{pages}",
                products=len(products),
            )
            if not cards:
                self._grid_done = True
                break
            if (
                page_num < pages
                and soup.select_one(".s-pagination-strip")
                and not soup.select_one("a.s-pagination-next")
            ):
                self.log("Reached the last page of search results.")
                self._grid_done = True
                break
            self.maybe_take_break()

        if not self.is_cancelled():
            self._grid_done = True
        return products

    # ------------------------------ STEP 2 -----------------------------------
    def pdp_brand(self, soup: BeautifulSoup) -> str:
        node = soup.select_one("tr.po-brand td.a-span9 span")
        if node and self.text(node):
            return self.text(node)

        byline = self.text(soup.select_one("#bylineInfo"))
        byline = re.sub(r"^(Visit the|Brand:)\s*", "", byline, flags=re.IGNORECASE)
        byline = re.sub(r"\s*Store$", "", byline, flags=re.IGNORECASE)
        return byline.strip()

    def _coupon_text(self, soup: BeautifulSoup) -> str:
        for selector in (
            "#couponsInBuybox_feature_div", "#promoPriceBlockMessage_feature_div",
            "#vpcButton", "#couponBadge", "#applicable_promotion_list_sec",
        ):
            value = self.text(soup.select_one(selector))
            if not value or "coupon" not in value.lower():
                continue
            match = re.search(r"((?:Apply|Save|Extra|Get)\b[^.|]{0,60}?coupon)", value, re.IGNORECASE)
            return (match.group(1) if match else value)[:140]
        return ""

    @staticmethod
    def _coupon_effective(coupon: str, price: float) -> float | None:
        match = re.search(r"(\d+(?:\.\d+)?)\s*%", coupon)
        if match:
            return round(price * (1 - float(match.group(1)) / 100), 2)
        match = re.search(r"(?:\u20b9|\$|AED|SAR|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)", coupon, re.IGNORECASE)
        if match:
            amount = float(match.group(1).replace(",", ""))
            if 0 < amount < price:
                return round(price - amount, 2)
        return None

    def _finalize_pricing(
        self,
        *,
        current: str = "",
        mrp: str = "",
        current_value: float | None = None,
        mrp_value: float | None = None,
        savings_text: str = "",
        currency: str = "",
        coupon: str = "",
        deal: str = "",
        mrp_label: str = "",
        shipping_value: float | None = None,
        unit_price: str = "",
    ) -> dict[str, Any]:
        current, mrp = (current or "").strip(), (mrp or "").strip()
        if current_value is None:
            current_value = self.parse_money(current)
        if mrp_value is None:
            mrp_value = self.parse_money(mrp)
        currency = currency or self._currency_of(current) or self._currency_of(mrp)
        if not current and current_value is not None:
            current = self.fmt_money(currency, current_value)
        if not mrp and mrp_value:
            mrp = self.fmt_money(currency, mrp_value)

        pct: float | None = None
        match = re.search(r"(\d+(?:\.\d+)?)\s*%", savings_text or "")
        if match:
            pct = float(match.group(1))
        discount_amount: float | None = None
        if mrp_value and current_value is not None and mrp_value > current_value:
            discount_amount = round(mrp_value - current_value, 2)
            if pct is None:
                pct = float(round(discount_amount / mrp_value * 100))

        discounted_value = current_value
        if coupon and current_value is not None:
            effective = self._coupon_effective(coupon, current_value)
            if effective is not None:
                discounted_value = effective

        shipping = ""
        if shipping_value is not None:
            shipping = "FREE" if shipping_value == 0 else self.fmt_money(currency, shipping_value)

        return {
            "Currency": currency,
            "MRP Label": mrp_label,
            "MRP (MSRP)": mrp,
            "Current Price": current,
            "Discount %": f"{pct:g}%" if pct is not None else "",
            "Discount Amount": self.fmt_money(currency, discount_amount) if discount_amount else "",
            "Coupon": coupon,
            "Discounted Price": self.fmt_money(currency, discounted_value) if discounted_value is not None else "",
            "Deal Badge": deal,
            "Shipping Charge": shipping,
            "Price Per Unit": unit_price,
            "MRP Value": mrp_value if mrp_value is not None else "",
            "Current Price Value": current_value if current_value is not None else "",
            "Discounted Price Value": round(discounted_value, 2) if discounted_value is not None else "",
            "Discount % Value": pct if pct is not None else "",
        }

    def _platform_currency(self) -> str:
        return PLATFORM_CURRENCY.get(self.platform, "")

    @staticmethod
    def _in_excluded_container(node: Any) -> bool:
        """Return True if node is inside a variation twister or recommendation carousel."""
        if node is None:
            return True
        parent = getattr(node, "parent", None)
        while parent is not None:
            pid = str(parent.get("id") or "")
            if pid in {
                "twister-plus-inline-twister", "twister",
                "sims-consolidated-1_feature_div", "sims-consolidated-2_feature_div",
                "sims-consolidated-3_feature_div", "sp_detail", "sp_detail2",
            } or pid.startswith("inline-twister-"):
                return True
            classes = parent.get("class") or []
            if "a-carousel-container" in classes or "inline-twister-swatch" in classes:
                return True
            parent = getattr(parent, "parent", None)
        return False

    def _first_price_in(self, scope: Any, selectors: tuple[str, ...], skip_excluded: bool = True) -> str:
        if scope is None:
            return ""
        for sel in selectors:
            for node in scope.select(sel):
                if skip_excluded and self._in_excluded_container(node):
                    continue
                val = self.price_text(node)
                if val and re.search(r"\d", val):
                    return val
        return ""

    def parse_pricing(self, soup: BeautifulSoup, html: str = "") -> dict[str, Any]:
        candidate_scopes: list[Any] = []
        for sel in (
            "#corePriceDisplay_desktop_feature_div",
            "#corePrice_desktop",
            "#corePrice_feature_div",
            "#apex_desktop",
            "#apex_offerDisplay_desktop",
            "#buybox",
            "#buybox-see-all-buying-choices",
            "#centerCol",
            "#ppd",
        ):
            node = soup.select_one(sel)
            if node is not None and all(node is not s for s in candidate_scopes):
                candidate_scopes.append(node)
        candidate_scopes.append(soup)

        def find_identifier() -> Any:
            for container_sel in (
                "#corePriceDisplay_desktop_feature_div",
                "#corePrice_feature_div",
                "#apex_offerDisplay_desktop",
                "#apex_desktop",
                "#buybox",
            ):
                container = soup.select_one(container_sel)
                if container is None:
                    continue
                for node in container.select("[data-csa-c-price-to-pay]"):
                    if self._in_excluded_container(node):
                        continue
                    if (node.get("data-csa-c-buying-option-type") or "").upper() == "NEW":
                        return node
                for node in container.select("[data-csa-c-price-to-pay]"):
                    if not self._in_excluded_container(node):
                        return node
            for node in soup.select("[data-csa-c-price-to-pay]"):
                if self._in_excluded_container(node):
                    continue
                if (node.get("data-csa-c-buying-option-type") or "").upper() == "NEW":
                    return node
            for node in soup.select("[data-csa-c-price-to-pay]"):
                if not self._in_excluded_container(node):
                    return node
            return None

        identifier = find_identifier()

        primary_price_selectors = (
            "span.apex-pricetopay-value",
            "span.priceToPay",
            "span.reinventPricePriceToPayMargin",
            "span.a-price:not(.a-text-price)",
        )
        fallback_price_selectors = (
            "#priceblock_dealprice",
            "#priceblock_ourprice",
            "#priceblock_saleprice",
            "#price_inside_buybox",
            "#newBuyBoxPrice",
            "#tp_price_block_total_price_ww",
            "#tmmSwatches .swatchElement.selected .a-color-price",
            "#price",
            "#olp_feature_div .a-price:not(.a-text-price)",
            "#aod-price-0 .a-price:not(.a-text-price)",
            ".buying-choices .a-price:not(.a-text-price)",
            "#buybox-see-all-buying-choices .a-price",
        )

        def price_in(scope: Any) -> str:
            text = self._first_price_in(scope, primary_price_selectors, skip_excluded=True)
            if text:
                return text
            for fallback in fallback_price_selectors:
                for node in soup.select(fallback):
                    if self._in_excluded_container(node):
                        continue
                    value = self.price_text(node) or self.text(node)
                    if value and re.search(r"\d", value):
                        return value
            return ""

        current = ""
        scope = soup
        for candidate in candidate_scopes:
            candidate_price = price_in(candidate)
            if candidate_price:
                current = candidate_price
                scope = candidate
                break

        # ---- Fallback 1: accessibility label ----
        if not current:
            for label in soup.select("#apex-pricetopay-accessibility-label, .apex-pricetopay-accessibility-label"):
                if self._in_excluded_container(label):
                    continue
                label_text = self.text(label)
                match = re.match(r"([^\s]+)", label_text)
                if match and re.search(r"\d", match.group(1)):
                    current = match.group(1)
                    break

        # ---- Fallback 2: Other Sellers / AOD blocks ----
        if not current:
            olp = soup.select_one(
                "#olp_feature_div, #aod-container, #aod-padded-container, .buying-choices"
            )
            if olp is not None:
                price_node = olp.select_one(
                    ".a-price:not(.a-text-price), .a-offscreen, .a-color-price"
                )
                if price_node is not None:
                    current = self.price_text(price_node) or self.text(price_node)

        avail_Check = (
            self.text(soup.select_one("#availability .primary-availability-message"))
            or self.text(soup.select_one("#availability"))
            or self.text(soup.select_one("#outOfStock"))
        ).lower()
        is_unavailable = (
            "currently unavailable" in avail_Check
            or "temporarily out of stock" in avail_Check
        )

        # ---- Fallback 3: raw HTML JSON (last resort when product is not unavailable) ----
        json_current_value: float | None = None
        if not current and html and not is_unavailable:
            match = re.search(r'"priceAmount"\s*:\s*"?([\d.]+)"?', html)
            if match is None:
                match = re.search(r'"displayPrice"\s*:\s*"([^"]+)"', html)
            if match is not None:
                json_current_value = self.parse_money(match.group(1))

        mrp_selectors = (
            "span.apex-basisprice-value",
            "span.a-price.a-text-price[data-a-strike='true']",
            ".basisPrice span.a-price",
            "span.a-price.a-text-price:not(.apex-pricetopay-value)",
        )
        mrp = self._first_price_in(scope, mrp_selectors, skip_excluded=True)
        if not mrp:
            mrp = self._first_price_in(soup, mrp_selectors, skip_excluded=True)
        if not mrp:
            for label in soup.select(".apex-basisprice-offscreen-label"):
                if self._in_excluded_container(label):
                    continue
                label_text = self.text(label)
                match = re.search(r"([₹$€£]?\s*\d[\d,]*(?:\.\d+)?)", label_text)
                if match:
                    mrp = match.group(1).replace(" ", "")
                    break
        if not mrp:
            mrp = self.text(soup.select_one("#listPrice, #priceblock_listprice"))
        if not mrp:
            olp_mrp = soup.select_one(
                "#olp_feature_div .a-text-price, .buying-choices .a-text-price"
            )
            if olp_mrp is not None:
                mrp = self.price_text(olp_mrp)

        mrp_value = self._attr_money(identifier, "data-csa-c-strike-through-price")
        if mrp_value is None:
            mrp_value = self.parse_money(mrp)
        if not mrp and mrp_value is not None:
            mrp = self.fmt_money(self._currency_of(current), mrp_value)

        current_value = self._attr_money(identifier, "data-csa-c-price-to-pay")
        if current_value is None and not is_unavailable:
            hidden = soup.select_one("input#twister-plus-price-data-price")
            if hidden is not None:
                current_value = self.parse_money(hidden.get("value"))
        if current_value is None:
            current_value = json_current_value
        if current_value is None:
            current_value = self.parse_money(current)

        mrp_label = self.text(scope.select_one(".apex-basisprice-label")).rstrip(":").strip()
        savings = ""
        for sav_node in scope.select(".apex-savings-percentage, .savingsPercentage, .savingPriceOverride"):
            if not self._in_excluded_container(sav_node) and self.text(sav_node):
                savings = self.text(sav_node)
                break
        if not savings:
            for label in soup.select("#apex-pricetopay-accessibility-label, .apex-pricetopay-accessibility-label"):
                if self._in_excluded_container(label):
                    continue
                label_text = self.text(label)
                match = re.search(r"(\d+(?:\.\d+)?)\s*percent", label_text, re.IGNORECASE)
                if match:
                    savings = f"-{match.group(1)}%"
                    break

        currency = ""
        for sym_node in scope.select(".a-price-symbol"):
            if not self._in_excluded_container(sym_node) and self.text(sym_node):
                currency = self.text(sym_node)
                break
        if not currency:
            currency = self._currency_of(current) or self._currency_of(mrp)
        if not currency:
            currency = self._platform_currency()

        deal = self.text(soup.select_one(
            "#dealBadge_feature_div .dealBadgeTextColor, #dealBadgeSupportingText, #dealBadge_feature_div"
        ))[:80]
        unit_price = self.text(scope.select_one("span.pricePerUnit"))[:60]

        return self._finalize_pricing(
            current=current,
            mrp=mrp,
            current_value=current_value,
            mrp_value=mrp_value,
            savings_text=savings,
            currency=currency,
            coupon=self._coupon_text(soup),
            deal=deal,
            mrp_label=mrp_label,
            shipping_value=self._attr_money(identifier, "data-csa-c-shipping-charge"),
            unit_price=unit_price,
        )

    def parse_swatch_pricing(self, item: Any) -> dict[str, Any]:
        current = self._first_price_in(
            item,
            ("span.apex-pricetopay-value", "span.priceToPay", "span.a-price:not(.a-text-price)"),
            skip_excluded=False,
        )
        if not current:
            label = item.select_one(".apex-pricetopay-accessibility-label")
            if label is not None:
                match = re.match(r"([^\s]+)", self.text(label))
                if match and re.search(r"\d", match.group(1)):
                    current = match.group(1)

        mrp = self._first_price_in(
            item,
            (
                "span.apex-basisprice-value",
                "span.basisPriceReplacementText span.a-price",
                "span.a-price.a-text-price[data-a-strike='true']",
                "span.a-price.a-text-price:not(.apex-pricetopay-value)",
            ),
            skip_excluded=False,
        )
        savings = self.text(item.select_one(".apex-savings-percentage, .savingsPercentage"))
        if not savings:
            label = item.select_one(".apex-pricetopay-accessibility-label")
            if label is not None:
                match = re.search(r"(\d+(?:\.\d+)?)\s*percent", self.text(label), re.IGNORECASE)
                if match:
                    savings = f"-{match.group(1)}%"
        currency = self._currency_of(current) or self._currency_of(mrp) or self._platform_currency()
        return self._finalize_pricing(current=current, mrp=mrp, savings_text=savings, currency=currency)

    def parse_delivery(self, soup: BeautifulSoup) -> dict[str, Any]:
        block = soup.select_one(
            "#mir-layout-DELIVERY_BLOCK, #deliveryBlockMessage, #deliveryMessageMirId, "
            "#ddmDeliveryMessage, #delivery-message, #dynamicDeliveryMessage, "
            "#globalStoreInfoBullets_feature_div"
        )
        primary = secondary = None
        if block is not None:
            primary = (
                block.select_one("[id*='PRIMARY_DELIVERY_MESSAGE'] [data-csa-c-delivery-time]")
                or block.select_one("[data-csa-c-delivery-time]")
            )
            secondary = block.select_one("[id*='SECONDARY_DELIVERY_MESSAGE'] [data-csa-c-delivery-time]")
        if primary is None:
            primary = soup.select_one("[data-csa-c-content-id='DEXUnifiedCXPDM'][data-csa-c-delivery-time]")
        if primary is None:
            for candidate in soup.select("[data-csa-c-delivery-time]"):
                if (candidate.get("data-csa-c-delivery-time") or "").strip():
                    primary = candidate
                    break

        def message(node: Any) -> str:
            value = self.text(node)
            value = re.sub(r"\s*\.?\s*Details\s*$", "", value).strip()
            return value[:220]

        def delivery_time(node: Any) -> str:
            if node is None:
                return ""
            value = (node.get("data-csa-c-delivery-time") or "").strip()
            if value:
                return value
            bold = node.select_one(".a-text-bold")
            if bold is not None:
                return self.text(bold)
            return ""

        delivery_time_value = delivery_time(primary)
        if not delivery_time_value and block is not None:
            for bold in block.select(".a-text-bold"):
                b_text = self.text(bold)
                if b_text and re.search(
                    r"(?:Today|Tomorrow|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|"
                    r"Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|\d{1,2})",
                    b_text,
                    re.IGNORECASE,
                ):
                    delivery_time_value = b_text
                    break
        if not delivery_time_value and block is not None:
            block_text = self.text(block)
            match = re.search(
                r"((?:Today|Tomorrow)(?:\s*,?\s*[^.|]{0,30})?|"
                r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)[^.]*?\d{1,2}\s+\w+|"
                r"\d{1,2}(?:\s*[-–]\s*\d{1,2})?\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
                r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)|"
                r"(?:Usually dispatched in|Ships within)\s+[^.]{1,35})",
                block_text,
                re.IGNORECASE,
            )
            if match:
                delivery_time_value = match.group(1).strip().rstrip(",.")

        delivery_charge = ""
        if primary is not None:
            delivery_charge = (primary.get("data-csa-c-delivery-price") or "").strip()
        if not delivery_charge and block is not None:
            block_text = self.text(block).lower()
            if "free delivery" in block_text or "free shipping" in block_text:
                delivery_charge = "FREE"

        cutoff = ""
        for node in (primary, secondary):
            if node is not None and node.get("data-csa-c-delivery-cutoff"):
                cutoff = node["data-csa-c-delivery-cutoff"].strip()
                break
        cutoff = cutoff or self.text(soup.select_one("#ftCountdown, .ftCountdownClass"))

        deliver_to = (
            self.text(soup.select_one("#contextualIngressPtLabel_deliveryShortLine"))
            or self.text(soup.select_one("#glow-ingress-line2"))
        )
        deliver_to = re.sub(r"^\s*Deliver(?:ing)?\s+to\s*", "", deliver_to, flags=re.IGNORECASE).strip()

        availability = (
            self.text(soup.select_one("#availability .primary-availability-message"))
            or self.text(soup.select_one("#availability"))
            or self.text(soup.select_one("#outOfStock"))
            or self.text(soup.select_one("#twister-avail-fallback"))
        )

        ships_from = ""
        for selector in (
            "#fulfillerInfoFeature_feature_div .offer-display-feature-text-message",
            "[tabular-attribute-name='Ships from'] .tabular-buybox-text",
        ):
            ships_from = self.text(soup.select_one(selector))
            if ships_from:
                break

        sold_by = ""
        for selector in (
            "#merchant-trust-info-card",
            "#merchantInfoFeature_feature_div .offer-display-feature-text-message",
            "[tabular-attribute-name='Sold by'] .tabular-buybox-text",
            "#sellerProfileTriggerId",
            "#merchant-info a span",
        ):
            value = self.text(soup.select_one(selector))
            if value and not value.lower().startswith("learn more"):
                sold_by = value
                break

        return {
            "Availability": availability[:160],
            "Delivery Time": delivery_time_value,
            "Delivery Charge": delivery_charge,
            "Delivery Message": message(primary) or message(block),
            "Fastest Delivery": message(secondary),
            "Order Within": cutoff[:80],
            "Delivery Program": (primary.get("data-csa-c-delivery-benefit-program-id") or "").strip() if primary is not None else "",
            "Deliver To": deliver_to[:120],
            "Ships From": ships_from[:80],
            "Sold By": sold_by[:120],
        }

    def page_details(self, soup: BeautifulSoup, html: str, grid_asin: str) -> dict[str, Any]:
        parent = ""
        parent_input = soup.select_one("input#parentASIN")
        if parent_input and parent_input.get("value"):
            parent = parent_input["value"].strip()
        if not parent:
            match = re.search(r'"parentAsin"\s*:\s*"([A-Z0-9]{10})"', html)
            if match:
                parent = match.group(1)

        current_asin = ""
        current_input = soup.select_one("input#ASIN")
        if current_input and current_input.get("value"):
            current_asin = current_input["value"].strip()
        current_asin = current_asin or grid_asin
        parent = parent or current_asin

        rating = ""
        rating_node = soup.select_one("#acrPopover")
        if rating_node is not None:
            match = re.search(r"\d+(?:[.,]\d+)?", rating_node.get("title") or self.text(rating_node))
            rating = match.group(0) if match else ""
        reviews = self.text(soup.select_one("#acrCustomerReviewText"))
        match = re.search(r"\d[\d,.]*", reviews)
        reviews = match.group(0) if match else reviews

        details: dict[str, Any] = {
            "ASIN": current_asin,
            "Parent ASIN": parent,
            "Listing ASIN": grid_asin,
            "Title": (self.text(soup.select_one("#productTitle")) or self.text(soup.select_one("#title")))[:200],
            "PDP Brand": self.pdp_brand(soup),
            "Rating": rating,
            "Review Count": reviews,
        }
        details.update(self.parse_pricing(soup, html))
        details.update(self.parse_delivery(soup))
        if not details.get("Availability"):
            if soup.select_one("#add-to-cart-button, #buy-now-button") is not None or (
                details.get("Current Price") and details.get("Delivery Time")
            ):
                details["Availability"] = "In stock"
        details["Product URL"] = f"{self.base}/dp/{current_asin}"
        details["Captured At"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return {column: details.get(column, "") for column in DETAIL_COLUMNS}

    def _variation_row(
        self,
        *,
        parent: str,
        child: str,
        dimension: str,
        dimension_key: str,
        value: str,
        selected: bool,
        unavailable: bool,
        availability: str,
        pricing: dict[str, Any],
        delivery: dict[str, Any],
        source: str,
        brand: str,
        grid_asin: str,
        title: str,
    ) -> dict[str, Any]:
        row: dict[str, Any] = {
            "Parent ASIN": parent,
            "Child ASIN": child,
            "Dimension": dimension,
            "Dimension Key": dimension_key,
            "Variant Value": value,
            "Selected": "Yes" if selected else "No",
            "Unavailable": "Yes" if unavailable else "No",
        }
        for column in ROW_PRICE_COLUMNS:
            row[column] = pricing.get(column, "")
        row["Availability"] = availability
        for column in ROW_DELIVERY_COLUMNS:
            row[column] = delivery.get(column, "")
        row["Price Source"] = source
        row["PDP Brand"] = brand
        row["Listing ASIN"] = grid_asin
        row["Title"] = title[:150]
        row["Product URL"] = f"{self.base}/dp/{child}"
        for column in ROW_VALUE_COLUMNS:
            row[column] = pricing.get(column, "")
        return row

    @staticmethod
    def _apply_details(row: dict[str, Any], details: dict[str, Any], source: str) -> None:
        avail_low = (details.get("Availability") or "").lower()
        is_unavail = "currently unavailable" in avail_low or "temporarily out of stock" in avail_low
        if details.get("Current Price"):
            for column in ROW_PRICE_COLUMNS + ROW_VALUE_COLUMNS:
                row[column] = details.get(column, "")
            row["Price Source"] = source
            row["Unavailable"] = "No"
        elif is_unavail:
            for column in ROW_PRICE_COLUMNS + ROW_VALUE_COLUMNS:
                row[column] = ""
            row["Price Source"] = ""
            row["Unavailable"] = "Yes"
        for column in ROW_DELIVERY_COLUMNS:
            if details.get(column):
                row[column] = details[column]
            elif is_unavail:
                row[column] = ""
        if details.get("Availability"):
            row["Availability"] = details["Availability"]

    @staticmethod
    def _json_variations(html: str) -> list[tuple[str, str, str]]:
        match = re.search(r'"dimensionValuesDisplayData"\s*:\s*(\{[^{}]*\})', html)
        if not match:
            return []
        try:
            data = json.loads(match.group(1))
        except ValueError:
            return []
        dims: list[str] = []
        dims_match = re.search(r'"dimensionsDisplay"\s*:\s*(\[[^\]]*\])', html)
        if dims_match:
            try:
                dims = [str(d) for d in json.loads(dims_match.group(1))]
            except ValueError:
                dims = []
        result: list[tuple[str, str, str]] = []
        for child, values in data.items():
            if not re.fullmatch(r"[A-Z0-9]{10}", str(child)):
                continue
            values = values if isinstance(values, list) else [values]
            for index, value in enumerate(values):
                label = dims[index] if index < len(dims) else f"Dimension {index + 1}"
                result.append((child, label, str(value)))
        return result

    def parse_pdp(self, soup: BeautifulSoup, html: str, grid_asin: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        details = self.page_details(soup, html, grid_asin)
        parent, current_asin = details["Parent ASIN"], details["ASIN"]
        title, brand = details["Title"], details["PDP Brand"]
        rows: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()

        def add(child: str, dimension: str, key: str, value: str, selected: bool,
                unavailable: bool, availability: str, swatch: dict[str, Any] | None) -> None:
            if (child, dimension) in seen:
                return
            seen.add((child, dimension))
            if child == current_asin:
                pricing, delivery, source = details, details, "Buy box"
                availability = availability or details.get("Availability", "")
                selected = True
            else:
                pricing = swatch or {}
                delivery = {}
                source = "Swatch" if pricing.get("Current Price") else ""
            rows.append(self._variation_row(
                parent=parent, child=child, dimension=dimension, dimension_key=key, value=value,
                selected=selected, unavailable=unavailable, availability=availability,
                pricing=pricing, delivery=delivery, source=source, brand=brand,
                grid_asin=grid_asin, title=title,
            ))

        for row in soup.select("div[id^='inline-twister-row-']"):
            dimension_key = row.get("id", "").replace("inline-twister-row-", "")
            heading = self.text(row.select_one("[id^='inline-twister-dim-title-']")).rstrip(":")
            dimension_label = heading.split(":")[0].strip() or dimension_key

            for item in row.select("li[data-asin]"):
                child_asin = (item.get("data-asin") or "").strip()
                if not child_asin:
                    continue
                image_node = item.select_one("img.swatch-image")
                variant_value = (
                    image_node.get("alt", "").strip() if image_node else ""
                ) or self.text(item.select_one("span.swatch-title-text-display"))
                availability = (
                    self.text(item.select_one("#twisterAvailability, span[id='twisterAvailability']"))
                    or self.text(item.select_one("span.default-slot-unavailable"))
                    or self.text(item.select_one("span.olpWrapper"))
                )
                add(
                    child_asin, dimension_label, dimension_key, variant_value,
                    item.get("data-initiallyselected") == "true",
                    item.get("data-initiallyunavailable") == "true",
                    availability, self.parse_swatch_pricing(item),
                )

        if not rows:
            for child, label, value in self._json_variations(html):
                add(child, label, self.normalize(label), value, child == current_asin, False, "", None)

        if not rows:
            for item in soup.select("#twister li[data-defaultasin]"):
                child = (item.get("data-defaultasin") or "").strip()
                if not child:
                    continue
                container = item.find_parent(id=re.compile(r"^variation_"))
                key = (container.get("id", "") if container else "").replace("variation_", "")
                label = (self.text(container.select_one("label.a-form-label")) if container else "").rstrip(":") or key
                image_node = item.select_one("img")
                value = (
                    (item.get("title") or "").replace("Click to select ", "").strip()
                    or (image_node.get("alt", "").strip() if image_node else "")
                    or self.text(item)
                )
                unavailable = "swatchUnavailable" in " ".join(item.get("class", []))
                add(child, label, key, value, "swatchSelect" in " ".join(item.get("class", [])), unavailable, "", None)

        if not rows:
            rows.append(self._variation_row(
                parent=parent, child=current_asin, dimension="None", dimension_key="", value="",
                selected=True, unavailable=False, availability=details.get("Availability", ""),
                pricing=details, delivery=details, source="Buy box", brand=brand,
                grid_asin=grid_asin, title=title,
            ))
        return rows, details

    def _wait_buybox(self) -> None:
        for selector, timeout in (
            ("#corePrice_feature_div, #corePriceDisplay_desktop_feature_div, #apex_desktop, #price, #outOfStock", 5),
            ("#deliveryBlockMessage, #mir-layout-DELIVERY_BLOCK, #availability, #outOfStock", 4),
            ("#twister-plus-inline-twister, #twister", 3),
        ):
            if self.is_cancelled():
                return
            try:
                self.sb.wait_for_element_present(selector, timeout=timeout)
            except Exception as exc:
                self._raise_if_dead(exc)

    def _fetch_children_batch(self, batch_asins: list[str]) -> dict[str, str]:
        """Fetch a small batch of child variation pages concurrently via in-browser fetch + DOMParser."""
        if not batch_asins or self.is_cancelled():
            return {}
        items = [{"asin": a, "url": f"{self.base}/dp/{a}?th=1&psc=1"} for a in batch_asins]
        body_js = f"""
            window.__varFetchDone = false;
            window.__varFetchData = {{}};
            var items = {json.dumps(items)};
            function extract(html, asin) {{
                if (!html || html.indexOf('captchacharacters') !== -1 || html.indexOf('validateCaptcha') !== -1) return '';
                var doc = new DOMParser().parseFromString(html, 'text/html');
                var availText = '';
                var twisterAvail = doc.querySelector('#twisterAvailability, span[id="twisterAvailability"]');
                if (twisterAvail) availText = twisterAvail.textContent.trim();
                doc.querySelectorAll('#twister-plus-inline-twister, #twister, [id^="inline-twister-"], .a-carousel-container, #sims-consolidated-1_feature_div, #sims-consolidated-2_feature_div, #sims-consolidated-3_feature_div, #sp_detail, #sp_detail2').forEach(function(e){{ e.remove(); }});
                var ids = ['ASIN', 'parentASIN', 'productTitle', 'title', 'bylineInfo', 'acrPopover', 'acrCustomerReviewText',
                           'corePriceDisplay_desktop_feature_div', 'corePrice_desktop', 'corePrice_feature_div',
                           'apex_desktop', 'apex_offerDisplay_desktop', 'buybox-see-all-buying-choices', 'buybox',
                           'olp_feature_div', 'aod-container', 'couponsInBuybox_feature_div', 'promoPriceBlockMessage_feature_div',
                           'vpcButton', 'couponBadge', 'applicable_promotion_list_sec', 'dealBadge_feature_div',
                           'mir-layout-DELIVERY_BLOCK', 'deliveryBlockMessage', 'deliveryMessageMirId', 'ddmDeliveryMessage',
                           'delivery-message', 'dynamicDeliveryMessage', 'globalStoreInfoBullets_feature_div',
                           'contextualIngressPtLabel_deliveryShortLine', 'glow-ingress-line2', 'availability', 'outOfStock',
                           'fulfillerInfoFeature_feature_div', 'merchant-trust-info-card', 'merchantInfoFeature_feature_div',
                           'sellerProfileTriggerId', 'merchant-info', 'ftCountdown', 'twister-plus-price-data-price',
                           'add-to-cart-button', 'buy-now-button', 'price', 'listPrice', 'priceblock_ourprice', 'priceblock_dealprice'];
                var out = [];
                ids.forEach(function(id) {{
                    var el = doc.getElementById(id);
                    if (el) out.push(el.outerHTML);
                }});
                doc.querySelectorAll('tr.po-brand, [tabular-attribute-name]').forEach(function(el) {{
                    out.push(el.outerHTML);
                }});
                if (availText) out.push('<div id="twister-avail-fallback">' + availText + '</div>');
                var pMatch = html.match(/"parentAsin"\\s*:\\s*"([A-Z0-9]{{10}})"/);
                if (pMatch) out.push('<!-- "parentAsin":"' + pMatch[1] + '" -->');
                return out.join('\\n');
            }}
            Promise.all(items.map(function(item) {{
                return fetch(item.url, {{credentials: 'include', headers: {{'Accept': 'text/html,application/xhtml+xml'}}}})
                    .then(function(r) {{ return r.ok ? r.text() : ''; }})
                    .then(function(html) {{ window.__varFetchData[item.asin] = extract(html, item.asin); }})
                    .catch(function() {{ window.__varFetchData[item.asin] = ''; }});
            }})).then(function() {{ window.__varFetchDone = true; }});
            return true;
        """
        try:
            self._eval_js(body_js)
            deadline = time.time() + 25.0
            while time.time() < deadline and not self.is_cancelled():
                self._hold_if_paused()
                if self._eval_js("return Boolean(window.__varFetchDone);"):
                    break
                time.sleep(0.15)
            data = self._eval_js("var d = window.__varFetchData || {}; window.__varFetchData = {}; return d;")
            return data if isinstance(data, dict) else {}
        except Exception as exc:
            self._raise_if_dead(exc)
            return {}

    def _deep_scan_children(self, rows: list[dict[str, Any]], parent_details: dict[str, Any], n: int, total: int) -> None:
        children: list[str] = []
        for row in rows:
            child = row["Child ASIN"]
            if child and child not in children and child != parent_details.get("ASIN"):
                children.append(child)
        if not children:
            return
        parent_asin = parent_details.get("Parent ASIN", "")
        listing_asin = parent_details.get("Listing ASIN", "")
        self.log(f"Deep mode: fetching {len(children)} variation(s) for parent {parent_asin}…")

        to_fetch = [c for c in children if c not in self.pdp_details]
        batch_size = 4
        for batch_start in range(0, len(to_fetch), batch_size):
            if self.is_cancelled():
                return
            batch = to_fetch[batch_start:batch_start + batch_size]
            done_count = min(batch_start + len(batch), len(to_fetch))
            self.progress(
                "Reading product pages",
                44 + 54 * ((n - 1) + done_count / max(len(children), 1)) / max(total, 1),
                f"Product {n}/{total} · variations {done_count}/{len(children)} ({batch[0]})",
            )
            fragments = self._fetch_children_batch(batch)
            for child in batch:
                if self.is_cancelled():
                    return
                frag = fragments.get(child) or ""
                details: dict[str, Any] | None = None
                if frag:
                    soup = BeautifulSoup(frag, "lxml")
                    details = self.page_details(soup, frag, child)
                    details["ASIN"] = child
                    details["Parent ASIN"] = parent_asin or details.get("Parent ASIN") or child
                    details["Listing ASIN"] = listing_asin
                    if not details.get("PDP Brand"):
                        details["PDP Brand"] = parent_details.get("PDP Brand", "")
                    if not details.get("Title"):
                        details["Title"] = parent_details.get("Title", "")
                else:
                    state = self.open_page(f"{self.base}/dp/{child}", wait_for=PDP_READY, attempts=2, label=f"variation {child}")
                    if state in ("ok", "missing"):
                        self._wait_buybox()
                        html = self.page_source()
                        details = self.page_details(BeautifulSoup(html, "lxml"), html, listing_asin)
                        details["ASIN"] = child
                        details["Parent ASIN"] = parent_asin or details.get("Parent ASIN") or child
                if details is not None:
                    self.pdp_details[child] = details
            self._sleep(random.uniform(0.15, 0.32) * self.profile["mult"])

        for child in children:
            details = self.pdp_details.get(child)
            if details is not None:
                for row in rows:
                    if row["Child ASIN"] == child:
                        self._apply_details(row, details, "Variation page")

    def _process_listing(self, product: dict[str, Any], n: int, total: int) -> bool:
        asin = product.get("ASIN", "")
        title = product.get("Title", "")
        url = product.get("Product URL") or f"{self.base}/dp/{asin}"
        state = self.open_page(url, wait_for=PDP_READY, timeout=12, label=f"product {asin}")
        if state == "cancelled":
            return False
        if state == "notfound":
            self.log(f"Product page for {asin} no longer exists; skipped.", "warning")
            return True
        if state == "failed":
            self.log(f"Could not load product page {asin} after {PAGE_LOAD_ATTEMPTS} attempts.", "error")
            return False

        self._wait_buybox()
        self.maybe_hover(("#productTitle", "#landingImage", "#imgTagWrapperId"))
        self.human_scroll(steps=random.randint(2, 4))
        html = self.page_source()
        rows, details = self.parse_pdp(BeautifulSoup(html, "lxml"), html, asin)
        if random.random() < 0.5:
            self.scroll_to_top()
        parent = rows[0]["Parent ASIN"]
        detected_brand = details["PDP Brand"]

        norm_detected = self.normalize(detected_brand)
        norm_brand = self.normalize(self.brand)
        strict_match = (norm_detected == norm_brand) or (bool(norm_detected) and norm_detected in norm_brand)
        if self.strict and not strict_match:
            self.log(
                f"Rejected {asin}: PDP brand '{detected_brand or 'not detected'}' "
                f"does not match '{self.brand}'.",
                "warning",
            )
            self.rejected.append({
                "ASIN": asin,
                "Title": title,
                "PDP Brand": detected_brand,
                "Current Price": details.get("Current Price", ""),
                "Product URL": url,
            })
            return True

        self.matched[asin] = detected_brand
        self.pdp_details[asin] = details
        if details.get("ASIN"):
            self.pdp_details[details["ASIN"]] = details
        if parent in self._done_parents:
            for existing_row in self.variation_rows:
                if existing_row.get("Child ASIN") in {asin, details.get("ASIN")}:
                    self._apply_details(existing_row, details, "Buy box")
            self.log(f"Parent ASIN {parent} was already captured; updated variation details for {asin}.")
            return True

        if self.deep_variations:
            self._deep_scan_children(rows, details, n, total)
        self.variation_rows.extend(rows)
        self._done_parents.add(parent)
        price_bits = " · ".join(p for p in (
            details.get("Current Price") and f"price {details['Current Price']}",
            details.get("MRP (MSRP)") and f"MRP {details['MRP (MSRP)']}",
            details.get("Discount %") and f"-{details['Discount %']}",
            details.get("Delivery Time") and f"delivery {details['Delivery Time']}",
        ) if p)
        self.log(
            f"Captured parent {parent}: {len({r['Child ASIN'] for r in rows})} child ASIN(s)"
            f"{' · ' + price_bits if price_bits else ''}.",
            "success",
        )
        return True

    def scrape_variations(self, products: list[dict[str, Any]]) -> list[dict[str, Any]]:
        targets = products[:self.max_pdp] if self.max_pdp else products
        total = len(targets)
        self._pdp_started = True
        consecutive_failures = 0

        for index in range(self._pdp_next_index, total):
            if self.is_cancelled():
                self.log("Cancellation requested; preserving the variation data collected so far.", "warning")
                break
            n = index + 1
            product = targets[index]
            asin = product.get("ASIN", "")
            if self._crash_counts.get(asin, 0) >= MAX_CRASHES_PER_PRODUCT:
                self.log(f"Skipping {asin}: the browser crashed on it {MAX_CRASHES_PER_PRODUCT} times.", "error")
                self._pdp_next_index = n
                continue

            self.log(f"Product {n}/{total}: {asin} — {product.get('Title', '')[:72]}")
            self.progress(
                "Reading product pages",
                44 + 54 * (n - 1) / max(total, 1),
                f"Opening product {n}/{total} ({asin})",
            )
            ok = False
            self._crash_counts[asin] = self._crash_counts.get(asin, 0) + 1
            rows_before = len(self.variation_rows)
            try:
                ok = self._process_listing(product, n, total)
            except BrowserCrashed:
                raise
            except Exception as exc:
                if not self._watchdog_reason():
                    self.log(f"Could not process {asin}: {self._short(exc)}", "error")
            if self._watchdog_reason():
                # Force-closed mid-product: drop the half-read rows and retry it in a new browser.
                del self.variation_rows[rows_before:]
                raise BrowserCrashed(self._watchdog_reason())
            self._crash_counts.pop(asin, None)
            self._pdp_next_index = n

            if self.is_cancelled():
                break
            consecutive_failures = 0 if ok else consecutive_failures + 1
            if consecutive_failures >= CONSECUTIVE_FAILURE_COOLDOWN:
                cool = random.uniform(30, 60) * self.profile["mult"]
                self.log(f"{consecutive_failures} product pages failed in a row; cooling down {cool:.0f}s…", "warning")
                self._sleep(cool)
                consecutive_failures = 0

            if n % CHECKPOINT_EVERY == 0 and self.variation_rows:
                self._save_checkpoint()
            self.progress(
                "Reading product pages",
                44 + 54 * n / max(total, 1),
                f"Processed {n}/{total} product pages",
            )
            self.maybe_take_break()

        return self.variation_rows

    # ----------------------------- ASIN LIST MODE ----------------------------
    def _asin_url(self, item: dict[str, str]) -> str:
        url = (item.get("URL") or "").strip()
        if url.lower().startswith("http"):
            def host(value: str) -> str:
                netloc = urlparse(value).netloc.lower()
                return netloc[4:] if netloc.startswith("www.") else netloc

            if host(url) == host(self.base):
                return url
            if not self._asin_host_warned:
                self._asin_host_warned = True
                self.log(
                    f"Some links point to another Amazon marketplace; they are opened on {self.platform} instead.",
                    "warning",
                )
        return f"{self.base}/dp/{item['ASIN']}"

    def _header_pincode(self) -> str:
        """Pincode from the header 'Deliver to' line, for pages without the buy-box link."""
        text = self._location_text() if self.sb is not None else ""
        match = re.search(r"\b(\d{6})\b", text or "")
        return match.group(1) if match else ASIN_NA

    def _current_url(self, fallback: str) -> str:
        try:
            return self.sb.get_current_url() or fallback
        except Exception:
            return fallback

    def _asin_row(
        self,
        item: dict[str, str],
        url: str,
        details: dict[str, Any] | None = None,
        status: str = "OK",
        error: str = "",
    ) -> dict[str, Any]:
        """One output row in the script's format. ``Status`` is internal and is not exported."""
        row: dict[str, Any] = {column: ASIN_NA for column in ASIN_COLUMNS}
        for column, value in (details or {}).items():
            if column in row and value not in (None, ""):
                row[column] = value
        row["ASIN"] = item.get("ASIN", "")
        row["Original_URL"] = item.get("URL") or url
        row["Scraped_At"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        row["Error"] = error
        row["Status"] = status
        return row

    def _asin_counts(self) -> tuple[int, int]:
        ok = sum(1 for row in self.asin_rows if row.get("Status") == "OK")
        return ok, len(self.asin_rows) - ok

    def _process_asin(self, item: dict[str, str], n: int, total: int) -> bool:
        asin = item["ASIN"]
        url = self._asin_url(item)
        state = self.open_page(url, wait_for=PDP_READY, timeout=12, label=f"product {asin}")
        if state == "cancelled":
            return False
        if state == "notfound":
            self.asin_rows.append(self._asin_row(item, url, status="Not found", error="Product page not found"))
            self.log(f"Product page for {asin} does not exist; recorded as Not found.", "warning")
            return True
        if state in ("failed", "missing"):
            message = f"Product page did not load after {PAGE_LOAD_ATTEMPTS} attempts"
            self.asin_rows.append(self._asin_row(item, url, status="Failed", error=message))
            self.log(f"Could not load product page {asin} after {PAGE_LOAD_ATTEMPTS} attempts.", "error")
            return False

        self._wait_buybox()
        self.maybe_hover(("#productTitle", "#landingImage", "#imgTagWrapperId"))
        self.human_scroll(steps=random.randint(1, 3))
        html = self.page_source()
        details: dict[str, Any] = script_fields(BeautifulSoup(html, "lxml"))
        details["Current_URL"] = self._current_url(url)
        if details["Pincode"] == ASIN_NA:
            details["Pincode"] = self._header_pincode()
        status = "OK" if (details["Title"] != ASIN_NA or details["Price"] != ASIN_NA) else "No data"
        row = self._asin_row(item, url, details, status=status)
        bits = " · ".join(b for b in (
            details["Price"] != ASIN_NA and f"price {details['Price']}",
            details["Stock_Status"] != ASIN_NA and details["Stock_Status"],
            details["Delivery_Time"] != ASIN_NA and f"delivery {details['Delivery_Price']} {details['Delivery_Time']}",
            row["Pincode"] != ASIN_NA and f"pincode {row['Pincode']}",
        ) if b)
        if status == "OK":
            self.log(f"Captured {asin}{': ' + bits if bits else ''}", "success")
        else:
            self.log(f"No product data found on the page for {asin}.", "warning")
        self.asin_rows.append(row)  # after logging, so a logging error can't add a duplicate Failed row
        return True

    def scrape_asin_list(self) -> None:
        total = len(self.asin_items)
        consecutive_failures = 0

        for index in range(self._asin_next_index, total):
            if self.is_cancelled():
                self.log("Cancellation requested; preserving the ASIN data collected so far.", "warning")
                break
            n = index + 1
            item = self.asin_items[index]
            asin = item["ASIN"]
            if self._crash_counts.get(asin, 0) >= MAX_CRASHES_PER_PRODUCT:
                self.log(f"Skipping {asin}: the browser crashed on it {MAX_CRASHES_PER_PRODUCT} times.", "error")
                self.asin_rows.append(self._asin_row(
                    item, self._asin_url(item), status="Failed", error="Browser crashed on this page",
                ))
                self._asin_next_index = n
                continue

            ok_count, bad_count = self._asin_counts()
            self.log(f"Product {n}/{total}: {asin}")
            self.progress(
                "Reading product pages",
                6 + 92 * (n - 1) / max(total, 1),
                f"Opening product {n}/{total} ({asin})",
                products=ok_count, variations=0, rejected=bad_count,
            )
            ok = False
            self._crash_counts[asin] = self._crash_counts.get(asin, 0) + 1
            rows_before = len(self.asin_rows)
            try:
                ok = self._process_asin(item, n, total)
            except BrowserCrashed:
                raise
            except Exception as exc:
                if not self._watchdog_reason():
                    self.log(f"Could not process {asin}: {self._short(exc)}", "error")
                    self.asin_rows.append(self._asin_row(
                        item, self._asin_url(item), status="Failed", error=self._short(exc),
                    ))
            if self._watchdog_reason():
                # The browser was force-closed mid-product: drop whatever was half-read and
                # retry this product in a new browser.
                del self.asin_rows[rows_before:]
                raise BrowserCrashed(self._watchdog_reason())
            self._crash_counts.pop(asin, None)
            self._asin_next_index = n

            if self.is_cancelled():
                break
            consecutive_failures = 0 if ok else consecutive_failures + 1
            if consecutive_failures >= CONSECUTIVE_FAILURE_COOLDOWN:
                cool = random.uniform(30, 60) * self.profile["mult"]
                self.log(f"{consecutive_failures} product pages failed in a row; cooling down {cool:.0f}s…", "warning")
                self._sleep(cool)
                consecutive_failures = 0

            if n % CHECKPOINT_EVERY == 0 and self.asin_rows:
                self._asin_xlsx(f"{ASIN_OUTPUT_PREFIX}_checkpoint")
            ok_count, bad_count = self._asin_counts()
            self.progress(
                "Reading product pages",
                6 + 92 * n / max(total, 1),
                f"Processed {n}/{total} product pages",
                products=ok_count, variations=0, rejected=bad_count,
            )
            self.maybe_take_break()

    def _asin_xlsx(self, prefix: str) -> str:
        """Write the ASIN rows like the script's pandas ``to_excel``: one plain "Sheet1",
        bold bordered header, the script's columns only."""
        if not self.asin_rows:
            return ""
        path = os.path.join(self.outdir, f"{prefix}_{self.timestamp}.xlsx")
        wb = Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        ws.append(ASIN_COLUMNS)
        header_border = Border(*(Side(style="thin"),) * 4)
        for cell in ws[1]:
            cell.font = Font(bold=True)
            cell.border = header_border
            cell.alignment = Alignment(horizontal="center", vertical="top")
        for row in self.asin_rows:
            ws.append([self._excel_value(row.get(column, ASIN_NA)) for column in ASIN_COLUMNS])
        tmp_path = path + ".tmp"
        try:
            wb.save(tmp_path)
            try:
                os.replace(tmp_path, path)
            except PermissionError:
                alt = path[:-5] + f"_{datetime.now().strftime('%H%M%S')}.xlsx"
                os.replace(tmp_path, alt)
                self.log(f"'{os.path.basename(path)}' is open or locked; saved as {os.path.basename(alt)} instead.", "warning")
                path = alt
        except Exception as exc:
            self.log(f"Could not save Excel file {path}: {exc}", "error")
            return ""
        finally:
            wb.close()
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
        self.log(f"Excel saved: {path}", "success")
        return path

    def _export_asin_results(self, status: str) -> str:
        if not self.asin_rows:
            self.log("No ASIN rows were captured; skipping Excel export.", "warning")
            return ""
        prefix = ASIN_OUTPUT_PREFIX if status == "complete" else f"{ASIN_OUTPUT_PREFIX}_partial"
        path = self._asin_xlsx(prefix)
        if not path:
            return ""
        ok_count, bad_count = self._asin_counts()
        self.output_files.append({
            "keyword": f"{ASIN_MODE_LABEL} ({len(self.asin_items)} ASINs)",
            "file": path,
            "products": ok_count,
            "variations": 0,
            "rejected": bad_count,
            "status": status,
        })
        self.products_file = path
        self.variations_file = path
        self._asin_exported = True
        return path

    @staticmethod
    def parent_child_sheet(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        dimensions: list[str] = []
        for row in rows:
            dim = row.get("Dimension")
            if dim and dim != "None" and dim not in dimensions:
                dimensions.append(dim)

        carry = [
            "MRP (MSRP)", "Current Price", "Discount %", "Discounted Price", "Coupon",
            "Availability", "Delivery Time", "Delivery Charge", "Price Source",
        ]
        merged: dict[tuple[str, str], dict[str, Any]] = {}
        for row in rows:
            key = (row["Parent ASIN"], row["Child ASIN"])
            entry = merged.get(key)
            if entry is None:
                entry = {"Parent ASIN": key[0], "Child ASIN": key[1]}
                for dim in dimensions:
                    entry[dim] = ""
                for column in carry:
                    entry[column] = ""
                entry["Product URL"] = row.get("Product URL", "")
                merged[key] = entry
            if row.get("Dimension") != "None" and row.get("Variant Value"):
                entry[row["Dimension"]] = row["Variant Value"]
            for column in carry:
                entry[column] = entry[column] or row.get(column, "")
        return list(merged.values())

    # ------------------------------- EXPORT ----------------------------------
    def _save_checkpoint(self) -> None:
        self._xlsx({
            "Variations - checkpoint": self.variation_rows,
            "Pricing & Delivery": list(self.pdp_details.values()),
        }, "Variations_checkpoint", keyword=self.brand)

    def _enriched_products(self) -> list[dict[str, Any]]:
        enriched: list[dict[str, Any]] = []
        for product in self.products:
            row = dict(product)
            details = self.pdp_details.get(product.get("ASIN", ""))
            if details:
                row["PDP Brand"] = details.get("PDP Brand", "")
                if not row.get("Price") and details.get("Current Price"):
                    row["Price"] = details.get("Current Price", "")
                if not row.get("MRP") and details.get("MRP (MSRP)"):
                    row["MRP"] = details.get("MRP (MSRP)", "")
                if not row.get("Discount % (search)") and details.get("Discount %"):
                    row["Discount % (search)"] = details.get("Discount %", "")
                if not row.get("Delivery (search)"):
                    row["Delivery (search)"] = (
                        details.get("Delivery Message") or details.get("Delivery Time") or ""
                    )[:160]
                for column in ROW_PRICE_COLUMNS[1:]:
                    row[column] = details.get(column, "")
                row["Availability (PDP)"] = details.get("Availability", "")
                for column in ROW_DELIVERY_COLUMNS:
                    row[column] = details.get(column, "")
                row["PDP Rating"] = details.get("Rating", "")
                row["PDP Reviews"] = details.get("Review Count", "")
                for column in ROW_VALUE_COLUMNS:
                    row[column] = details.get(column, "")
            elif product.get("ASIN") in self.matched:
                row["PDP Brand"] = self.matched[product["ASIN"]]
            enriched.append(row)
        return enriched

    # ------------------------------- EXPORT ----------------------------------
    def _combined_variation_sheet(self) -> list[dict[str, Any]]:
        """Flatten variation rows into one row per Child ASIN.

        ``Variation Options`` combines all dimension values for that child
        (e.g. ``Color: Black | Size: XL``).  Across a parent, this naturally
        shows which combinations actually exist — e.g. Black will have rows
        for S/M/L/XL, White only for L/XL — because only real children get rows.
        """
        merged: dict[tuple[str, str], dict[str, Any]] = {}
        order: list[tuple[str, str]] = []

        for row in self.variation_rows:
            parent = (row.get("Parent ASIN") or "").strip()
            child  = (row.get("Child ASIN")  or "").strip()
            if not parent or not child:
                continue
            key = (parent, child)
            entry = merged.get(key)
            if entry is None:
                entry = {
                    "Parent ASIN": parent,
                    "Child ASIN": child,
                    "Brand": "",
                    "Variation Options": [],   # list[(dimension, value)]
                    "Price": "",
                    "Delivery Time": "",
                    "Availability": "",
                }
                merged[key] = entry
                order.append(key)

            dim = (row.get("Dimension") or "").strip()
            val = (row.get("Variant Value") or "").strip()
            if dim and dim != "None" and val:
                pair = (dim, val)
                if pair not in entry["Variation Options"]:
                    entry["Variation Options"].append(pair)

            if not entry["Brand"] and row.get("PDP Brand"):
                entry["Brand"] = row["PDP Brand"]
            if not entry["Price"] and row.get("Current Price"):
                entry["Price"] = row["Current Price"]
            if not entry["Delivery Time"] and row.get("Delivery Time"):
                entry["Delivery Time"] = row["Delivery Time"]
            if not entry["Availability"] and row.get("Availability"):
                entry["Availability"] = row["Availability"]

        result: list[dict[str, Any]] = []
        for key in order:
            entry = merged[key]
            entry["Variation Options"] = " | ".join(f"{d}: {v}" for d, v in entry["Variation Options"])
            result.append({
                "Parent ASIN": entry["Parent ASIN"],
                "Child ASIN": entry["Child ASIN"],
                "Brand": entry["Brand"],
                "Variation Options": entry["Variation Options"],
                "Price": entry["Price"],
                "Delivery Time": entry["Delivery Time"],
                "Availability": entry["Availability"],
            })
        return result

    def _export_keyword_results(self, keyword: str, status: str) -> str:
        partial = status != "complete"
        rows = self._combined_variation_sheet()

        # If PDP stage never ran (e.g. cancelled after search), fall back to grid data
        if not rows and self.products:
            self.log(
                f"No variation rows captured for '{keyword}'; falling back to search-grid data "
                "(Parent ASIN = Child ASIN = search ASIN).",
                "warning",
            )
            for product in self.products:
                asin = product.get("ASIN", "")
                if not asin:
                    continue
                rows.append({
                    "Parent ASIN": asin,
                    "Child ASIN": asin,
                    "Brand": product.get("Brand", ""),
                    "Variation Options": "",
                    "Price": product.get("Price", ""),
                    "Delivery Time": product.get("Delivery (search)", ""),
                    "Availability": "",
                })

        if not rows:
            self.log(f"No rows were produced for '{keyword}'; skipping Excel export.", "warning")
            return ""

        prefix = "Variations_partial" if partial else "Variations"
        return self._xlsx({"Variations": rows}, prefix, keyword=keyword)

    def _export_results(self, status: str) -> None:
        """Export results for the active keyword."""
        if self._current_brand_idx < len(self.brands):
            kw = self.brands[self._current_brand_idx]
            out = self._export_keyword_results(kw, status)
            if out:
                self.output_files.append({
                    "keyword": kw,
                    "file": out,
                    "products": len(self.products),
                    "variations": len(self.variation_rows),
                    "rejected": len(self.rejected),
                    "status": status,
                })
                self.products_file = out
                self.variations_file = out

    def _reset_for_next_keyword(self) -> None:
        """Reset temporary state for the next keyword in the queue."""
        self.matched = {}
        self.rejected = []
        self.products = []
        self.variation_rows = []
        self.pdp_details = {}
        self._grid_seen = set()
        self._grid_next_page = 1
        self._grid_done = False
        self._pdp_started = False
        self._pdp_next_index = 0
        self._done_parents = set()
        self._crash_counts = {}
        self.timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # --------------------------------- MAIN ----------------------------------
    def _session_body(self, pages: int) -> None:
        if not self.zip_verified and self.zip:
            if self.browser_restarts == 0:
                self.progress("Setting location", 2, "Opening Amazon and setting delivery location")
            self.log("Step 1 — Setting delivery location")
            self.set_zip()
            if self.is_cancelled():
                return
        elif not self.zip and self._current_brand_idx == 0:
            self.log("No ZIP/pincode supplied; using Amazon's default delivery location.")

        if self.asin_mode:
            total_asins = len(self.asin_items)
            resume = f", resuming at #{self._asin_next_index + 1}" if self._asin_next_index else ""
            self.log(f"Step 2 — Reading {total_asins} product page(s){resume}")
            self.scrape_asin_list()
            if self.is_cancelled():
                return
            out = self._export_asin_results("complete")
            if out:
                self.log(f"Completed ASIN list: Output file saved -> {out}", "success")
            self._finished = True
            return

        total_kws = len(self.brands)

        while self._current_brand_idx < total_kws and not self.is_cancelled():
            kw_idx = self._current_brand_idx
            kw = self.brands[kw_idx]
            self.brand = kw

            self.log("=" * 62)
            self.log(f"Processing keyword {kw_idx + 1}/{total_kws}: '{kw}'")
            self.log("=" * 62)

            kw_prefix = f"Keyword {kw_idx + 1}/{total_kws} ('{kw}')"
            kw_weight = 100.0 / max(total_kws, 1)
            kw_base_pct = kw_idx * kw_weight

            def kw_progress(stage: str, sub_pct: float, msg: str) -> None:
                tot_p = self.all_completed_products + len(self.products)
                tot_v = self.all_completed_variations + len(self.variation_rows)
                tot_r = self.all_completed_rejected + len(self.rejected)
                overall = kw_base_pct + (sub_pct / 100.0) * kw_weight
                display_stage = f"[{kw_idx + 1}/{total_kws}] {stage}"
                display_msg = f"[{kw}] {msg}" if total_kws > 1 else msg
                self.progress(display_stage, overall, display_msg, products=tot_p, variations=tot_v, rejected=tot_r)

            # Step A: Collect search grid cards
            if not self._grid_done:
                resume = f" (resuming at page {self._grid_next_page})" if self._grid_next_page > 1 else ""
                self.log(f"{kw_prefix} — Collecting search results{resume}")
                kw_progress("Searching products", 4, f"Starting search for '{kw}'")
                self.scrape_grid(pages)

            if self.is_cancelled():
                return

            # Step B: Read product detail pages & variations
            if self.products:
                total = min(len(self.products), self.max_pdp) if self.max_pdp else len(self.products)
                resume = f", resuming at #{self._pdp_next_index + 1}" if self._pdp_next_index else ""
                self.log(f"{kw_prefix} — Reading product pages ({total} product(s){resume})")
                self.scrape_variations(self.products)
            else:
                self.log(f"No products found for '{kw}'; moving to export/next keyword.", "warning")

            if self.is_cancelled():
                return

            # Step C: Export Excel for this keyword immediately
            kw_status = "complete" if self.products else "no_products"
            kw_file = self._export_keyword_results(kw, kw_status)
            self.output_files.append({
                "keyword": kw,
                "file": kw_file,
                "products": len(self.products),
                "variations": len(self.variation_rows),
                "rejected": len(self.rejected),
                "status": kw_status,
            })
            if kw_file:
                self.log(f"Completed '{kw}': Output file saved -> {kw_file}", "success")
                self.products_file = kw_file
                self.variations_file = kw_file

            # Accumulate totals
            self.all_completed_products += len(self.products)
            self.all_completed_variations += len(self.variation_rows)
            self.all_completed_rejected += len(self.rejected)

            # Advance to next keyword
            self._current_brand_idx += 1
            self._reset_for_next_keyword()

            if self._current_brand_idx < total_kws and not self.is_cancelled():
                cooldown = random.uniform(3.0, 6.0) * self.profile["mult"]
                self.log(f"Pausing {cooldown:.1f}s before next keyword…")
                self._sleep(cooldown)

        if not self.is_cancelled():
            self._finished = True

    def _run_session(self, pages: int) -> None:
        # Each session is a new incognito browser with no cookies, so the delivery location
        # must be set again; otherwise a restarted run captures Amazon's default pincode.
        self.zip_verified = False
        watchdog = _BrowserWatchdog(self)
        self._watchdog = watchdog
        watchdog.start()
        context = None
        entered = False
        error: BaseException | None = None
        try:
            context = SB(
                uc=True,
                incognito=True,
                locale="en",
                headless=self.headless,
                window_size="1400,900",
            )
            self.sb = context.__enter__()
            entered = True
            self._session_body(pages)
        except BaseException as exc:  # includes asyncio.CancelledError from the watchdog
            error = exc
        finally:
            watchdog.stop()
            self._watchdog = None
            if entered:
                # After a watchdog trip the browser is already killed; its shutdown only waits
                # on a dead connection, so don't hold the restart (or Stop) for the full timeout.
                timeout = TRIPPED_CLOSE_TIMEOUT if watchdog.reason else self.session_close_timeout
                self._close_session(context, timeout)
            self.sb = None

        if watchdog.reason:
            if self._finished:
                return
            raise BrowserCrashed(watchdog.reason) from error
        if error is None or isinstance(error, BrowserCrashed):
            if error is None or self._finished:
                return
            raise error
        if isinstance(error, Exception):
            if self._is_dead(error) and not self._finished:
                raise BrowserCrashed(self._short(error)) from error
            if self._finished:
                return
        raise error

    def run(self, pages: int) -> dict[str, Any]:
        self.log("=" * 62)
        self.log(f"Amazon Brand & Variation Scraper {APP_VERSION} | {self.platform}")
        if self.asin_mode:
            self.log(f"ASIN list: {len(self.asin_items)} item(s) | ZIP: {self.zip or 'default'}")
            self.log(f"Pacing: {self.pacing}")
        else:
            self.log(f"Keywords ({len(self.brands)}): {', '.join(self.brands)} | ZIP: {self.zip or 'default'} | Pages/keyword: {pages}")
            self.log(f"Grid brand filter: {'ON' if self.filter_by_brand else 'OFF'} | Strict PDP check: {'ON' if self.strict else 'OFF'}")
            self.log(f"Pacing: {self.pacing} | Deep variation pages: {'ON' if self.deep_variations else 'OFF'}")
        self.log("=" * 62)

        fatal = ""
        # MAX_BROWSER_RESTARTS limits crashes in a row with no progress in between, so a long
        # run that hits a few unrelated hangs keeps going, while a browser that keeps dying stops.
        restarts_in_a_row = 0
        marker_at_last_crash = None
        try:
            while not self.is_cancelled():
                try:
                    self._run_session(pages)
                    break
                except BrowserCrashed as exc:
                    if self.is_cancelled():
                        break
                    self.browser_restarts += 1
                    marker = self._progress_marker()
                    restarts_in_a_row = 1 if marker != marker_at_last_crash else restarts_in_a_row + 1
                    marker_at_last_crash = marker
                    if restarts_in_a_row > MAX_BROWSER_RESTARTS:
                        fatal = (
                            f"Browser crashed {restarts_in_a_row} times in a row without progress; "
                            f"giving up. Last error: {exc}"
                        )
                        self.log(fatal, "error")
                        break
                    self.log(
                        f"Browser session lost ({exc}). Restarting browser "
                        f"{restarts_in_a_row}/{MAX_BROWSER_RESTARTS} and resuming…",
                        "warning",
                    )
                    self.progress("Restarting browser", self._last_pct, "Restarting the browser and resuming where it stopped…")
                    self._sleep(random.uniform(*self.restart_delay))
        except Exception as exc:
            fatal = self._short(exc, 400)
            self.log(f"Unexpected engine error: {exc}", "error")
            self.log(traceback.format_exc(), "error")

        if self.asin_mode and self.asin_rows and not self._asin_exported and (self.is_cancelled() or fatal):
            self._export_asin_results("cancelled" if self.is_cancelled() else "error")

        if self.is_cancelled():
            status = "cancelled"
            # If current keyword has unsaved data, export partial
            if self.products and self._current_brand_idx < len(self.brands):
                cur_kw = self.brands[self._current_brand_idx]
                partial_file = self._export_keyword_results(cur_kw, "cancelled")
                if partial_file:
                    self.output_files.append({
                        "keyword": cur_kw,
                        "file": partial_file,
                        "products": len(self.products),
                        "variations": len(self.variation_rows),
                        "rejected": len(self.rejected),
                        "status": "cancelled",
                    })
                    self.products_file = partial_file
                    self.variations_file = partial_file
        elif fatal:
            status = "error"
        elif self.asin_mode and not self.asin_rows:
            status = "no_products"
            self.log("No ASIN pages were captured.", "error")
        elif not self.asin_mode and not self.output_files and not self.products:
            status = "no_products"
            self.log("No products were collected for any search keywords.", "error")
        else:
            status = "complete"

        total_prods = self.all_completed_products + len(self.products)
        total_vars = self.all_completed_variations + len(self.variation_rows)
        total_rejs = self.all_completed_rejected + len(self.rejected)
        asin_ok, asin_bad = self._asin_counts()
        if self.asin_mode:
            total_prods, total_vars, total_rejs = asin_ok, 0, asin_bad

        self.progress(
            {"complete": "Complete", "cancelled": "Cancelled"}.get(status, "Finished"),
            100 if status == "complete" else self._last_pct,
            {
                "complete": (
                    f"All {len(self.asin_items)} ASIN(s) processed. {asin_ok} captured, {asin_bad} failed."
                    if self.asin_mode
                    else f"All {len(self.brands)} keyword(s) finished. {len(self.output_files)} workbook(s) created."
                ),
                "cancelled": "Run cancelled; partial files were saved where possible.",
            }.get(status, "Run finished."),
            products=total_prods,
            variations=total_vars,
            rejected=total_rejs,
        )
        return self.summary(status, fatal)

    def summary(self, status: str, error: str = "") -> dict[str, Any]:
        total_prods = self.all_completed_products + len(self.products)
        total_vars = self.all_completed_variations + len(self.variation_rows)
        total_rejs = self.all_completed_rejected + len(self.rejected)
        if self.asin_mode:
            total_prods, total_vars, total_rejs = (*self._asin_counts()[:1], 0, self._asin_counts()[1])
        last_file = self.output_files[-1]["file"] if self.output_files else (self.variations_file or self.products_file)
        return {
            "status": status,
            "keywords": list(self.brands),
            "output_files": list(self.output_files),
            "products": total_prods,
            "variations": total_vars,
            "rejected": total_rejs,
            "details": len(self.pdp_details),
            "browser_restarts": self.browser_restarts,
            "retries": self.retries,
            "zip_verified": self.zip_verified,
            "products_file": last_file,
            "variations_file": last_file,
            "outdir": self.outdir,
            "error": error,
            "mode": "asin" if self.asin_mode else "keyword",
            "asins": len(self.asin_items),
        }
