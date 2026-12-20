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
    def test_asin_columns_match_original_script(self):
        self.assertEqual(scraper_engine.ASIN_COLUMNS, [
            "ASIN", "Original_URL", "Current_URL", "Title", "Price", "Stock_Status",
            "Delivery_Time", "Delivery_Price", "Pincode", "Scraped_At", "Error",
        ])


SAMPLE_PDP = """
<html><body>
<h1 id="title"><span id="productTitle">  Campus Men's  Running Shoe&nbsp;</span></h1>
<div data-csa-c-price-to-pay="599"></div>
<span class="apex-pricetopay-value"><span class="a-offscreen">₹1,299.00</span></span>
<div id="twister"><li data-asin="B0CHILD001"><span class="a-price"><span class="a-offscreen">₹999.00</span></span></li></div>
<span class="a-size-medium a-color-success primary-availability-message"> In stock </span>
<div id="mir-layout-DELIVERY_BLOCK-slot-PRIMARY_DELIVERY_MESSAGE_LARGE">
  <span data-csa-c-delivery-price="FREE" data-csa-c-delivery-time="Wednesday, 21 October">
    FREE delivery <span class="a-text-bold">Wednesday, 21 October</span>.</span>
</div>
<a id="contextualIngressPtLink" aria-label="Deliver to PANKAJ - Delhi 110094&zwnj;">
  <div id="contextualIngressPtLabel_deliveryShortLine"><span>Deliver to PANKAJ -&nbsp;</span><span>Delhi 110094&zwnj;</span></div>
</a>
</body></html>
"""


class TestScriptFields(unittest.TestCase):
    def soup(self, html):
        return scraper_engine.BeautifulSoup(html, "lxml")

    def test_full_page(self):
        fields = scraper_engine.script_fields(self.soup(SAMPLE_PDP))
        self.assertEqual(fields, {
            "Title": "Campus Men's Running Shoe",
            "Price": "599.00",
            "Stock_Status": "In stock",
            "Delivery_Time": "Wednesday, 21 October",
            "Delivery_Price": "FREE",
            "Pincode": "110094",
        })

    def test_price_fallbacks(self):
        apex = '<span class="apex-pricetopay-value"><span class="a-offscreen">₹1,299.00</span></span>'
        self.assertEqual(scraper_engine.script_price(self.soup(apex)), "1299.00")
        whole = ('<span class="a-price aok-align-center reinventPricePriceToPayMargin priceToPay">'
                 '<span class="a-price-whole">2,499<span class="a-price-decimal">.</span></span>'
                 '<span class="a-price-fraction">50</span></span>')
        self.assertEqual(scraper_engine.script_price(self.soup(whole)), "2499.50")

    def test_unavailable_and_missing(self):
        html = ('<span class="a-size-medium a-color-base primary-availability-message">'
                'Currently unavailable.</span>')
        fields = scraper_engine.script_fields(self.soup(html))
        self.assertEqual(fields["Stock_Status"], "Currently unavailable.")
        for key in ("Title", "Price", "Delivery_Time", "Delivery_Price", "Pincode"):
            self.assertEqual(fields[key], "N/A")

    def test_add_to_cart_means_in_stock(self):
        html = '<input id="add-to-cart-button" type="submit">'
        self.assertEqual(scraper_engine.script_stock_status(self.soup(html)), "In Stock")


class TestAsinWorkbook(unittest.TestCase):
    def test_workbook_has_only_script_columns(self):
        from openpyxl import load_workbook

        with tempfile.TemporaryDirectory() as tmp:
            scraper = scraper_engine.AmazonScraper(
                platform="Amazon.in", zip_code="110094", outdir=tmp,
                asin_items=[{"ASIN": "B0ABCDEF12", "URL": "https://www.amazon.in/dp/B0ABCDEF12"},
                            {"ASIN": "B0ABCDEF13", "URL": ""}],
            )
            item1, item2 = scraper.asin_items
            details = {"Title": "Shoe", "Price": "599.00", "Current_URL": "https://www.amazon.in/dp/B0ABCDEF12"}
            scraper.asin_rows.append(scraper._asin_row(item1, scraper._asin_url(item1), details))
            scraper.asin_rows.append(scraper._asin_row(
                item2, scraper._asin_url(item2), status="Failed", error="Product page did not load"))
            path = scraper._export_asin_results("complete")

            self.assertTrue(Path(path).name.startswith("amazon_scraped_data_"))
            wb = load_workbook(path)
            self.assertEqual(wb.sheetnames, ["Sheet1"])
            rows = list(wb["Sheet1"].iter_rows(values_only=True))
            wb.close()
            self.assertEqual(list(rows[0]), scraper_engine.ASIN_COLUMNS)
            first = dict(zip(rows[0], rows[1]))
            self.assertEqual(first["ASIN"], "B0ABCDEF12")
            self.assertEqual(first["Original_URL"], "https://www.amazon.in/dp/B0ABCDEF12")
            self.assertEqual(first["Price"], "599.00")
            self.assertEqual(first["Stock_Status"], "N/A")
            self.assertIsNone(first["Error"])  # empty, like the script
            second = dict(zip(rows[0], rows[2]))
            self.assertEqual(second["Original_URL"], "https://www.amazon.in/dp/B0ABCDEF13")
            self.assertEqual(second["Title"], "N/A")
            self.assertEqual(second["Error"], "Product page did not load")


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
