#!/usr/bin/env python3
"""
Price collector: reads product pages at retailers and keeps a growing price history in Excel.

Files in the working folder
    products-to-track.xlsx   you edit it: which retailers to visit and which product pages to read
    price-history.csv        the record. One line per price check made by this collector, only ever added to
    tracker-history.csv      optional: prices the tracker app already held when the folder was set up (read only)
    price-tracker.xlsx       the workbook you open. Rebuilt from the two files above after every run
    collector-runs.csv       one line per run and retailer
    collector-problems.csv   one line per page that could not be read, and why

    python price_collector.py                 visit every retailer switched on, then rebuild the workbook
    python price_collector.py --retailer "Nahdi Online UAE" --limit 25
    python price_collector.py --rebuild       only rebuild the workbook from the record

Rules the collector keeps
    * It visits a retailer only if its "Collect" cell in products-to-track.xlsx says Yes.
    * It reads robots.txt of every site first and never requests a page that robots.txt rules out.
    * It identifies itself honestly, waits between pages, and stops visiting a site that refuses it.
    * It never tries to get past a verification page ("are you a human?").
    * A page that could not be read is written down as a problem. A price is never guessed or carried forward.
    * Earlier lines of the record are never changed or removed.

Needs Python 3.9 or newer and two packages:  pip install requests openpyxl
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import html as html_lib
import json
import os
import re
import statistics
import sys
import time
import urllib.robotparser
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

import requests
from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.chart import BarChart, Reference, Series
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

WATCHLIST_FILE = "products-to-track.xlsx"
HISTORY_FILE = "price-history.csv"
BASELINE_FILE = "tracker-history.csv"
WORKBOOK_FILE = "price-tracker.xlsx"
RUNS_FILE = "collector-runs.csv"
PROBLEMS_FILE = "collector-problems.csv"

USER_AGENT = "PriceIntelligenceOS/1.0 (price monitoring)"
MIN_PAUSE_SECONDS = 2.0
#: Refusals in a row after which a site is left alone for the rest of the run.
STOP_AFTER_REFUSALS = 3
EXCEL_MAX_ROWS = 1_000_000

# The first columns carry the names the tracker's own import understands, so the record can be loaded into it as is.
HISTORY_COLUMNS = [
    "Retailer", "Market", "Listing code", "GTIN", "Observed at", "Local date", "Local time", "Brand", "Own / competitor", "Category",
    "Product name", "Pack", "Current price", "Regular price", "Discount %", "Currency", "On offer", "Promo description", "Tags", "Tag text",
    "Availability", "Rating", "Reviews", "Seller", "Product URL", "Title on page", "Read from", "Collected by", "Confidence", "Note", "Run ID",
]
RUN_COLUMNS = ["Run ID", "Started at", "Finished at", "Retailer", "Market", "Pages planned", "Pages requested", "Prices stored", "Not read", "Stopped early", "Note"]
PROBLEM_COLUMNS = ["Run ID", "Checked at", "Retailer", "Market", "Listing code", "Brand", "Product name", "Product URL", "What happened", "Detail"]

COLLECTED_BY = "Python collector (read from the site)"


# ---------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------
def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso_utc(moment: dt.datetime) -> str:
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(text: str) -> dt.datetime:
    """Reads "2026-11-17T13:56:10.000Z" and "2026-11-17T13:56:10Z"."""
    clean = text.strip().replace("Z", "+00:00")
    moment = dt.datetime.fromisoformat(clean)
    return moment if moment.tzinfo else moment.replace(tzinfo=dt.timezone.utc)


def yes(value) -> bool:
    return str(value or "").strip().lower() in {"yes", "y", "true", "1", "x"}


def number(value) -> float | None:
    """A price or percentage written as 12.5, "12.50", "1,234.50" or "AED 12.50"; None when there is no usable number."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value == value else None
    text = str(value).strip()
    match = re.search(r"-?\d[\d,]*(?:\.\d+)?|-?\.\d+", text)
    if not match:
        return None
    try:
        return float(match.group(0).replace(",", ""))
    except ValueError:
        return None


PACK_UNITS = {
    "ml": ("ml", 1.0), "l": ("ml", 1000.0), "ltr": ("ml", 1000.0), "litre": ("ml", 1000.0), "litres": ("ml", 1000.0), "liter": ("ml", 1000.0), "liters": ("ml", 1000.0),
    "g": ("g", 1.0), "gm": ("g", 1.0), "gms": ("g", 1.0), "kg": ("g", 1000.0),
}
PACK_PART = re.compile(r"(?:(\d+)\s*[x×*]\s*)?(\d+(?:\.\d+)?)\s*(ml|ltr|litres?|liters?|l|kg|gms?|g)\b")


def pack_amount(pack) -> tuple[float, str] | None:
    """"2 x 500 ml" → (1000.0, "ml"), "150 g" → (150.0, "g"), "400 ml + 200 ml" → (600.0, "ml"). None when the pack states no volume or weight."""
    text = str(pack or "").lower().replace(",", ".")
    parts = [(int(count) if count else 1, float(amount), *PACK_UNITS[unit]) for count, amount, unit in PACK_PART.findall(text)]
    if not parts:
        return None
    unit = parts[0][2]
    if "+" in text:
        if any(part[2] != unit for part in parts):
            return None
        total = sum(count * amount * factor for count, amount, _, factor in parts)
    else:
        count, amount, _, factor = parts[0]
        total = count * amount * factor
    return (total, unit) if total > 0 else None


def pack_label(pack) -> str:
    """One spelling per pack size, so that "300ML" and "300 ml" count as the same pack."""
    text = str(pack or "").lower().replace(",", ".")
    parts = PACK_PART.findall(text)
    if len(parts) != 1 or "+" in text:
        return re.sub(r"\s+", " ", str(pack or "")).strip()
    count, amount, unit = parts[0]
    unit, factor = PACK_UNITS[unit]
    size = f"{float(amount) * factor:g} {unit}"
    return f"{int(count)} x {size}" if count and int(count) > 1 else size


def unit_price(price, pack) -> tuple[float, str] | None:
    """
    What a unit costs, with its basis: per 100 ml or per 100 g when the pack states a volume or weight,
    otherwise the price of the pack itself ("per pack"). None without a price.
    """
    if price is None:
        return None
    amount = pack_amount(pack)
    if amount is None:
        return round(price, 2), "per pack"
    return round(price / amount[0] * 100, 2), f"per 100 {amount[1]}"


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 2) if values else None


def append_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    """Adds lines to a record file; the header (and the mark Excel needs to read accents) is written once."""
    if not rows:
        return
    new = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="", encoding="utf-8-sig" if new else "utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        if new:
            writer.writeheader()
        for row in rows:
            writer.writerow({column: "" if row.get(column) is None else row.get(column) for column in columns})


def append_history(path: Path, rows: list[dict]) -> None:
    append_csv(path, HISTORY_COLUMNS, rows)


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


# ---------------------------------------------------------------------------------------------
# The product list
# ---------------------------------------------------------------------------------------------
def _table(ws) -> list[dict]:
    rows = ws.iter_rows(values_only=True)
    try:
        header = [str(cell).strip() if cell is not None else "" for cell in next(rows)]
    except StopIteration:
        return []
    out = []
    for values in rows:
        if values is None or all(v is None or str(v).strip() == "" for v in values):
            continue
        out.append({header[i]: values[i] for i in range(min(len(header), len(values))) if header[i]})
    return out


def _ownership(value) -> str:
    text = str(value or "").strip()
    return "Own" if text.lower().startswith("own") else "Competitor" if text.lower().startswith("comp") else text


def read_brand_list(path: Path) -> list[dict]:
    """
    The optional “Brands” sheet of the product list: the brands that are meant to be followed in each category,
    whether or not a product page was found for them. The workbook's Coverage sheet sets the prices read against it.
    """
    if not path.exists():
        return []
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        if "Brands" not in wb.sheetnames:
            return []
        out = []
        for row in _table(wb["Brands"]):
            brand = str(row.get("Brand") or "").strip()
            if brand:
                out.append({"category": str(row.get("Category") or "").strip(), "brand": brand, "ownership": _ownership(row.get("Own / competitor")),
                            "note": str(row.get("Note") or "").strip()})
        return out
    finally:
        wb.close()


def read_watchlist(path: Path) -> tuple[dict[str, dict], list[dict]]:
    if not path.exists():
        raise SystemExit(f"{path} is missing. It lists the retailers and product pages to read.")
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        if "Retailers" not in wb.sheetnames or "Products" not in wb.sheetnames:
            raise SystemExit(f"{path.name} must have a sheet called Retailers and one called Products.")
        retailers = {}
        for row in _table(wb["Retailers"]):
            name = str(row.get("Retailer") or "").strip()
            if not name:
                continue
            retailers[name] = {
                "name": name,
                "market": str(row.get("Market") or "").strip(),
                "currency": str(row.get("Currency") or "").strip().upper(),
                "offset": number(row.get("UTC offset (hours)")) or 0.0,
                "collect": yes(row.get("Collect")),
                "pause": max(MIN_PAUSE_SECONDS, number(row.get("Pause (seconds)")) or 3.0),
                # No keeps a line out of the market-wide comparisons (a marketplace's reseller offers); it keeps its own lines per retailer
                "in_market": yes(row.get("In market comparisons")) if row.get("In market comparisons") not in (None, "") else True,
            }
        products = []
        for row in _table(wb["Products"]):
            url = str(row.get("Product page") or "").strip()
            code = str(row.get("Listing code") or "").strip()
            retailer = str(row.get("Retailer") or "").strip()
            if not url or not code or not retailer:
                continue
            products.append(
                {
                    "code": code, "retailer": retailer, "market": str(row.get("Market") or "").strip(),
                    "currency": str(row.get("Currency") or "").strip().upper(), "brand": str(row.get("Brand") or "").strip(),
                    "ownership": _ownership(row.get("Own / competitor")), "category": str(row.get("Category") or "").strip(),
                    "product": str(row.get("Product") or "").strip(), "pack": str(row.get("Pack") or "").strip(),
                    "gtin": str(row.get("Barcode") or "").strip(), "url": url,
                    "compare": str(row.get("Compare group") or "").strip(),
                    "track": yes(row.get("Track")) if row.get("Track") not in (None, "") else True,
                }
            )
        return retailers, products
    finally:
        wb.close()


# ---------------------------------------------------------------------------------------------
# Reading a page
# ---------------------------------------------------------------------------------------------
AVAILABILITY_WORDS = [
    (("instock", "instoreonly", "onlineonly", "available"), "In stock"),
    (("limitedavailability", "lowstock", "limited"), "Limited stock"),
    (("outofstock", "soldout", "discontinued", "unavailable"), "Out of stock"),
]
VERIFICATION = re.compile(
    r"captcha|are you a (human|robot)|verify (that )?you('| a)re (a )?human|unusual traffic|access denied|request (was )?blocked|"
    r"cf-challenge|challenge-platform|px-captcha|robot check|pardon our interrup|attention required|automated access",
    re.I,
)


def availability_label(value) -> str:
    text = re.sub(r"[^a-z]", "", str(value or "").lower().rsplit("/", 1)[-1])
    for words, label in AVAILABILITY_WORDS:
        if any(word in text for word in words):
            return label
    return "Unknown"


def _json_ld_products(page: str) -> list[dict]:
    found = []
    for block in re.findall(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", page, flags=re.S | re.I):
        text = re.sub(r"^\s*<!--|-->\s*$", "", block.strip())
        try:
            data = json.loads(text)
        except ValueError:
            continue
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                kind = item.get("@type")
                kinds = kind if isinstance(kind, list) else [kind]
                if "Product" in kinds:
                    found.append(item)
                if isinstance(item.get("@graph"), list):
                    stack.extend(item["@graph"])
    return found


def read_structured_data(page: str) -> dict | None:
    """schema.org product data, which shops publish for search engines."""
    for product in _json_ld_products(page):
        offers = product.get("offers")
        offers = offers if isinstance(offers, list) else [offers]
        for offer in offers:
            if not isinstance(offer, dict):
                continue
            price = number(offer.get("price")) if offer.get("price") is not None else number(offer.get("lowPrice"))
            if price is None or price <= 0:
                continue
            rating = product.get("aggregateRating") if isinstance(product.get("aggregateRating"), dict) else {}
            seller = offer.get("seller") if isinstance(offer.get("seller"), dict) else {}
            return {
                "current": price, "regular": None, "currency": str(offer.get("priceCurrency") or "").upper() or None,
                "availability": availability_label(offer.get("availability")), "promo": "",
                "rating": number(rating.get("ratingValue")), "reviews": number(rating.get("reviewCount") or rating.get("ratingCount")),
                "seller": str(seller.get("name") or ""), "title": html_lib.unescape(str(product.get("name") or "")),
                "read_from": "structured data on the page",
            }
    return None


def read_meta_tags(page: str) -> dict | None:
    def meta(name: str) -> str | None:
        pattern = rf'<meta[^>]+(?:property|name|itemprop)=["\']{re.escape(name)}["\'][^>]*content=["\']([^"\']*)["\']|<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name|itemprop)=["\']{re.escape(name)}["\']'
        match = re.search(pattern, page, flags=re.I)
        return (match.group(1) or match.group(2)) if match else None

    price = number(meta("product:price:amount") or meta("og:price:amount") or meta("price"))
    if price is None or price <= 0:
        return None
    return {
        "current": price, "regular": None, "currency": (meta("product:price:currency") or meta("og:price:currency") or meta("priceCurrency") or "").upper() or None,
        "availability": availability_label(meta("product:availability") or meta("og:availability") or meta("availability")), "promo": "",
        "rating": None, "reviews": None, "seller": "", "title": html_lib.unescape(meta("og:title") or ""), "read_from": "price tags in the page header",
    }


NAHDI_RECORD = re.compile(
    r'"price":(?P<regular>\d+(?:\.\d+)?),"price_after_discount_net":\d+(?:\.\d+)?,"price_after_discount":(?P<current>\d+(?:\.\d+)?),"promo_badge":"(?P<promo>(?:[^"\\]|\\.)*)"'
)


def read_nahdi(page: str, url: str) -> dict | None:
    """
    Nahdi's product page carries the shop's own product record: the regular price, the price after discount and
    the offer wording. It is used only when it agrees with the structured data on the price being charged.
    """
    base = read_structured_data(page)
    if base is None:
        return None
    text = page.replace('\\"', '"')
    wanted = re.search(r"/pdp/(\d+)", url)
    for match in NAHDI_RECORD.finditer(text):
        after = text[match.end() : match.end() + 2500]
        record_id = re.search(r'"calculated_relative_url":"[^"]*/pdp/(\d+)"', after)
        if wanted and record_id and record_id.group(1) != wanted.group(1):
            continue
        current = float(match.group("current"))
        if abs(current - base["current"]) > 0.005:
            continue
        regular = float(match.group("regular"))
        promo = match.group("promo").encode("utf-8").decode("unicode_escape", errors="ignore") if "\\u" in match.group("promo") else match.group("promo")
        base["regular"] = regular if regular > current + 0.005 else None
        base["promo"] = re.sub(r"\s+", " ", html_lib.unescape(promo)).strip()
        base["read_from"] = "the shop's product record on the page"
        return base
    return base


LULU_RECORD = re.compile(
    r'"price":"(?P<current>\d+(?:\.\d+)?)","in_stock":(?:true|false),"currency_type":"[a-z]{3}","retail_price":"(?P<regular>\d+(?:\.\d+)?)"'
)


def read_lulu(page: str, url: str) -> dict | None:
    """Lulu's product page carries the shop's record with the selling price and the retail (regular) price."""
    base = read_structured_data(page)
    if base is None:
        return None
    text = page.replace('\\"', '"')
    wanted = re.search(r"/p/(\d+)", url)
    for match in LULU_RECORD.finditer(text):
        after = text[match.end() : match.end() + 600]
        record_id = re.search(r'"absolute_url":"[^"]*/p/(\d+)', after)
        if wanted and record_id and record_id.group(1) != wanted.group(1):
            continue
        current = float(match.group("current"))
        if abs(current - base["current"]) > 0.005:
            continue
        regular = float(match.group("regular"))
        base["regular"] = regular if regular > current + 0.005 else None
        base["read_from"] = "the shop's product record on the page"
        return base
    return base


SITE_READERS = [("nahdionline.com", read_nahdi), ("luluhypermarket.com", read_lulu)]


def read_page(page: str, url: str) -> dict | None:
    host = urlsplit(url).netloc.lower()
    for domain, reader in SITE_READERS:
        if host == domain or host.endswith("." + domain):
            found = reader(page, url)
            if found:
                return found
    return read_structured_data(page) or read_meta_tags(page)


def looks_like_verification(page: str) -> bool:
    title = re.search(r"<title[^>]*>(.*?)</title>", page, flags=re.S | re.I)
    if title and VERIFICATION.search(title.group(1)):
        return True
    visible = re.sub(r"<script.*?</script>|<style.*?</style>|<!--.*?-->|<[^>]+>", " ", page, flags=re.S | re.I)
    visible = re.sub(r"\s+", " ", visible).strip()
    # A check page is short. Its wording can sit in the text or in a comment of the page ("automated access to … data").
    return len(visible) < 1500 and bool(VERIFICATION.search(visible) or VERIFICATION.search(page))


class Robots:
    """robots.txt of each site, read once per run. A site whose robots.txt cannot be read is treated as closed."""

    def __init__(self, session: requests.Session):
        self.session = session
        self.cache: dict[str, tuple[urllib.robotparser.RobotFileParser | None, str | None]] = {}

    def check(self, url: str) -> tuple[bool, str, float]:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self.cache:
            self.cache[origin] = self._load(origin)
        rules, closed = self.cache[origin]
        if closed:
            return False, closed, 0.0
        if rules is None:
            return True, "", 0.0
        if not rules.can_fetch(USER_AGENT, url):
            return False, f"robots.txt of {parts.netloc} does not allow automated visits to this page; it was not requested.", 0.0
        delay = rules.crawl_delay(USER_AGENT)
        return True, "", float(delay) if delay else 0.0

    def _load(self, origin: str):
        try:
            response = self.session.get(f"{origin}/robots.txt", timeout=20, headers={"Accept": "text/plain,*/*"})
        except requests.RequestException as error:
            return None, f"robots.txt could not be read ({type(error).__name__}), so the site is treated as not permitting automated visits."
        if response.status_code in (404, 410):
            return None, None
        if response.status_code != 200:
            return None, f"robots.txt could not be read (HTTP {response.status_code}), so the site is treated as not permitting automated visits."
        rules = urllib.robotparser.RobotFileParser()
        rules.parse(response.text.splitlines())
        return rules, None


def fetch_listing(session: requests.Session, robots: Robots, listing: dict) -> tuple[dict | None, str, str, float, bool]:
    """Returns (reading, what happened, detail, pause the site asks for, whether a page was requested)."""
    allowed, reason, crawl_delay = robots.check(listing["url"])
    if not allowed:
        return None, "Not allowed by the site's rules", reason, 0.0, False
    try:
        response = session.get(listing["url"], timeout=30, headers={"Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5", "Accept-Language": "en"})
    except requests.RequestException as error:
        return None, "No answer from the site", f"The page could not be fetched ({type(error).__name__}).", crawl_delay, True
    status = response.status_code
    if status in (401, 403):
        return None, "Refused by the site", f"The site refused the visit (HTTP {status}).", crawl_delay, True
    if status == 429:
        return None, "Site asked to slow down", "The site is limiting requests (HTTP 429).", crawl_delay, True
    if status in (404, 410):
        return None, "Page not found", f"The product page no longer exists (HTTP {status}).", crawl_delay, True
    if status >= 400:
        return None, "Site error", f"The site answered with HTTP {status}.", crawl_delay, True
    page = response.text
    reading = read_page(page, listing["url"])
    if reading is None:
        if looks_like_verification(page):
            return None, "Verification page", "The site showed a verification page instead of the product. The collector does not try to get past it.", crawl_delay, True
        return None, "No price on the page", "The page opened but no price could be read from it (prices drawn by JavaScript are not in the page source).", crawl_delay, True
    if reading["currency"] and listing["currency"] and reading["currency"] != listing["currency"]:
        return None, "Other currency", f"The page states its price in {reading['currency']}, the list says {listing['currency']}. The price was not stored.", crawl_delay, True
    return reading, "", "", crawl_delay, True


# Refusals that mean "this site is not answering this computer": after a few in a row the site is left alone.
REFUSALS = {"Refused by the site", "Verification page", "No answer from the site", "Site error"}


def collect(folder: Path, only_retailers: list[str], limit: int | None, pause_override: float | None) -> str | None:
    retailers, products = read_watchlist(folder / WATCHLIST_FILE)
    wanted = {name.lower() for name in only_retailers}
    unknown = [name for name in only_retailers if name.lower() not in {r.lower() for r in retailers}]
    if unknown:
        raise SystemExit(f"Not in the Retailers sheet: {', '.join(unknown)}")
    switched_on = [r for r in retailers.values() if r["collect"] and (not wanted or r["name"].lower() in wanted)]
    if not switched_on:
        print("No retailer is switched on. Write Yes under “Collect” in the Retailers sheet of products-to-track.xlsx for the sites you may collect from.")
        return None

    run_id = utc_now().strftime("run-%Y%m%d-%H%M%S")
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    robots = Robots(session)
    print(f"{run_id}: {len(switched_on)} retailer(s)")

    for retailer in switched_on:
        listings = [p for p in products if p["retailer"] == retailer["name"] and p["track"]]
        if limit and len(listings) > limit:
            # A trial takes pages spread over the whole list, so every brand in it is represented.
            step = len(listings) / limit
            listings = [listings[int(i * step)] for i in range(limit)]
        started = utc_now()
        pause = max(MIN_PAUSE_SECONDS, pause_override) if pause_override else retailer["pause"]
        stored = requested = refusals_in_a_row = 0
        problems: list[dict] = []
        stopped = ""
        print(f"  {retailer['name']}: {len(listings)} page(s), {pause:g} s between pages")
        for index, listing in enumerate(listings):
            reading, what, detail, crawl_delay, was_requested = fetch_listing(session, robots, listing)
            checked = utc_now()
            requested += 1 if was_requested else 0
            if reading is not None:
                refusals_in_a_row = 0
                local = checked + dt.timedelta(hours=retailer["offset"])
                regular = reading["regular"]
                current = reading["current"]
                discount = round((regular - current) / regular * 100, 1) if regular and regular > current else None
                append_history(
                    folder / HISTORY_FILE,
                    [
                        {
                            "Retailer": retailer["name"], "Market": listing["market"] or retailer["market"], "Listing code": listing["code"], "GTIN": listing["gtin"],
                            "Observed at": iso_utc(checked), "Local date": local.strftime("%Y-%m-%d"), "Local time": local.strftime("%H:%M"),
                            "Brand": listing["brand"], "Own / competitor": listing["ownership"], "Category": listing["category"], "Product name": listing["product"],
                            "Pack": listing["pack"], "Current price": current, "Regular price": regular, "Discount %": discount,
                            "Currency": reading["currency"] or listing["currency"] or retailer["currency"],
                            "On offer": "Yes" if discount is not None or reading["promo"] else "No", "Promo description": reading["promo"],
                            "Tags": reading["promo"], "Tag text": reading["promo"], "Availability": reading["availability"],
                            "Rating": reading["rating"], "Reviews": int(reading["reviews"]) if reading["reviews"] is not None else None, "Seller": reading["seller"],
                            "Product URL": listing["url"], "Title on page": reading["title"], "Read from": reading["read_from"], "Collected by": COLLECTED_BY,
                            "Confidence": "High", "Note": f"Read from the retailer's product page by the Python collector ({reading['read_from']}).", "Run ID": run_id,
                        }
                    ],
                )
                stored += 1
            else:
                problems.append(
                    {
                        "Run ID": run_id, "Checked at": iso_utc(checked), "Retailer": retailer["name"], "Market": listing["market"] or retailer["market"],
                        "Listing code": listing["code"], "Brand": listing["brand"], "Product name": listing["product"], "Product URL": listing["url"],
                        "What happened": what, "Detail": detail,
                    }
                )
                refusals_in_a_row = refusals_in_a_row + 1 if what in REFUSALS else 0
                if what == "Site asked to slow down":
                    stopped = "The site asked to slow down (HTTP 429): it was left alone for the rest of this run."
                elif what == "Not allowed by the site's rules" and "could not be read" in detail:
                    stopped = detail
                elif refusals_in_a_row >= STOP_AFTER_REFUSALS:
                    stopped = f"{STOP_AFTER_REFUSALS} pages in a row were not answered ({what.lower()}): this site is not answering automated visits from this computer, so it was left alone."
                if stopped:
                    break
            if (index + 1) % 25 == 0:
                print(f"    {index + 1} of {len(listings)} — {stored} prices stored")
            if index + 1 < len(listings) and was_requested:
                time.sleep(max(pause, crawl_delay))

        append_csv(folder / PROBLEMS_FILE, PROBLEM_COLUMNS, problems)
        append_csv(
            folder / RUNS_FILE,
            RUN_COLUMNS,
            [
                {
                    "Run ID": run_id, "Started at": iso_utc(started), "Finished at": iso_utc(utc_now()), "Retailer": retailer["name"], "Market": retailer["market"],
                    "Pages planned": len(listings), "Pages requested": requested, "Prices stored": stored, "Not read": len(problems),
                    "Stopped early": "Yes" if stopped else "No", "Note": stopped or (problems[0]["Detail"] if problems and stored == 0 else ""),
                }
            ],
        )
        print(f"    {stored} prices stored, {len(problems)} pages not read" + (f". Stopped: {stopped}" if stopped else ""))
    return run_id


# ---------------------------------------------------------------------------------------------
# The workbook
# ---------------------------------------------------------------------------------------------
HEADER_FONT = Font(bold=True)
HEADER_FILL = PatternFill("solid", fgColor="E9E7E0")
PRICE = "0.00"
ONE_DECIMAL = "0.0"
DATE = "yyyy-mm-dd"


NOTE_FONT = Font(italic=True, color="5A5A5A")


def _sheet(wb: Workbook, title: str, headers: list[str], widths: list[int], rows: list[list], formats: dict[int, str] | None = None, note: str | None = None):
    """A sheet with a header line and a filter. With a note, the note is line 1 and the header line 2."""
    ws = wb.create_sheet(title)
    for i, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    top = 1
    if note:
        cell = WriteOnlyCell(ws, value=note)
        cell.font = NOTE_FONT
        ws.append([cell])
        top = 2
    ws.freeze_panes = f"A{top + 1}"
    head = []
    for text in headers:
        cell = WriteOnlyCell(ws, value=text)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        head.append(cell)
    ws.append(head)
    formats = formats or {}
    for row in rows:
        cells = []
        for i, value in enumerate(row):
            if i in formats and value not in (None, ""):
                cell = WriteOnlyCell(ws, value=value)
                cell.number_format = formats[i]
                cells.append(cell)
            else:
                cells.append(value)
        ws.append(cells)
    ws.auto_filter.ref = f"A{top}:{get_column_letter(len(headers))}{max(1, len(rows)) + top}"
    return ws


class _Tally:
    """Latest prices of a set of listings: how many are on offer, how deep, and what a unit costs."""

    def __init__(self):
        self.listings = self.offers = 0
        self.discounts: list[float] = []
        self.units: dict[str, list[float]] = defaultdict(list)
        self.retailers: set[str] = set()

    def add(self, product: dict, last: dict) -> None:
        price = number(last["Current price"])
        self.listings += 1
        self.retailers.add(product["retailer"])
        if last["On offer"] == "Yes":
            self.offers += 1
        discount = number(last["Discount %"])
        if discount is not None:
            self.discounts.append(discount)
        per_unit = unit_price(price, product["pack"])
        if per_unit:
            self.units[per_unit[1]].append(per_unit[0])

    @property
    def share(self) -> float | None:
        return round(self.offers / self.listings * 100, 1) if self.listings else None

    @property
    def discount(self) -> float | None:
        return round(sum(self.discounts) / len(self.discounts), 1) if self.discounts else None

    def basis(self) -> str:
        """The unit most of these listings are sold by ("per 100 ml")."""
        return max(self.units, key=lambda unit: (len(self.units[unit]), unit)) if self.units else ""

    def median(self, basis: str) -> float | None:
        return _median(self.units.get(basis, []))

    def count(self, basis: str) -> int:
        return len(self.units.get(basis, []))


NO_SHARED_UNIT = "no shared unit"
MIN_FOR_GAP = 3  # a gap between two group medians is shown when each side has at least this many listings with that unit


def _shared_basis(a: _Tally, b: _Tally) -> str:
    """
    The unit both sides can be compared by: the one that most listings on the smaller side are sold by.
    When one side is empty, the other side's own unit; when both have listings but none by the same unit
    (millilitres on one side, grams on the other), there is nothing to compare by.
    """
    bases = set(a.units) | set(b.units)
    if not bases:
        return ""
    if not a.units or not b.units:
        return (a if a.units else b).basis()
    best = max(bases, key=lambda unit: (min(a.count(unit), b.count(unit)), a.count(unit) + b.count(unit), unit))
    return best if min(a.count(best), b.count(best)) else NO_SHARED_UNIT


def _versus(own: float | None, other: float | None) -> float | None:
    """How far the own figure is above (+) or below (−) the other one, in %."""
    return round((own - other) / other * 100, 1) if own is not None and other else None


OWN_COLOUR, COMPETITOR_COLOUR = "2A78D6", "EB6834"


def _bar_chart(title: str, axis: str, height: float, width: float) -> BarChart:
    """A horizontal bar chart that reads top-down like the table it is drawn from."""
    bars = BarChart()
    bars.type = "bar"
    bars.style = 10
    bars.title = title
    bars.y_axis.title = axis
    bars.x_axis.delete = False
    bars.y_axis.delete = False
    bars.x_axis.scaling.orientation = "maxMin"  # first line of the table at the top
    bars.x_axis.tickLblPos = "low"  # labels stay at the edge when bars go below zero
    bars.y_axis.crosses = "max"
    bars.gapWidth = 60
    bars.height = height
    bars.width = width
    return bars


def _not_counted(apart, compared: list[tuple[dict, dict]]) -> str:
    """A sentence for the notes of the market-wide sheets: which retailer lines they leave out."""
    names = sorted(set(apart) & {product["retailer"] for product, _ in compared})
    return f" Not counted here: {', '.join(names)} (lines kept apart in the product list; they have their own lines in “By brand and retailer”)." if names else ""


NOT_LIKE_FOR_LIKE = (
    "Not a like-for-like comparison: a group holds different products, variants and pack sizes. Unit prices (per 100 ml, per 100 g or per pack) "
    "make them comparable, they do not make them the same product. Each line stays within one market and one currency."
)


def _comparison_sheets(wb: Workbook, charts, compared: list[tuple[dict, dict]], checked: str, apart: frozenset = frozenset()) -> None:
    """
    Own brands against competitors, from the latest price of every listing: per product group, per brand, per
    retailer, and for the match-ups named in the “Compare group” column of the product list.
    A key always carries the currency, so prices in two currencies never meet in one figure.
    Retailer lines named in `apart` stay out of the market-wide sheets and keep their lines in the per-retailer ones.
    """
    pooled = [(product, last) for product, last in compared if product["retailer"] not in apart]
    not_counted = _not_counted(apart, compared)

    def pairs(key_of, only=None, selection=None) -> dict[tuple, tuple[_Tally, _Tally]]:
        out: dict[tuple, tuple[_Tally, _Tally]] = {}
        for product, last in (compared if selection is None else selection):
            if only and not only(product):
                continue
            key = (*key_of(product), last["Currency"])
            own, competitors = out.setdefault(key, (_Tally(), _Tally()))
            (own if product["ownership"] == "Own" else competitors).add(product, last)
        return out

    def side_by_side(title: str, labels: list[str], widths: list[int], key_of, only=None, note: str = NOT_LIKE_FOR_LIKE, selection=None, least: int = 1):
        """`least`: how many listings with the shared unit each side needs before a gap between the two medians is shown."""
        rows = []
        for key, (own, competitors) in sorted(pairs(key_of, only, selection).items()):
            basis = _shared_basis(own, competitors)
            own_unit, competitor_unit = own.median(basis), competitors.median(basis)  # both None without a shared unit
            enough = min(own.count(basis), competitors.count(basis)) >= least
            rows.append(
                [*key[:-1], own.listings, competitors.listings, own.share, competitors.share, own.discount, competitors.discount, own_unit, competitor_unit,
                 _versus(own_unit, competitor_unit) if enough else None, basis, key[-1], own.count(basis), competitors.count(basis)]
            )
        n = len(labels)
        sheet = _sheet(
            wb, title,
            [*labels, "Own listings", "Competitor listings", "Own on offer %", "Competitors on offer %", "Own average discount %", "Competitors average discount %",
             "Own median unit price", "Competitors median unit price", "Own unit price vs competitors %", "Unit", "Currency", "Own listings with that unit",
             "Competitor listings with that unit"],
            [*widths, 9, 11, 10, 12, 11, 13, 11, 13, 13, 12, 9, 11, 13], rows,
            {n + 2: ONE_DECIMAL, n + 3: ONE_DECIMAL, n + 4: ONE_DECIMAL, n + 5: ONE_DECIMAL, n + 6: PRICE, n + 7: PRICE, n + 8: ONE_DECIMAL},
            note=f"{note} Latest price of every listing, checked {checked}.",
        )
        return sheet, rows, n

    def by_brand(title: str, with_retailer: bool) -> None:
        tallies: dict[tuple, _Tally] = defaultdict(_Tally)
        for product, last in (compared if with_retailer else pooled):
            scope = (product["market"], product["retailer"]) if with_retailer else (product["market"],)
            group = (*scope, product["category"] or "(no category)", last["Currency"])
            for brand in (product["brand"] or "(no brand)", "All own brands" if product["ownership"] == "Own" else "All competitors"):
                tallies[(*group, product["ownership"], brand)].add(product, last)
        rows = []
        for key in sorted(tallies, key=lambda k: (*k[:-2], k[-2] != "Own", not k[-1].startswith("All "), -tallies[k].listings, k[-1])):
            tally = tallies[key]
            *group, ownership, brand = key
            basis = tally.basis()
            units = tally.units.get(basis, [])
            own = tallies.get((*group, "Own", "All own brands"))
            against = _versus(tally.median(basis), own.median(basis)) if ownership != "Own" and own else None
            rows.append(
                [*group[:-1], brand, ownership, tally.listings, *([] if with_retailer else [len(tally.retailers)]), tally.offers, tally.share, tally.discount,
                 min(units) if units else None, _median(units), max(units) if units else None, against, basis, group[-1], len(units)]
            )
        lead = ["Market", "Retailer", "Product group"] if with_retailer else ["Market", "Product group"]
        n = len(lead) + (3 if with_retailer else 4)  # columns before "On offer"
        _sheet(
            wb, title,
            [*lead, "Brand", "Own / competitor", "Listings with a price", *([] if with_retailer else ["Retailers"]), "On offer", "Share on offer %", "Average discount %",
             "Lowest unit price", "Median unit price", "Highest unit price", "Median unit price vs own brands %", "Unit", "Currency", "Listings with that unit"],
            [*([9, 24, 24] if with_retailer else [9, 24]), 24, 13, 10, *([] if with_retailer else [9]), 9, 10, 10, 10, 10, 10, 13, 12, 9, 11],
            rows,
            {n + 1: ONE_DECIMAL, n + 2: ONE_DECIMAL, n + 3: PRICE, n + 4: PRICE, n + 5: PRICE, n + 6: ONE_DECIMAL},
            note=f"{NOT_LIKE_FOR_LIKE}{'' if with_retailer else not_counted} Latest price of every listing, checked {checked}.",
        )

    def by_pack(title: str, labels: list[str], widths: list[int], key_of, selection: list, note: str) -> None:
        """The same pack size side by side: what each side charges for it (lowest and median shelf price)."""
        packs: dict[tuple, tuple[list[float], list[float]]] = {}
        for product, last in selection:
            key = (*key_of(product), pack_label(product["pack"]) or "(pack not stated)", last["Currency"])
            own, competitors = packs.setdefault(key, ([], []))
            (own if product["ownership"] == "Own" else competitors).append(number(last["Current price"]))

        def order(key: tuple) -> tuple:
            amount = pack_amount(key[-2])
            return (*key[:-2], amount[1] if amount else "~", amount[0] if amount else 0.0, key[-2])

        n = len(labels)
        _sheet(
            wb, title,
            [*labels, "Pack", "Own listings", "Own lowest price", "Own median price", "Competitor listings", "Competitor lowest price", "Competitor median price",
             "Own median price vs competitor %", "Currency", "Both sides sell this pack"],
            [*widths, 14, 9, 10, 10, 11, 11, 11, 13, 9, 12],
            [
                [*key[:-1], len(own), min(own) if own else None, _median(own), len(competitors), min(competitors) if competitors else None, _median(competitors),
                 _versus(_median(own), _median(competitors)), key[-1], "Yes" if own and competitors else "No"]
                for key, (own, competitors) in sorted(packs.items(), key=lambda item: order(item[0]))
            ],
            {n + 2: PRICE, n + 3: PRICE, n + 5: PRICE, n + 6: PRICE, n + 7: ONE_DECIMAL},
            note=note,
        )

    def chart(sheet, lines: tuple[int, int], labels: tuple[int, int], columns: dict[int, str], title: str, axis: str, anchor_row: int, share: bool = False) -> int:
        """
        Adds a bar chart to the Charts sheet and returns the next free row there. `lines` are the first and last
        table line (0-based) of a comparison sheet, `labels` its first and last label column and `columns` the
        value columns with their names (columns are 1-based).
        """
        if charts is None or lines[1] < lines[0]:
            return anchor_row
        count = lines[1] - lines[0] + 1
        height = max(6.0, 0.62 * count * len(columns) ** 0.5 + 3.5)
        try:
            bars = _bar_chart(title, axis, height, 24)
            if share:
                bars.y_axis.scaling.min, bars.y_axis.scaling.max = 0, 100
            if len(columns) == 1:
                bars.legend = None
            else:
                bars.legend.position = "b"
            # the header of a comparison sheet is on line 2 under its note, so table line 0 is sheet line 3
            top, bottom = lines[0] + 3, lines[1] + 3
            for (column, name), colour in zip(columns.items(), (OWN_COLOUR, COMPETITOR_COLOUR)):
                series = Series(Reference(sheet, min_col=column, min_row=top, max_row=bottom), title=name)
                series.graphicalProperties.solidFill = colour
                series.graphicalProperties.line.solidFill = colour
                bars.append(series)
            bars.set_categories(Reference(sheet, min_col=labels[0], max_col=labels[1], min_row=top, max_row=bottom))
            charts.add_chart(bars, f"A{anchor_row}")
        except Exception:  # a chart is a convenience; the tables are the content
            return anchor_row
        return anchor_row + int(height / 0.5) + 3

    sheet, rows, n = side_by_side("Own vs competitors", ["Market", "Product group"], [9, 24], lambda p: (p["market"], p["category"] or "(no category)"),
                                  note=f"{NOT_LIKE_FOR_LIKE} The gap in % is left empty where a side has fewer than {MIN_FOR_GAP} listings with that unit.{not_counted}",
                                  selection=pooled, least=MIN_FOR_GAP)
    everything = (0, len(rows) - 1)
    row = chart(sheet, everything, (1, n), {n + 3: "Own brands", n + 4: "Competitors"}, "Share of the range on offer: own brands and competitors",
                "% of listings on offer at the last check", 5, share=True)
    row = chart(sheet, everything, (1, n), {n + 9: "Own unit price vs competitors %"}, "Unit price gap: own brands against competitors",
                "% difference of the median unit price (below 0 = own brands cost less)", row)
    by_brand("Group by brand", with_retailer=False)
    by_brand("By brand and retailer", with_retailer=True)
    by_pack(
        "Group by pack size", ["Market", "Product group"], [9, 24], lambda p: (p["market"], p["category"] or "(no category)"), pooled,
        f"Shelf prices of the same pack size side by side, all retailers of a market together. Same size, not the same product: variants differ.{not_counted} Checked {checked}.",
    )

    # ---- the match-ups named in the product list ("Compare group" column) --------------------------
    named = [(p, last) for p, last in compared if p["compare"]]
    if not named:
        return
    match_up = (
        "Named match-ups from the “Compare group” column of the product list. The ranges are set against each other, not single identical products: "
        "variants and pack sizes differ. Each line stays within one retailer and one currency."
    )
    sheet, rows, n = side_by_side(
        "Head to head", ["Head to head", "Market", "Retailer"], [62, 9, 24], lambda p: (p["compare"], p["market"], p["retailer"]),
        only=lambda p: bool(p["compare"]), note=match_up,
    )
    # one chart per match-up: its lines follow each other in the table, and its name fits a title better than an axis
    start = 0
    for i in range(1, len(rows) + 1):
        if i == len(rows) or rows[i][0] != rows[start][0]:
            if any(line[n + 8] is not None for line in rows[start:i]):
                row = chart(sheet, (start, i - 1), (n, n), {n + 9: "Own unit price vs competitors %"}, f"{rows[start][0]}: unit price gap by retailer",
                            "% difference of the median unit price (below 0 = own range costs less)", row)
            start = i

    by_pack(
        "Head to head by pack", ["Head to head", "Market", "Retailer"], [62, 9, 24], lambda p: (p["compare"], p["market"], p["retailer"]), named,
        f"Prices of the same pack size side by side — the closest these ranges come to like for like; the variants inside a line can still differ. Checked {checked}.",
    )

    detail = []
    for product, last in sorted(named, key=lambda pl: (pl[0]["compare"], pl[0]["market"], pl[0]["retailer"], pl[0]["ownership"] != "Own", pl[0]["brand"], pl[0]["product"])):
        price = number(last["Current price"])
        per_unit = unit_price(price, product["pack"])
        detail.append(
            [product["compare"], product["market"], product["retailer"], product["ownership"], product["brand"], product["product"], product["pack"], price,
             per_unit[0], per_unit[1], number(last["Regular price"]), number(last["Discount %"]), last["On offer"], last["Promo description"],
             last["Availability"], last["Currency"], _date(last["Local date"]), product["url"]]
        )
    _sheet(
        wb, "Head to head products",
        ["Head to head", "Market", "Retailer", "Own / competitor", "Brand", "Product", "Pack", "Current price", "Unit price", "Unit", "Regular price", "Discount %",
         "On offer", "Offer wording", "Availability", "Currency", "Last checked", "Product page"],
        [62, 9, 24, 13, 14, 56, 12, 10, 9, 12, 10, 9, 8, 26, 12, 9, 12, 60],
        detail,
        {7: PRICE, 8: PRICE, 10: PRICE, 11: ONE_DECIMAL, 16: DATE},
        note="Every product behind the head-to-head figures, with its latest price.",
    )


def _coverage_sheet(wb: Workbook, retailers: dict[str, dict], products: list[dict], brand_list: list[dict], latest_of: dict[str, dict]) -> None:
    """Per category and brand: product pages on the list and prices read, per retailer. Brands of the “Brands” sheet without any page are listed too."""
    names = [name for name in retailers if any(p["retailer"] == name for p in products)]
    names += sorted({p["retailer"] for p in products} - set(names))
    rows: dict[tuple, dict] = {}
    for entry in brand_list:
        rows.setdefault((entry["category"] or "(no category)", entry["brand"]), {"ownership": entry["ownership"], "note": entry["note"], "pages": defaultdict(int), "read": defaultdict(int)})
    for product in products:
        row = rows.setdefault((product["category"] or "(no category)", product["brand"] or "(no brand)"),
                              {"ownership": product["ownership"], "note": "", "pages": defaultdict(int), "read": defaultdict(int)})
        row["ownership"] = row["ownership"] or product["ownership"]
        row["pages"][product["retailer"]] += 1
        last = latest_of.get(product["code"])
        if last and number(last["Current price"]) is not None:
            row["read"][product["retailer"]] += 1
    order = {key: i for i, key in enumerate(rows)}
    categories = {}
    for category, _ in rows:
        categories.setdefault(category, len(categories))
    table = []
    for key in sorted(rows, key=lambda k: (categories[k[0]], rows[k]["ownership"] != "Own", order[k])):
        row = rows[key]
        pages, read = sum(row["pages"].values()), sum(row["read"].values())
        status = "No product page on the list" if not pages else "No price read yet" if not read else "Prices read" if read == pages else "Some pages not read"
        table.append([key[0], key[1], row["ownership"], *[row["read"].get(name, 0) for name in names], pages, read, pages - read, status, row["note"]])
    _sheet(
        wb, "Coverage",
        ["Category", "Brand", "Own / competitor", *[f"Prices read: {name}" for name in names], "Product pages on the list", "Prices read", "Pages without a price", "Status", "Note"],
        [24, 24, 13, *[13 for _ in names], 11, 9, 11, 26, 90],
        table,
        note="What the figures of this workbook rest on: product pages on the list and prices read from them. A brand without a page has no figures anywhere in this workbook.",
    )


def _date(text: str):
    try:
        return dt.date.fromisoformat(text)
    except (TypeError, ValueError):
        return text


def _day(text: str) -> str:
    """"2026-12-02" → "2 Dec 2026"."""
    day = _date(text)
    return f"{day.day} {day:%b %Y}" if isinstance(day, dt.date) else str(text)


def build_workbook(folder: Path) -> Path:
    retailers, products = read_watchlist(folder / WATCHLIST_FILE)
    brand_list = read_brand_list(folder / WATCHLIST_FILE)
    own = read_csv(folder / HISTORY_FILE)
    history = read_csv(folder / BASELINE_FILE) + own
    runs = read_csv(folder / RUNS_FILE)
    problems = read_csv(folder / PROBLEMS_FILE)
    history.sort(key=lambda r: r["Observed at"])

    by_listing: dict[str, list[dict]] = defaultdict(list)
    for row in history:
        by_listing[row["Listing code"]].append(row)

    # ---- latest price of every listing, with what came before ---------------------------------
    latest_rows, changes = [], []
    latest_of: dict[str, dict] = {}
    for product in products:
        rows = by_listing.get(product["code"], [])
        previous_price = None
        prices = []
        for i, row in enumerate(rows):
            price = number(row["Current price"])
            if price is None:
                continue
            prices.append(price)
            if previous_price is not None and abs(price - previous_price) >= 0.005:
                before = rows[i - 1]
                changes.append(
                    [
                        _date(row["Local date"]), row["Retailer"], row["Market"], product["brand"], product["ownership"], product["category"], product["product"], product["pack"],
                        previous_price, price, round(price - previous_price, 2), round((price - previous_price) / previous_price * 100, 1),
                        "Down" if price < previous_price else "Up", row["Currency"], _date(before["Local date"]), row["Promo description"], product["code"], product["url"],
                    ]
                )
            previous_price = price
        last = rows[-1] if rows else None
        earlier = next((number(r["Current price"]) for r in reversed(rows[:-1]) if number(r["Current price"]) is not None and abs(number(r["Current price"]) - number(last["Current price"])) >= 0.005), None) if last else None
        current = number(last["Current price"]) if last else None
        if last:
            latest_of[product["code"]] = last
        if not product["product"] and last:
            product["product"] = last.get("Title on page", "")
        per_unit = unit_price(current, product["pack"])
        latest_rows.append(
            [
                product["retailer"], product["market"], product["brand"], product["ownership"], product["category"], product["product"], product["pack"],
                current, per_unit[0] if per_unit else None, per_unit[1] if per_unit else "",
                number(last["Regular price"]) if last else None, number(last["Discount %"]) if last else None, last["On offer"] if last else "",
                last["Promo description"] if last else "", last["Availability"] if last else "", (last["Currency"] if last else product["currency"]),
                _date(last["Local date"]) if last else None, last["Local time"] if last else "", last["Collected by"] if last else "Not checked yet",
                earlier, round((current - earlier) / earlier * 100, 1) if earlier and current is not None else None,
                len(prices), min(prices) if prices else None, max(prices) if prices else None, _date(rows[0]["Local date"]) if rows else None,
                "Yes" if product["track"] else "No", product["compare"], product["code"], product["url"], last.get("Seller", "") if last else "",
            ]
        )

    # ---- by brand and market: how much of the range is on offer -------------------------------
    apart = frozenset(name for name, retailer in retailers.items() if not retailer["in_market"])
    groups: dict[tuple, dict] = {}
    for product in products:
        last = latest_of.get(product["code"])
        if not last or product["retailer"] in apart:
            continue
        key = (product["market"], product["ownership"] or "", product["brand"] or "(no brand)")
        g = groups.setdefault(key, {"listings": 0, "offers": 0, "discounts": [], "last": ""})
        g["listings"] += 1
        g["last"] = max(g["last"], last["Local date"])
        if last["On offer"] == "Yes":
            g["offers"] += 1
        discount = number(last["Discount %"])
        if discount is not None:
            g["discounts"].append(discount)
    summary = [
        [market, brand, ownership, g["listings"], g["offers"], round(g["offers"] / g["listings"] * 100, 1), round(sum(g["discounts"]) / len(g["discounts"]), 1) if g["discounts"] else None, _date(g["last"])]
        for (market, ownership, brand), g in sorted(groups.items(), key=lambda item: (item[0][0], item[0][1] != "Own", -item[1]["listings"]))
    ]

    # ---- own brands against competitors: only when the list marks both --------------------------
    compared = [
        (p, latest_of[p["code"]]) for p in products
        if p["ownership"] in ("Own", "Competitor") and p["code"] in latest_of and number(latest_of[p["code"]]["Current price"]) is not None
    ]
    sides = {p["ownership"] for p, _ in compared}
    comparison = sides == {"Own", "Competitor"}
    head_to_head = comparison and any(p["compare"] for p, _ in compared)
    days = sorted({last["Local date"] for _, last in compared})
    checked = ("on " + _day(days[0]) if len(days) == 1 else f"between {_day(days[0])} and {_day(days[-1])}") if days else ""

    wb = Workbook(write_only=True)
    readme = wb.create_sheet("Read me")
    readme.column_dimensions["A"].width = 24
    readme.column_dimensions["B"].width = 130
    newest = history[-1]["Observed at"] if history else None
    title = WriteOnlyCell(readme, value="Price tracker — built by the Python price collector")
    title.font = Font(bold=True, size=13)
    readme.append([title])
    # who made a price check is written on its line; a record can also hold prices a data provider supplied
    read_here = sum(1 for row in history if row.get("Collected by") == COLLECTED_BY)
    elsewhere = f", {len(history) - read_here:,} from other sources (the “Collected by” column names them)" if len(history) > read_here else ""
    lines = [
        f"Rebuilt on {utc_now().strftime('%d %b %Y at %H:%M')} UTC: {len(history):,} price checks — {read_here:,} read from the sites by this collector{elsewhere}; "
        f"the newest is from {newest or 'never'}.",
        "",
    ]
    if comparison:
        lines += [
            "Charts                 own brands against competitors at a glance: share of the range on offer, and the unit-price gap.",
            "Own vs competitors     per market and product group: own brands beside competitors — share on offer, average discount, median unit price.",
            "Group by brand         the same per brand, with each competitor's median unit price set against the own brands'.",
            "By brand and retailer  the same per retailer.",
            "Group by pack size     what own brands and competitors charge for the same pack size in each product group.",
        ]
    if head_to_head:
        lines += [
            "Head to head           the match-ups named in the “Compare group” column of the product list, per retailer.",
            "Head to head by pack   those match-ups pack size by pack size: the same size side by side.",
            "Head to head products  every product behind the head-to-head figures.",
        ]
    lines += [
        "Latest prices          one line per product page: the last price read, its unit price, the price before it changed, lowest and highest seen;",
        "                       “Collected by” says whether this collector read the page or a data provider supplied the price, “Seller” who sells it on a marketplace.",
        "Price changes          every time a price differed from the check before it.",
        "Brand summary          per market and brand: how much of the range is on offer at the last check, and the average discount.",
        "Coverage               per category and brand: product pages on the list and prices read, per retailer.",
        "Price history          every price check ever made, oldest first. Nothing is removed or rewritten. “Collected by” says where a line came from.",
        "Run log                what each run of the collector did at each retailer.",
        "Problems               pages that could not be read in the latest run at each retailer, and why. Such a page gets no price — nothing is guessed.",
        "",
    ]
    if comparison:
        lines += [
            "How to read the comparisons",
            "  • A product group holds different products, variants and pack sizes. The comparisons are between ranges, not between identical products.",
            "  • Unit price = price per 100 ml or per 100 g, read from the pack size on the list; per pack where the pack states no volume or weight (a colour kit).",
            "    Two sides are compared by the unit most of their listings share; the last two columns say how many listings that covers.",
            f"    In “Own vs competitors” the gap in % stays empty where a side has fewer than {MIN_FOR_GAP} such listings: one or two products are not a range.",
            "  • “On offer” = the page showed a price below the regular price, or an offer wording. Average discount counts only listings with a price cut.",
            "  • Every figure stays within one market and one currency. Prices are never converted and never mixed across currencies.",
        ]
        if _not_counted(apart, compared):
            lines += [
                "  • Marketplace lines kept apart. A retailer line marked No under “In market comparisons” (Retailers sheet of the product list) holds offers that repeat",
                "    products of another line at other prices — imports, resellers. It is left out of the market-wide sheets (Charts, Own vs competitors, Group by brand,",
                "    Group by pack size, Brand summary) and keeps its own lines in By brand and retailer, the head-to-head sheets, Latest prices and Price history.",
                "    " + _not_counted(apart, compared).strip(),
            ]
        lines.append("")
    lines += [
        "Do not edit this workbook: it is rebuilt after every run and your changes would be lost. The collector's record is price-history.csv",
        "(that file can be imported into the tracker app as it is); tracker-history.csv holds what the tracker already had; the list of products",
        "is products-to-track.xlsx. Times are in each market's local time; “Observed at” is the same moment in UTC.",
        "Prices are in each retailer's own currency and are never converted or mixed.",
    ]
    for line in lines:
        name, _, description = line.partition("  ")
        if line == "How to read the comparisons":
            cell = WriteOnlyCell(readme, value=line)
            cell.font = HEADER_FONT
            readme.append([cell])
        elif description.strip() and not line.startswith(" "):
            # "Latest prices     one line per …": the sheet's name in the first column, what it shows in the second
            cell = WriteOnlyCell(readme, value=name)
            cell.font = HEADER_FONT
            readme.append([cell, description.strip()])
        else:
            readme.append([line])

    if comparison:
        charts = wb.create_sheet("Charts")
        heading = WriteOnlyCell(charts, value="Own brands against competitors")
        heading.font = Font(bold=True, size=13)
        charts.append([heading])
        charts.append([f"Drawn from the sheets “Own vs competitors” and “Head to head”: the latest price of every listing, checked {checked}."])
        charts.append(["Percentages only, so markets with different currencies can share a chart. Groups compare ranges, not identical products."])
        charts.page_setup.orientation = "landscape"
        charts.page_setup.fitToWidth = 1
        charts.page_setup.fitToHeight = 0
        charts.sheet_properties.pageSetUpPr.fitToPage = True
        left_out = _not_counted(apart, compared)
        if left_out:
            charts.append([f"The market-wide charts follow “Own vs competitors”.{left_out}"])
        _comparison_sheets(wb, charts, compared, checked, apart)

    _sheet(
        wb, "Latest prices",
        ["Retailer", "Market", "Brand", "Own / competitor", "Category", "Product", "Pack", "Current price", "Unit price", "Unit", "Regular price", "Discount %", "On offer",
         "Offer wording", "Availability", "Currency", "Last checked", "Time", "Collected by", "Price before the last change", "Change %", "Price checks", "Lowest seen",
         "Highest seen", "First checked", "Tracked", "Compare group", "Listing code", "Product page", "Seller"],
        [22, 8, 16, 12, 18, 46, 11, 10, 9, 11, 10, 9, 8, 26, 12, 9, 12, 7, 30, 12, 9, 8, 9, 9, 12, 8, 30, 15, 60, 22],
        latest_rows,
        {7: PRICE, 8: PRICE, 10: PRICE, 11: ONE_DECIMAL, 16: DATE, 19: PRICE, 20: ONE_DECIMAL, 22: PRICE, 23: PRICE, 24: DATE},
    )

    changes.sort(key=lambda r: (str(r[0]), r[1], r[6]), reverse=True)
    _sheet(
        wb, "Price changes",
        ["Date", "Retailer", "Market", "Brand", "Own / competitor", "Category", "Product", "Pack", "Old price", "New price", "Change", "Change %", "Direction", "Currency",
         "Previous check", "Offer wording", "Listing code", "Product page"],
        [12, 22, 8, 16, 12, 16, 46, 11, 10, 10, 9, 9, 10, 9, 13, 26, 13, 60],
        changes,
        {0: DATE, 8: PRICE, 9: PRICE, 10: PRICE, 11: ONE_DECIMAL, 14: DATE},
    )

    brand_sheet = _sheet(
        wb, "Brand summary",
        ["Market", "Brand", "Own / competitor", "Listings with a price", "On offer", "Share on offer %", "Average discount %", "Last checked"],
        [9, 20, 14, 12, 10, 12, 12, 13],
        summary,
        {5: ONE_DECIMAL, 6: ONE_DECIMAL, 7: DATE},
    )
    if summary:
        try:
            chart = _bar_chart("Share of the range on offer, by market and brand (%)", "% of listings on offer at the last check", max(7, 0.55 * len(summary) + 3), 22)
            chart.legend = None
            chart.add_data(Reference(brand_sheet, min_col=6, min_row=1, max_row=len(summary) + 1), titles_from_data=True)
            chart.set_categories(Reference(brand_sheet, min_col=1, max_col=2, min_row=2, max_row=len(summary) + 1))
            brand_sheet.add_chart(chart, "J2")
        except Exception:  # a chart is a convenience; the table is the content
            pass

    _coverage_sheet(wb, retailers, products, brand_list, latest_of)

    shown = history[-EXCEL_MAX_ROWS:]
    numeric = {"Current price": PRICE, "Regular price": PRICE, "Discount %": ONE_DECIMAL, "Rating": ONE_DECIMAL, "Reviews": "0"}
    history_rows = []
    for row in shown:
        values = []
        for column in HISTORY_COLUMNS:
            value = row.get(column, "")
            if column in numeric:
                value = number(value) if value != "" else None
            elif column == "Local date":
                value = _date(value)
            values.append(value)
        history_rows.append(values)
    widths = {"Retailer": 22, "Observed at": 21, "Local date": 12, "Brand": 16, "Category": 16, "Product name": 46, "Promo description": 26, "Tags": 22, "Tag text": 26,
              "Availability": 12, "Product URL": 60, "Title on page": 46, "Read from": 30, "Collected by": 32, "Run ID": 20, "Listing code": 13, "Own / competitor": 12}
    formats = {HISTORY_COLUMNS.index(c): f for c, f in numeric.items()}
    formats[HISTORY_COLUMNS.index("Local date")] = DATE
    _sheet(wb, "Price history", HISTORY_COLUMNS, [widths.get(c, 10) for c in HISTORY_COLUMNS], history_rows, formats)

    _sheet(wb, "Run log", RUN_COLUMNS, [20, 21, 21, 24, 8, 9, 10, 9, 9, 9, 110], [[r.get(c, "") for c in RUN_COLUMNS] for r in reversed(runs)])
    # a run can cover some retailers only, so "latest" is taken per retailer
    last_run = {r.get("Retailer"): r.get("Run ID") for r in runs}
    _sheet(
        wb, "Problems", PROBLEM_COLUMNS, [20, 21, 24, 8, 13, 16, 46, 60, 28, 100],
        [[p.get(c, "") for c in PROBLEM_COLUMNS] for p in problems if p.get("Run ID") == last_run.get(p.get("Retailer"))],
    )

    target = folder / WORKBOOK_FILE
    temporary = folder / (WORKBOOK_FILE + ".tmp")
    wb.save(temporary)
    try:
        os.replace(temporary, target)
    except PermissionError:
        # Excel keeps an open workbook locked on Windows: leave it alone and write beside it.
        target = folder / f"price-tracker (new {utc_now().strftime('%Y%m%d-%H%M')}).xlsx"
        os.replace(temporary, target)
        print(f"price-tracker.xlsx is open in Excel, so the new workbook was written as “{target.name}”. Close Excel and run with --rebuild to refresh the usual file.")
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="Read product pages at retailers and keep a growing price history in Excel.")
    parser.add_argument("--folder", default=str(Path(__file__).resolve().parent), help="folder holding products-to-track.xlsx (default: next to this script)")
    parser.add_argument("--retailer", action="append", default=[], help="only this retailer (repeat for several). It must still be switched on in the Retailers sheet")
    parser.add_argument("--limit", type=int, help="at most this many pages per retailer, spread over its list (for a trial)")
    parser.add_argument("--pause", type=float, help=f"seconds between pages, instead of the Retailers sheet (never below {MIN_PAUSE_SECONDS:g})")
    parser.add_argument("--rebuild", action="store_true", help="do not visit any site, only rebuild the workbook from the record")
    args = parser.parse_args()

    folder = Path(args.folder)
    if not args.rebuild:
        collect(folder, args.retailer, args.limit, args.pause)
    target = build_workbook(folder)
    print(f"Workbook: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
