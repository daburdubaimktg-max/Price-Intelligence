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


class Comparisons(unittest.TestCase):
    """Own brands against competitors: what the comparison sheets say, and what they refuse to say."""

    PRODUCT_COLUMNS = ["Listing code", "Retailer", "Market", "Currency", "Brand", "Own / competitor", "Category", "Product", "Pack", "Barcode", "Product page", "Track", "Compare group"]

    def build(self, products, checks, retailers=None, brands=None, runs=None, problems=None, supplied=()):
        folder = Path(tempfile.mkdtemp())
        wb = Workbook()
        wb.remove(wb.active)
        sheet = wb.create_sheet("Retailers")
        sheet.append(["Retailer", "Market", "Currency", "UTC offset (hours)", "Collect", "Pause (seconds)", "In market comparisons"])
        for row in retailers or [["Shop A", "AE", "AED", 4, "No", 3]]:
            sheet.append(row)
        sheet = wb.create_sheet("Products")
        sheet.append(self.PRODUCT_COLUMNS)
        for row in products:
            sheet.append(row + [""] * (len(self.PRODUCT_COLUMNS) - len(row)))
        if brands is not None:
            sheet = wb.create_sheet("Brands")
            sheet.append(["Category", "Brand", "Own / competitor", "Note"])
            for row in brands:
                sheet.append(row)
        wb.save(folder / pc.WATCHLIST_FILE)
        by_code = {row[0]: row for row in products}
        history = []
        for code, price, regular in checks:
            discount = round((regular - price) / regular * 100, 1) if regular and regular > price else None
            history.append({"Retailer": by_code[code][1], "Market": by_code[code][2], "Listing code": code, "Observed at": "2026-12-02T08:00:00Z", "Local date": "2026-12-02",
                            "Local time": "12:00", "Current price": price, "Regular price": regular, "Discount %": discount, "Currency": by_code[code][3],
                            "On offer": "Yes" if discount else "No", "Promo description": "", "Availability": "In stock",
                            "Collected by": "Data provider (example)" if code in supplied else pc.COLLECTED_BY, "Run ID": "run-test"})
        pc.append_history(folder / pc.HISTORY_FILE, history)
        pc.append_csv(folder / pc.RUNS_FILE, pc.RUN_COLUMNS, runs or [])
        pc.append_csv(folder / pc.PROBLEMS_FILE, pc.PROBLEM_COLUMNS, problems or [])
        pc.build_workbook(folder)
        return load_workbook(folder / pc.WORKBOOK_FILE)

    @staticmethod
    def table(wb, sheet):
        """The lines of a sheet as dictionaries; a comparison sheet carries its note on line 1 and its header on line 2."""
        values = list(wb[sheet].iter_rows(values_only=True))
        top = 1 if len([v for v in values[0] if v is not None]) == 1 and len(values) > 1 else 0
        return [dict(zip(values[top], row)) for row in values[top + 1:]]

    def product(self, code, brand, side, pack, group="Hair oil", retailer="Shop A", market="AE", currency="AED", compare=""):
        return [code, retailer, market, currency, brand, side, group, f"{brand} {group} {pack}", pack, "", f"https://shop.example/p/{code}", "Yes", compare]

    def test_pack_sizes_and_unit_prices(self):
        self.assertEqual([pc.pack_amount(p) for p in ["2 x 500 ml", "150 g", "1 Litre", "400 ml + 200 ml", "1.5 kg", "6 x 10 g", "300ML"]],
                         [(1000.0, "ml"), (150.0, "g"), (1000.0, "ml"), (600.0, "ml"), (1500.0, "g"), (60.0, "g"), (300.0, "ml")])
        self.assertEqual([pc.pack_amount(p) for p in ["1 pkt", "", None, "400 ml + 50 g"]], [None, None, None, None], "no volume or weight, or two different units, is not guessed")
        self.assertEqual(pc.unit_price(16.0, "200 ml"), (8.0, "per 100 ml"))
        self.assertEqual(pc.unit_price(12.0, "2 x 150 g"), (4.0, "per 100 g"))
        self.assertEqual(pc.unit_price(41.7, "1 pkt"), (41.7, "per pack"), "a colour kit is compared by its own price")
        self.assertIsNone(pc.unit_price(None, "200 ml"))
        self.assertEqual([pc.pack_label(p) for p in ["300ML", "2x300 ml", "1 Litre", "1 pkt", "400 ml + 200 ml"]], ["300 ml", "2 x 300 ml", "1000 ml", "1 pkt", "400 ml + 200 ml"])

    def test_own_brands_are_set_beside_competitors_per_group_and_brand(self):
        wb = self.build(
            [self.product("O1", "Ours", "Own", "200 ml"), self.product("O2", "Ours", "Own", "400 ml"), self.product("O3", "Ours", "Own", "100 ml"),
             self.product("C1", "Rival", "Competitor", "300 ml"), self.product("C2", "Other", "Competitor", "100 ml"), self.product("C3", "Rival", "Competitor", "300 ml"),
             self.product("C4", "Other", "Competitor", "500 ml"), self.product("C5", "Rival", "Competitor", "200 ml")],
            [("O1", 16.0, 20.0), ("O2", 24.0, None), ("O3", 7.0, None), ("C1", 30.0, 40.0), ("C2", 12.0, None), ("C4", 55.0, None), ("C5", 22.0, None)],  # C3 was never read: it counts nowhere
        )
        self.assertEqual(wb.sheetnames[:5], ["Read me", "Charts", "Own vs competitors", "Group by brand", "By brand and retailer"])
        self.assertNotIn("Head to head", wb.sheetnames, "no match-up is named in the list")
        (row,) = self.table(wb, "Own vs competitors")
        self.assertEqual((row["Market"], row["Product group"], row["Own listings"], row["Competitor listings"], row["Currency"], row["Unit"]), ("AE", "Hair oil", 3, 4, "AED", "per 100 ml"))
        self.assertEqual((row["Own on offer %"], row["Competitors on offer %"], row["Own average discount %"], row["Competitors average discount %"]), (33.3, 25, 20, 25))
        # own: 8.00, 6.00 and 7.00 per 100 ml → 7.00; competitors: 10.00, 12.00, 11.00 and 11.00 → 11.00
        self.assertEqual((row["Own median unit price"], row["Competitors median unit price"], row["Own unit price vs competitors %"]), (7, 11, -36.4))
        brands = {r["Brand"]: r for r in self.table(wb, "Group by brand")}
        self.assertEqual(list(brands), ["All own brands", "Ours", "All competitors", "Other", "Rival"])
        self.assertEqual((brands["Rival"]["Listings with a price"], brands["Rival"]["Median unit price"], brands["Rival"]["Median unit price vs own brands %"]), (2, 10.5, 50))
        self.assertEqual((brands["Ours"]["Lowest unit price"], brands["Ours"]["Highest unit price"], brands["Ours"]["Median unit price vs own brands %"]), (6, 8, None))
        self.assertIn("Not a like-for-like comparison", wb["Own vs competitors"]["A1"].value)
        sizes = {r["Pack"]: r for r in self.table(wb, "Group by pack size")}
        self.assertEqual(list(sizes), ["100 ml", "200 ml", "300 ml", "400 ml", "500 ml"])
        self.assertEqual((sizes["300 ml"]["Own listings"], sizes["300 ml"]["Competitor listings"], sizes["300 ml"]["Competitor median price"], sizes["300 ml"]["Both sides sell this pack"]), (0, 1, 30, "No"))
        self.assertEqual((sizes["200 ml"]["Own median price"], sizes["200 ml"]["Competitor median price"], sizes["200 ml"]["Own median price vs competitor %"]), (16, 22, -27.3))
        self.assertEqual(len(wb["Charts"]._charts), 2)

    def test_one_or_two_listings_are_not_a_range(self):
        wb = self.build(
            [self.product("O1", "Ours", "Own", "200 ml"), self.product("O2", "Ours", "Own", "400 ml"), self.product("C1", "Rival", "Competitor", "300 ml"),
             self.product("C2", "Rival", "Competitor", "100 ml"), self.product("C3", "Rival", "Competitor", "100 ml")],
            [("O1", 16.0, None), ("O2", 24.0, None), ("C1", 30.0, None), ("C2", 12.0, None), ("C3", 11.0, None)],
        )
        (row,) = self.table(wb, "Own vs competitors")
        self.assertEqual((row["Own median unit price"], row["Competitors median unit price"], row["Own listings with that unit"], row["Competitor listings with that unit"]), (7, 11, 2, 3),
                         "both medians are shown with what they rest on")
        self.assertIsNone(row["Own unit price vs competitors %"], "two own listings: no gap is drawn from them")
        self.assertIn(f"fewer than {pc.MIN_FOR_GAP} listings", wb["Own vs competitors"]["A1"].value)

    def test_a_line_kept_apart_stays_out_of_the_market_wide_sheets(self):
        own = [self.product(f"O{i}", "Ours", "Own", "100 ml") for i in range(3)]
        rival = [self.product(f"C{i}", "Rival", "Competitor", "100 ml") for i in range(3)]
        resold = [self.product(f"R{i}", brand, side, "100 ml", retailer="Shop A (resellers)") for i, (brand, side) in enumerate([("Ours", "Own")] * 3 + [("Rival", "Competitor")] * 3)]
        wb = self.build(
            own + rival + resold,
            [(p[0], 10.0, None) for p in own] + [(p[0], 20.0, None) for p in rival] + [(p[0], 90.0, None) for p in resold],
            retailers=[["Shop A", "AE", "AED", 4, "No", 3, "Yes"], ["Shop A (resellers)", "AE", "AED", 4, "No", 3, "No"]],
        )
        (row,) = self.table(wb, "Own vs competitors")
        self.assertEqual((row["Own listings"], row["Competitor listings"], row["Own median unit price"], row["Competitors median unit price"], row["Own unit price vs competitors %"]), (3, 3, 10, 20, -50),
                         "the resellers' prices decide nothing here")
        self.assertIn("Not counted here: Shop A (resellers)", wb["Own vs competitors"]["A1"].value)
        self.assertEqual({r["Brand"]: r["Listings with a price"] for r in self.table(wb, "Group by brand")}, {"All own brands": 3, "Ours": 3, "All competitors": 3, "Rival": 3})
        self.assertEqual({r["Brand"]: r["Listings with a price"] for r in self.table(wb, "Brand summary")}, {"Ours": 3, "Rival": 3})
        apart = [r for r in self.table(wb, "By brand and retailer") if r["Retailer"] == "Shop A (resellers)"]
        self.assertEqual({r["Brand"]: r["Median unit price"] for r in apart}, {"All own brands": 90, "Ours": 90, "All competitors": 90, "Rival": 90}, "the line keeps its own figures per retailer")
        self.assertEqual(sum(1 for r in self.table(wb, "Latest prices") if r["Retailer"] == "Shop A (resellers)"), 6, "and every one of its prices stays listed")

    def test_prices_in_two_currencies_never_meet_and_units_are_not_mixed(self):
        wb = self.build(
            [self.product("O1", "Ours", "Own", "200 ml"), self.product("C1", "Rival", "Competitor", "300 ml"),
             self.product("O2", "Ours", "Own", "200 ml", retailer="Shop B", currency="USD"), self.product("C2", "Rival", "Competitor", "300 ml", retailer="Shop B", currency="USD"),
             self.product("O3", "Ours", "Own", "250 ml", group="Hair gel"), self.product("C3", "Rival", "Competitor", "300 g", group="Hair gel"),
             self.product("O4", "Ours", "Own", "1 pkt", group="Colour kit"), self.product("C4", "Rival", "Competitor", "1 pkt", group="Colour kit")],
            [("O1", 16.0, None), ("C1", 30.0, None), ("O2", 4.0, None), ("C2", 9.0, None), ("O3", 10.0, None), ("C3", 15.0, None), ("O4", 30.0, None), ("C4", 40.0, None)],
            retailers=[["Shop A", "AE", "AED", 4, "No", 3], ["Shop B", "AE", "USD", 4, "No", 3]],
        )
        rows = {(r["Product group"], r["Currency"]): r for r in self.table(wb, "Own vs competitors")}
        self.assertEqual(set(rows), {("Hair oil", "AED"), ("Hair oil", "USD"), ("Hair gel", "AED"), ("Colour kit", "AED")}, "one market, two currencies: two lines")
        self.assertEqual((rows[("Hair oil", "AED")]["Own median unit price"], rows[("Hair oil", "USD")]["Own median unit price"]), (8, 2))
        gel = rows[("Hair gel", "AED")]
        self.assertEqual((gel["Unit"], gel["Own median unit price"], gel["Competitors median unit price"], gel["Own unit price vs competitors %"]), (pc.NO_SHARED_UNIT, None, None, None),
                         "millilitres on one side and grams on the other are not compared")
        kit = rows[("Colour kit", "AED")]
        self.assertEqual((kit["Unit"], kit["Own median unit price"], kit["Competitors median unit price"], kit["Own unit price vs competitors %"]), ("per pack", 30, 40, None),
                         "priced per pack; one kit on each side gives no gap")

    def test_named_match_ups_get_their_own_sheets(self):
        duel = "Ours Gold vs Rival Gold"
        wb = self.build(
            [self.product("O1", "Ours", "Own", "200ML", compare=duel), self.product("O2", "Ours", "Own", "300 ml", compare=duel), self.product("C1", "Rival", "Competitor", "200 ml", compare=duel),
             self.product("C2", "Rival", "Competitor", "500 ml", compare=duel), self.product("C3", "Rival", "Competitor", "200 ml")],
            [("O1", 16.0, 20.0), ("O2", 21.0, None), ("C1", 20.0, None), ("C2", 40.0, None), ("C3", 99.0, None)],
        )
        (row,) = self.table(wb, "Head to head")
        self.assertEqual((row["Head to head"], row["Retailer"], row["Own listings"], row["Competitor listings"]), (duel, "Shop A", 2, 2), "the product outside the match-up is not counted")
        self.assertEqual((row["Own median unit price"], row["Competitors median unit price"], row["Own unit price vs competitors %"]), (7.5, 9, -16.7))
        packs = {r["Pack"]: r for r in self.table(wb, "Head to head by pack")}
        self.assertEqual(list(packs), ["200 ml", "300 ml", "500 ml"], "smallest pack first; 200ML and 200 ml are one pack")
        self.assertEqual((packs["200 ml"]["Own median price"], packs["200 ml"]["Competitor median price"], packs["200 ml"]["Own median price vs competitor %"], packs["200 ml"]["Both sides sell this pack"]), (16, 20, -20, "Yes"))
        self.assertEqual((packs["300 ml"]["Competitor listings"], packs["300 ml"]["Own median price vs competitor %"], packs["300 ml"]["Both sides sell this pack"]), (0, None, "No"))
        products = self.table(wb, "Head to head products")
        self.assertEqual((len(products), products[0]["Product"], products[0]["Unit price"], products[0]["Unit"]), (4, "Ours Hair oil 200ML", 8, "per 100 ml"))
        self.assertEqual(len(wb["Charts"]._charts), 3)

    def test_prices_a_provider_supplied_are_not_counted_as_read_by_the_collector(self):
        wb = self.build([self.product("O1", "Ours", "Own", "200 ml"), self.product("C1", "Rival", "Competitor", "300 ml"), self.product("C2", "Rival", "Competitor", "300 ml")],
                        [("O1", 16.0, None), ("C1", 30.0, None), ("C2", 31.0, None)], supplied={"C1", "C2"})
        opening = wb["Read me"]["A2"].value
        self.assertIn("3 price checks — 1 read from the sites by this collector, 2 from other sources", opening)
        latest = {r["Listing code"]: r["Collected by"] for r in self.table(wb, "Latest prices")}
        self.assertEqual(latest, {"O1": pc.COLLECTED_BY, "C1": "Data provider (example)", "C2": "Data provider (example)"})

    def test_without_both_sides_there_is_no_comparison(self):
        wb = self.build([self.product("O1", "Ours", "Own", "200 ml"), self.product("X1", "Unmarked", "", "200 ml")], [("O1", 16.0, None), ("X1", 18.0, None)])
        self.assertEqual(wb.sheetnames, ["Read me", "Latest prices", "Price changes", "Brand summary", "Coverage", "Price history", "Run log", "Problems"])

    def test_coverage_names_brands_without_a_page_and_pages_without_a_price(self):
        wb = self.build(
            [self.product("O1", "Ours", "Own", "200 ml"), self.product("C1", "Rival", "Competitor", "300 ml"), self.product("C2", "Rival", "Competitor", "300 ml")],
            [("O1", 16.0, None), ("C1", 30.0, None)],
            brands=[["Hair oil", "Ours", "Own", ""], ["Hair oil", "Rival", "Competitor", ""], ["Hair oil", "Absent", "Competitor", "Not listed at Shop A."], ["Hair gel", "Ours", "Own", ""]],
        )
        rows = {(r["Category"], r["Brand"]): r for r in self.table(wb, "Coverage")}
        self.assertEqual(list(rows), [("Hair oil", "Ours"), ("Hair oil", "Rival"), ("Hair oil", "Absent"), ("Hair gel", "Ours")], "in the order of the Brands sheet, own brands first")
        self.assertEqual((rows[("Hair oil", "Rival")]["Product pages on the list"], rows[("Hair oil", "Rival")]["Prices read"], rows[("Hair oil", "Rival")]["Status"]), (2, 1, "Some pages not read"))
        self.assertEqual((rows[("Hair oil", "Absent")]["Product pages on the list"], rows[("Hair oil", "Absent")]["Prices read: Shop A"], rows[("Hair oil", "Absent")]["Status"], rows[("Hair oil", "Absent")]["Note"]),
                         (0, 0, "No product page on the list", "Not listed at Shop A."))
        self.assertEqual(rows[("Hair oil", "Ours")]["Status"], "Prices read")

    def test_problems_are_those_of_the_latest_run_at_each_retailer(self):
        run = lambda run_id, retailer: {"Run ID": run_id, "Started at": f"2026-12-0{run_id[-1]}T08:00:00Z", "Retailer": retailer, "Market": "AE"}
        problem = lambda run_id, retailer, code: {"Run ID": run_id, "Retailer": retailer, "Listing code": code, "What happened": "Page not found"}
        wb = self.build(
            [self.product("A1", "Ours", "Own", "200 ml"), self.product("B1", "Ours", "Own", "200 ml", retailer="Shop B")], [("A1", 16.0, None)],
            retailers=[["Shop A", "AE", "AED", 4, "No", 3], ["Shop B", "AE", "AED", 4, "No", 3]],
            runs=[run("run-1", "Shop A"), run("run-1", "Shop B"), run("run-2", "Shop A")],
            problems=[problem("run-1", "Shop A", "old"), problem("run-1", "Shop B", "B1"), problem("run-2", "Shop A", "A9")],
        )
        self.assertEqual(sorted(r["Listing code"] for r in self.table(wb, "Problems")), ["A9", "B1"], "Shop B was last visited in run 1, Shop A in run 2")


if __name__ == "__main__":
    unittest.main()
