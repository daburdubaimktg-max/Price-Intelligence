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
import sys
import time
import urllib.robotparser
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

import requests
from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.chart import BarChart, Reference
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
                    "ownership": str(row.get("Own / competitor") or "").strip(), "category": str(row.get("Category") or "").strip(),
                    "product": str(row.get("Product") or "").strip(), "pack": str(row.get("Pack") or "").strip(),
                    "gtin": str(row.get("Barcode") or "").strip(), "url": url,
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


def _sheet(wb: Workbook, title: str, headers: list[str], widths: list[int], rows: list[list], formats: dict[int, str] | None = None):
    ws = wb.create_sheet(title)
    for i, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = "A2"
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
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, len(rows)) + 1}"
    return ws


def _date(text: str):
    try:
        return dt.date.fromisoformat(text)
    except (TypeError, ValueError):
        return text


def build_workbook(folder: Path) -> Path:
    retailers, products = read_watchlist(folder / WATCHLIST_FILE)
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
        latest_rows.append(
            [
                product["retailer"], product["market"], product["brand"], product["ownership"], product["category"], product["product"], product["pack"],
                current, number(last["Regular price"]) if last else None, number(last["Discount %"]) if last else None, last["On offer"] if last else "",
                last["Promo description"] if last else "", last["Availability"] if last else "", (last["Currency"] if last else product["currency"]),
                _date(last["Local date"]) if last else None, last["Local time"] if last else "", last["Collected by"] if last else "Not checked yet",
                earlier, round((current - earlier) / earlier * 100, 1) if earlier and current is not None else None,
                len(prices), min(prices) if prices else None, max(prices) if prices else None, _date(rows[0]["Local date"]) if rows else None,
                "Yes" if product["track"] else "No", product["code"], product["url"],
            ]
        )

    # ---- by brand and market: how much of the range is on offer -------------------------------
    groups: dict[tuple, dict] = {}
    for product in products:
        last = latest_of.get(product["code"])
        if not last:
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

    wb = Workbook(write_only=True)
    readme = wb.create_sheet("Read me")
    readme.column_dimensions["A"].width = 120
    newest = history[-1]["Observed at"] if history else None
    title = WriteOnlyCell(readme, value="Price tracker — built by the Python price collector")
    title.font = Font(bold=True, size=13)
    readme.append([title])
    for line in [
        f"Rebuilt on {utc_now().strftime('%d %b %Y at %H:%M')} UTC: {len(history):,} price checks, {len(own):,} of them made by this collector; the newest is from {newest or 'never'}.",
        "",
        "Latest prices   one line per product page: the last price read, the price before it changed, lowest and highest seen.",
        "Price history   every price check ever made, oldest first. Nothing is removed or rewritten. “Collected by” says where a line came from.",
        "Price changes   every time a price differed from the check before it.",
        "Brand summary   per market and brand: how much of the range is on offer at the last check, and the average discount.",
        "Run log         what each run of the collector did at each retailer.",
        "Problems        pages of the latest run that could not be read, and why. Such a page gets no price — nothing is guessed.",
        "",
        "Do not edit this workbook: it is rebuilt after every run and your changes would be lost. The collector's record is price-history.csv",
        "(that file can be imported into the tracker app as it is); tracker-history.csv holds what the tracker already had; the list of products",
        "is products-to-track.xlsx. Times are in each market's local time; “Observed at” is the same moment in UTC.",
        "Prices are in each retailer's own currency and are never converted or mixed.",
    ]:
        readme.append([line])

    _sheet(
        wb, "Latest prices",
        ["Retailer", "Market", "Brand", "Own / competitor", "Category", "Product", "Pack", "Current price", "Regular price", "Discount %", "On offer", "Offer wording",
         "Availability", "Currency", "Last checked", "Time", "Collected by", "Price before the last change", "Change %", "Price checks", "Lowest seen", "Highest seen",
         "First checked", "Tracked", "Listing code", "Product page"],
        [22, 8, 16, 12, 16, 46, 11, 10, 10, 9, 8, 26, 12, 9, 12, 7, 30, 12, 9, 8, 9, 9, 12, 8, 13, 60],
        latest_rows,
        {7: PRICE, 8: PRICE, 9: ONE_DECIMAL, 14: DATE, 17: PRICE, 18: ONE_DECIMAL, 20: PRICE, 21: PRICE, 22: DATE},
    )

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
            chart = BarChart()
            chart.type = "bar"
            chart.title = "Share of the range on offer, by market and brand (%)"
            chart.y_axis.title = "% of listings on offer at the last check"
            chart.legend = None
            chart.height = max(7, 0.55 * len(summary) + 3)
            chart.width = 22
            chart.add_data(Reference(brand_sheet, min_col=6, min_row=1, max_row=len(summary) + 1), titles_from_data=True)
            chart.set_categories(Reference(brand_sheet, min_col=1, max_col=2, min_row=2, max_row=len(summary) + 1))
            brand_sheet.add_chart(chart, "J2")
        except Exception:  # a chart is a convenience; the table is the content
            pass

    _sheet(wb, "Run log", RUN_COLUMNS, [20, 21, 21, 24, 8, 9, 10, 9, 9, 9, 110], [[r.get(c, "") for c in RUN_COLUMNS] for r in reversed(runs)])
    last_run = runs[-1]["Run ID"] if runs else None
    _sheet(
        wb, "Problems", PROBLEM_COLUMNS, [20, 21, 24, 8, 13, 16, 46, 60, 28, 100],
        [[p.get(c, "") for c in PROBLEM_COLUMNS] for p in problems if p.get("Run ID") == last_run],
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
