"""Offline tests for ASIN input parsing and ASIN-mode scraping (no browser, no network)."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scraper_engine  # noqa: E402


def _write_xlsx(path, rows):
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    wb.save(path)


def _write_csv(path, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        for row in rows:
            writer.writerow(row)


class TestExtractAsin(unittest.TestCase):
    def test_dp_url_with_title_slug_and_query(self):
        url = "https://www.amazon.in/Campus-Mens-Running-Shoe/dp/B0ABCDEF12/ref=sr_1_1?th=1"
        self.assertEqual(scraper_engine.extract_asin(url), "B0ABCDEF12")

    def test_gp_product_url(self):
        self.assertEqual(scraper_engine.extract_asin("https://www.amazon.in/gp/product/B0ABCDEF12"), "B0ABCDEF12")

    def test_asin_query_parameter(self):
        url = "https://www.amazon.in/s?k=shoe&asin=B0ABCDEF12"
        self.assertEqual(scraper_engine.extract_asin(url), "B0ABCDEF12")

    def test_other_path_shapes(self):
        for url in (
            "https://www.amazon.in/gp/aw/d/B0ABCDEF12",
            "https://www.amazon.in/product/B0ABCDEF12",
            "https://www.amazon.in/d/B0ABCDEF12",
        ):
            with self.subTest(url=url):
                self.assertEqual(scraper_engine.extract_asin(url), "B0ABCDEF12")

    def test_bare_lowercase_asin_is_uppercased(self):
        self.assertEqual(scraper_engine.extract_asin("b0abcdef12"), "B0ABCDEF12")

    def test_garbage_and_empty_values_return_empty_string(self):
        for value in ("hello world", "https://example.com/", "", None, "nan", 3.14):
            with self.subTest(value=value):
                self.assertEqual(scraper_engine.extract_asin(value), "")


class TestParseAsinInput(unittest.TestCase):
    def test_mixed_comma_newline_and_other_separators(self):
        raw = "B0ABCDEF12, B0ZZZZZZ99\nB0YYYYYYY1;B0XXXXXXX2\tB0WWWWWWW3"
        items = scraper_engine.parse_asin_input(raw)
        self.assertEqual([i["ASIN"] for i in items], ["B0ABCDEF12", "B0ZZZZZZ99", "B0YYYYYYY1", "B0XXXXXXX2", "B0WWWWWWW3"])
        for item in items:
            self.assertEqual(item["URL"], "")

    def test_url_token_is_kept_on_item(self):
        raw = "https://www.amazon.in/x/dp/B0ABCDEF12?th=1"
        self.assertEqual(
            scraper_engine.parse_asin_input(raw),
            [{"ASIN": "B0ABCDEF12", "URL": "https://www.amazon.in/x/dp/B0ABCDEF12?th=1"}],
        )

    def test_dedupe_keeps_first_occurrence(self):
        # First occurrence is a bare ASIN, so the later URL must not replace its empty URL.
        raw = "B0ABCDEF12\nb0abcdef12\nhttps://www.amazon.in/dp/B0ABCDEF12"
        self.assertEqual(scraper_engine.parse_asin_input(raw), [{"ASIN": "B0ABCDEF12", "URL": ""}])

    def test_invalid_tokens_are_skipped(self):
        self.assertEqual(
            scraper_engine.parse_asin_input("hello, B0ABCDEF12, 12345, ;;"),
            [{"ASIN": "B0ABCDEF12", "URL": ""}],
        )
        self.assertEqual(scraper_engine.parse_asin_input(""), [])


class TestLoadAsinFile(unittest.TestCase):
    def test_xlsx_asin_and_links_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "input.xlsx")
            _write_xlsx(path, [
                ["ASIN", "Links"],
                [None, "https://www.amazon.in/x/dp/B0AAAAAAA1"],  # link only
                ["B0BBBBBBB2", None],                              # ASIN only
                [None, None],                                      # empty row
                ["B0AAAAAAA1", None],                              # duplicate
            ])
            self.assertEqual(
                scraper_engine.load_asin_file(path),
                [
                    {"ASIN": "B0AAAAAAA1", "URL": "https://www.amazon.in/x/dp/B0AAAAAAA1"},
                    {"ASIN": "B0BBBBBBB2", "URL": ""},
                ],
            )

    def test_csv_url_header_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "input.csv")
            _write_csv(path, [
                ["url"],
                ["https://www.amazon.in/dp/B0CCCCCCC3"],
                [""],
                ["garbage"],
            ])
            self.assertEqual(
                scraper_engine.load_asin_file(path),
                [{"ASIN": "B0CCCCCCC3", "URL": "https://www.amazon.in/dp/B0CCCCCCC3"}],
            )

    def test_csv_case_insensitive_asin_header_with_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "input.csv")
            _write_csv(path, [
                ["Child ASIN", "Product Link"],
                ["B0FFFFFFF6", "https://www.amazon.in/dp/B0FFFFFFF6"],
            ])
            self.assertEqual(
                scraper_engine.load_asin_file(path),
                [{"ASIN": "B0FFFFFFF6", "URL": "https://www.amazon.in/dp/B0FFFFFFF6"}],
            )

    def test_headerless_xlsx_single_column_keeps_first_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "input.xlsx")
            _write_xlsx(path, [["B0DDDDDDD4"], ["B0EEEEEEE5"], ["B0DDDDDDD4"]])
            self.assertEqual(
                scraper_engine.load_asin_file(path),
                [{"ASIN": "B0DDDDDDD4", "URL": ""}, {"ASIN": "B0EEEEEEE5", "URL": ""}],
            )

    def test_unsupported_extension_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "input.txt")
            Path(path).write_text("B0ABCDEF12\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                scraper_engine.load_asin_file(path)


class TestAsinColumns(unittest.TestCase):
    def test_asin_columns_contents(self):
        columns = scraper_engine.ASIN_COLUMNS
        self.assertEqual(columns[0], "Input ASIN")
        for name in ("Pincode", "Status", "Error", "Input URL", "Title",
                     "Current Price", "Availability", "Delivery Time", "Delivery Charge"):
            with self.subTest(column=name):
                self.assertIn(name, columns)
        self.assertNotIn("Listing ASIN", columns)


class TestAsinMode(unittest.TestCase):
    def test_asin_items_enable_asin_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            scraper = scraper_engine.AmazonScraper(
                platform="Amazon.in",
                zip_code="110094",
                outdir=tmp,
                asin_items=[{"ASIN": "B0ABCDEF12", "URL": ""}],
            )
            self.assertTrue(scraper.asin_mode)
            self.assertEqual(scraper.brands, ["ASIN list"])

    def test_without_asin_items_asin_mode_is_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            scraper = scraper_engine.AmazonScraper(platform="Amazon.in", zip_code="110094", outdir=tmp)
            self.assertFalse(scraper.asin_mode)

    def test_asin_url_keeps_amazon_in_url_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            scraper = scraper_engine.AmazonScraper(
                platform="Amazon.in",
                zip_code="110094",
                outdir=tmp,
                asin_items=[{"ASIN": "B0ABCDEF12", "URL": ""}],
            )
            item = {"ASIN": "B0ABCDEF12", "URL": "https://www.amazon.in/x/dp/B0ABCDEF12?th=1"}
            self.assertEqual(scraper._asin_url(item), "https://www.amazon.in/x/dp/B0ABCDEF12?th=1")

    def test_asin_url_builds_canonical_url_when_empty_or_other_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            scraper = scraper_engine.AmazonScraper(
                platform="Amazon.in",
                zip_code="110094",
                outdir=tmp,
                asin_items=[{"ASIN": "B0ABCDEF12", "URL": ""}],
            )
            built = "https://www.amazon.in/dp/B0ABCDEF12"
            self.assertEqual(scraper._asin_url({"ASIN": "B0ABCDEF12", "URL": ""}), built)
            self.assertEqual(
                scraper._asin_url({"ASIN": "B0ABCDEF12", "URL": "https://www.amazon.com/dp/B0ABCDEF12"}),
                built,
            )


if __name__ == "__main__":
    unittest.main()
