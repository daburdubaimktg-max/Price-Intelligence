"""Tests of the Python price collector.  Run:  python -m unittest discover -s collector"""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook

import price_collector as pc


def product_page(extra: str = "", price: str = "24.95", availability: str = "https://schema.org/InStock") -> str:
    data = {
        "@context": "https://schema.org", "@type": "Product", "name": "Test Shampoo 600ml",
        "offers": {"@type": "Offer", "price": price, "priceCurrency": "AED", "availability": availability, "seller": {"@type": "Organization", "name": "Test Shop"}},
        "aggregateRating": {"ratingValue": "4.5", "reviewCount": "120"},
    }
    return f"<html><head><title>Test Shampoo</title><script type=\"application/ld+json\">{json.dumps(data)}</script></head><body><h1>Test Shampoo</h1>{extra}</body></html>"


class FakeResponse:
    def __init__(self, status_code=200, text=""):
        self.status_code = status_code
        self.text = text


class FakeSession:
    """Answers from a dictionary of address → response, and remembers what was asked for."""

    def __init__(self, pages):
        self.pages = pages
        self.asked = []
        self.headers = {}

    def get(self, url, **_):
        self.asked.append(url)
        return self.pages.get(url, FakeResponse(404, "not found"))


class Readers(unittest.TestCase):
    def test_structured_data_gives_price_currency_stock_rating_and_seller(self):
        reading = pc.read_page(product_page(), "https://shop.example/p/1")
        self.assertEqual((reading["current"], reading["currency"], reading["availability"]), (24.95, "AED", "In stock"))
        self.assertEqual((reading["rating"], reading["reviews"], reading["seller"], reading["regular"]), (4.5, 120, "Test Shop", None))

    def test_out_of_stock_and_unknown_availability_are_not_guessed(self):
        self.assertEqual(pc.read_page(product_page(availability="https://schema.org/OutOfStock"), "https://shop.example/p/1")["availability"], "Out of stock")
        self.assertEqual(pc.read_page(product_page(availability=""), "https://shop.example/p/1")["availability"], "Unknown")

    def test_meta_tags_are_the_fallback(self):
        page = '<html><head><meta property="product:price:amount" content="12.50"><meta property="product:price:currency" content="sar"></head><body></body></html>'
        reading = pc.read_page(page, "https://shop.example/p/1")
        self.assertEqual((reading["current"], reading["currency"]), (12.5, "SAR"))

    def test_a_page_without_a_price_gives_nothing(self):
        self.assertIsNone(pc.read_page("<html><body><p>No price here, only 3 words and 15 ml.</p></body></html>", "https://shop.example/p/1"))

    def test_nahdi_record_adds_regular_price_and_offer_wording_only_for_this_product_and_only_when_it_agrees(self):
        record = lambda regular, current, promo, pdp: (
            f'\\"price_net\\":1,\\"price\\":{regular},\\"price_after_discount_net\\":1,\\"price_after_discount\\":{current},\\"promo_badge\\":\\"{promo}\\",'
            f'\\"calculated_relative_url\\":\\"/x/pdp/{pdp}\\"'
        )
        url = "https://www.nahdionline.com/en-ae/test/pdp/100"
        page = product_page(f"<script>{record(40, 30, 'other product', 999)}{record(39.95, 24.95, 'Buy 3  For  29.99 AED', 100)}</script>")
        reading = pc.read_page(page, url)
        self.assertEqual((reading["current"], reading["regular"], reading["promo"]), (24.95, 39.95, "Buy 3 For 29.99 AED"))
        # a record that disagrees with the price being charged is ignored: the plain reading stands
        reading = pc.read_page(product_page(f"<script>{record(50, 45, 'x', 100)}</script>"), url)
        self.assertEqual((reading["current"], reading["regular"], reading["promo"]), (24.95, None, ""))
        # equal prices are not a discount
        self.assertIsNone(pc.read_page(product_page(f"<script>{record(24.95, 24.95, '', 100)}</script>"), url)["regular"])

    def test_lulu_record_adds_the_retail_price(self):
        record = '\\"price\\":\\"24.950\\",\\"in_stock\\":true,\\"currency_type\\":\\"aed\\",\\"retail_price\\":\\"31.500\\",\\"absolute_url\\":\\"/test/p/77/\\"'
        reading = pc.read_page(product_page(f"<script>{record}</script>"), "https://gcc.luluhypermarket.com/en-ae/test/p/77/")
        self.assertEqual((reading["current"], reading["regular"]), (24.95, 31.5))

    def test_check_pages_are_recognised_and_product_pages_are_not(self):
        self.assertTrue(pc.looks_like_verification("<html><head><title>Robot Check</title></head><body>Please verify</body></html>"))
        self.assertTrue(pc.looks_like_verification("<html><head><title>Shop</title></head><body><!-- To discuss automated access to our data contact us --><p>Continue shopping</p></body></html>"))
        self.assertFalse(pc.looks_like_verification(product_page("<p>" + "A long description of the product. " * 80 + "</p>")))

    def test_numbers_and_switches(self):
        self.assertEqual([pc.number(v) for v in ["12.50", "AED 1,234.50", 7, None, "n/a", ""]], [12.5, 1234.5, 7.0, None, None, None])
        self.assertEqual([pc.yes(v) for v in ["Yes", " y ", "TRUE", "No", "", None]], [True, True, True, False, False, False])


class Visits(unittest.TestCase):
    LISTING = {"url": "https://shop.example/p/1", "currency": "AED"}

    def visit(self, pages):
        session = FakeSession(pages)
        return session, pc.fetch_listing(session, pc.Robots(session), self.LISTING)

    def test_robots_is_read_first_and_a_ruled_out_page_is_never_requested(self):
        session, (reading, what, _detail, _delay, requested) = self.visit({"https://shop.example/robots.txt": FakeResponse(200, "User-agent: *\nDisallow: /p/\n")})
        self.assertEqual((reading, what, requested), (None, "Not allowed by the site's rules", False))
        self.assertEqual(session.asked, ["https://shop.example/robots.txt"])

    def test_unreadable_robots_closes_the_site_and_a_missing_one_opens_it(self):
        _, (reading, what, detail, _d, requested) = self.visit({"https://shop.example/robots.txt": FakeResponse(503, "")})
        self.assertEqual((reading, what, requested), (None, "Not allowed by the site's rules", False))
        self.assertIn("could not be read", detail)
        session, (reading, _w, _de, _d, requested) = self.visit({"https://shop.example/p/1": FakeResponse(200, product_page())})
        self.assertEqual((reading["current"], requested), (24.95, True))
        self.assertEqual(session.asked, ["https://shop.example/robots.txt", "https://shop.example/p/1"])

    def test_refusals_checks_and_other_currencies_store_nothing(self):
        allow = {"https://shop.example/robots.txt": FakeResponse(200, "User-agent: *\nCrawl-delay: 7\nAllow: /\n")}
        cases = [
            (FakeResponse(403, ""), "Refused by the site"),
            (FakeResponse(429, ""), "Site asked to slow down"),
            (FakeResponse(404, ""), "Page not found"),
            (FakeResponse(200, "<html><head><title>Are you a human?</title></head><body>captcha</body></html>"), "Verification page"),
            (FakeResponse(200, "<html><body>" + "words " * 600 + "</body></html>"), "No price on the page"),
            (FakeResponse(200, product_page().replace('"AED"', '"USD"')), "Other currency"),
        ]
        for response, expected in cases:
            _, (reading, what, _detail, delay, _req) = self.visit({**allow, "https://shop.example/p/1": response})
            self.assertEqual((reading, what, delay), (None, expected, 7.0), expected)


class WorkbookFromTheRecord(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        wb = Workbook()
        wb.remove(wb.active)
        retailers = wb.create_sheet("Retailers")
        retailers.append(["Retailer", "Market", "Currency", "UTC offset (hours)", "Collect", "Pause (seconds)"])
        retailers.append(["Shop A", "AE", "AED", 4, "No", 3])
        products = wb.create_sheet("Products")
        products.append(["Listing code", "Retailer", "Market", "Currency", "Brand", "Own / competitor", "Category", "Product", "Pack", "Barcode", "Product page", "Track"])
        products.append(["L1", "Shop A", "AE", "AED", "Own Brand", "Own", "Hair Oil", "Own Oil", "200 ml", "", "https://shop.example/p/1", "Yes"])
        products.append(["L2", "Shop A", "AE", "AED", "Rival", "Competitor", "Hair Oil", "Rival Oil", "300 ml", "", "https://shop.example/p/2", "Yes"])
        products.append(["L3", "Shop A", "AE", "AED", "Rival", "Competitor", "Hair Oil", "Never checked", "", "", "https://shop.example/p/3", "Yes"])
        wb.save(self.folder / pc.WATCHLIST_FILE)

        def check(code, day, price, regular=None, promo=""):
            discount = round((regular - price) / regular * 100, 1) if regular and regular > price else None
            return {"Retailer": "Shop A", "Market": "AE", "Listing code": code, "Observed at": f"2026-11-{day:02d}T08:00:00Z", "Local date": f"2026-11-{day:02d}", "Local time": "12:00",
                    "Current price": price, "Regular price": regular, "Discount %": discount, "Currency": "AED", "On offer": "Yes" if discount or promo else "No",
                    "Promo description": promo, "Availability": "In stock", "Collected by": pc.COLLECTED_BY, "Run ID": "run-test"}

        pc.append_history(self.folder / pc.HISTORY_FILE, [check("L1", 17, 20.0), check("L2", 17, 30.0, 40.0)])
        pc.append_history(self.folder / pc.HISTORY_FILE, [check("L1", 20, 20.0), check("L1", 23, 16.0, 20.0, "Save 20%"), check("L2", 23, 30.0, 40.0)])

    def rows(self, sheet):
        wb = load_workbook(self.folder / pc.WORKBOOK_FILE)
        values = list(wb[sheet].iter_rows(values_only=True))
        return [dict(zip(values[0], row)) for row in values[1:]]

    def test_the_record_is_only_added_to(self):
        lines = (self.folder / pc.HISTORY_FILE).read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(len(lines), 6, "one header and five checks, in the order they were made")
        self.assertEqual(lines[0].split(",")[:5], ["Retailer", "Market", "Listing code", "GTIN", "Observed at"])
        self.assertEqual([row["Current price"] for row in csv.DictReader(lines)], ["20.0", "30.0", "20.0", "16.0", "30.0"])

    def test_workbook_shows_latest_prices_changes_and_shares_without_inventing_anything(self):
        pc.build_workbook(self.folder)
        latest = {row["Listing code"]: row for row in self.rows("Latest prices")}
        self.assertEqual((latest["L1"]["Current price"], latest["L1"]["Regular price"], latest["L1"]["Discount %"], latest["L1"]["Price before the last change"], latest["L1"]["Change %"]), (16, 20, 20, 20, -20))
        self.assertEqual((latest["L1"]["Price checks"], latest["L1"]["Lowest seen"], latest["L1"]["Highest seen"]), (3, 16, 20))
        self.assertEqual((latest["L2"]["Price before the last change"], latest["L2"]["Change %"]), (None, None), "a price that never changed has no earlier price")
        self.assertEqual((latest["L3"]["Current price"], latest["L3"]["Collected by"]), (None, "Not checked yet"), "a listing that was never read has no price")
        changes = self.rows("Price changes")
        self.assertEqual([(c["Listing code"], c["Old price"], c["New price"], c["Change %"], c["Direction"]) for c in changes], [("L1", 20, 16, -20, "Down")])
        summary = {row["Brand"]: row for row in self.rows("Brand summary")}
        self.assertEqual((summary["Own Brand"]["Listings with a price"], summary["Own Brand"]["On offer"], summary["Own Brand"]["Share on offer %"], summary["Own Brand"]["Average discount %"]), (1, 1, 100, 20))
        self.assertEqual((summary["Rival"]["Listings with a price"], summary["Rival"]["Share on offer %"], summary["Rival"]["Average discount %"]), (1, 100, 25))
        self.assertEqual(len(self.rows("Price history")), 5)

    def test_nothing_is_visited_while_every_retailer_is_switched_off(self):
        self.assertIsNone(pc.collect(self.folder, [], None, None))
        self.assertFalse((self.folder / pc.RUNS_FILE).exists())


if __name__ == "__main__":
    unittest.main()
