#!/usr/bin/env python3
"""
Prepare a working folder for the Python price collector from the tracker's own database.

It writes two files into the folder:

  products-to-track.xlsx   the list the collector works from: one row per retailer and one per listing,
                           with the address of each product page. Edit it freely afterwards.
  tracker-history.csv      the price history the tracker already holds, so the Excel workbook starts with
                           it instead of empty. It is a reference copy: the collector never adds to it, and
                           it is not meant to be imported back into the tracker.

The database is only read.

    python setup_from_tracker.py --db ../data/price-intelligence.db --folder ./my-prices
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import price_collector as pc

TAG_LABELS = {
    "limited_time_deal": "Limited-time deal",
    "event_deal": "Sale-event deal",
    "lowest_price": "Lowest price in N days",
    "deal": "Deal",
    "coupon": "Coupon / extra discount",
    "multi_buy": "Multi-buy offer",
    "best_seller": "Best seller",
    "retailer_choice": "Retailer's choice",
    "selling_fast": "Selling fast",
    "other": "Other tag",
}
OFFER_TAGS = {"limited_time_deal", "event_deal", "lowest_price", "deal", "coupon", "multi_buy"}
AVAILABILITY = {"in_stock": "In stock", "limited": "Limited stock", "out_of_stock": "Out of stock", "unknown": "Unknown"}
SOURCE_LABELS = {
    "third_party": "Tracker database (data provider)",
    "official_api": "Tracker database (retailer API)",
    "product_feed": "Tracker database (retailer feed)",
    "web_extraction": "Tracker database (read from the site)",
    "csv_import": "Tracker database (imported file)",
    "manual": "Tracker database (entered by hand)",
}

HEADER_FONT = Font(bold=True)
HEADER_FILL = PatternFill("solid", fgColor="E9E7E0")


def utc_offset_hours(timezone: str) -> float:
    """Whole-year offset of a market's time zone (the Gulf has no daylight saving)."""
    now = dt.datetime.now(dt.timezone.utc).astimezone(ZoneInfo(timezone))
    return round(now.utcoffset().total_seconds() / 3600, 2)


def pack_label(size, unit, units_per_pack) -> str:
    if size is None or not unit:
        return ""
    amount = f"{size:g} {unit}"
    return f"{units_per_pack} x {amount}" if units_per_pack and units_per_pack > 1 else amount


def sheet(wb: Workbook, title: str, headers: list[str], widths: list[int]):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for i, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
        cell = ws.cell(row=1, column=i)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = "A2"
    return ws


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare the collector's folder from the tracker's database.")
    parser.add_argument("--db", required=True, help="the tracker's database file (price-intelligence.db)")
    parser.add_argument("--folder", required=True, help="folder to write products-to-track.xlsx and tracker-history.csv into")
    parser.add_argument("--no-history", action="store_true", help="write the product list only")
    args = parser.parse_args()

    folder = Path(args.folder)
    folder.mkdir(parents=True, exist_ok=True)
    watchlist_path = folder / pc.WATCHLIST_FILE
    history_path = folder / pc.BASELINE_FILE
    for path in (watchlist_path, history_path):
        if path.exists() and not (path == history_path and args.no_history):
            print(f"{path} already exists. Move it away first: this script does not overwrite your files.")
            return 2

    db = sqlite3.connect(f"file:{Path(args.db).resolve()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row

    listings = db.execute(
        """SELECT li.listing_code, li.retailer_name, li.market_code, li.currency_code, li.timezone, li.brand_name, li.ownership,
                  COALESCE(li.subcategory_name, li.category_name) AS category, li.product_name, li.pack_size, li.pack_unit,
                  li.units_per_pack, li.gtin, li.listing_url, li.listing_title
           FROM v_listing_info li
           WHERE li.listing_active = 1 AND li.retailer_active = 1 AND li.listing_is_demo = 0 AND li.match_status = 'matched'
             AND li.listing_url IS NOT NULL AND li.listing_url <> ''
           ORDER BY li.market_code, li.retailer_name, li.ownership DESC, li.brand_name, li.product_name, li.listing_code"""
    ).fetchall()

    # ---- the product list ---------------------------------------------------------------------
    wb = Workbook()
    wb.remove(wb.active)
    readme = wb.create_sheet("Read me")
    readme.column_dimensions["A"].width = 118
    for line in [
        "Products to track — the list the Python price collector works from",
        "",
        "Retailers sheet: one row per retailer site. The collector only visits a retailer whose “Collect” cell says Yes.",
        "Writing Yes is your confirmation that you may collect prices from that site. Check the site's terms of use first: the",
        "collector follows each site's robots.txt and identifies itself honestly, but it cannot judge a site's terms for you.",
        "“Pause (seconds)” is the wait between two pages of the same retailer. Do not set it below 2.",
        "",
        "Products sheet: one row per product page. Add rows for new products (the listing code can be any text that is unique",
        "in the list), set “Track” to No to stop following one. “Product page” must be the full address of the product's page.",
        "",
        "The collector never changes this file.",
    ]:
        readme.append([line])
    readme["A1"].font = Font(bold=True, size=13)

    retailers = sheet(
        wb,
        "Retailers",
        ["Retailer", "Market", "Currency", "UTC offset (hours)", "Collect", "Pause (seconds)", "Listings", "Note"],
        [26, 9, 10, 12, 10, 12, 10, 110],
    )
    seen: dict[str, dict] = {}
    for row in listings:
        entry = seen.setdefault(
            row["retailer_name"],
            {"market": row["market_code"], "currency": row["currency_code"], "offset": utc_offset_hours(row["timezone"]), "count": 0},
        )
        entry["count"] += 1
    for name, entry in seen.items():
        retailers.append([name, entry["market"], entry["currency"], entry["offset"], "No", 3, entry["count"], "Write Yes under “Collect” once you have decided that you may collect from this site."])

    products = sheet(
        wb,
        "Products",
        ["Listing code", "Retailer", "Market", "Currency", "Brand", "Own / competitor", "Category", "Product", "Pack", "Barcode", "Product page", "Track"],
        [13, 24, 8, 9, 18, 13, 16, 52, 12, 16, 70, 7],
    )
    for row in listings:
        products.append(
            [
                row["listing_code"], row["retailer_name"], row["market_code"], row["currency_code"], row["brand_name"],
                "Own" if row["ownership"] == "own" else "Competitor" if row["ownership"] == "competitor" else "",
                row["category"], row["product_name"] or row["listing_title"], pack_label(row["pack_size"], row["pack_unit"], row["units_per_pack"]),
                row["gtin"], row["listing_url"], "Yes",
            ]
        )
    products.auto_filter.ref = f"A1:L{len(listings) + 1}"
    wb.save(watchlist_path)
    print(f"{watchlist_path.name}: {len(seen)} retailers, {len(listings)} product pages")

    # ---- the history the tracker already holds --------------------------------------------------
    if args.no_history:
        return 0
    by_code = {row["listing_code"]: row for row in listings}
    offsets = {name: entry["offset"] for name, entry in seen.items()}
    observations = db.execute(
        """SELECT li.listing_code, o.observed_at, o.current_price, o.regular_price, o.currency_code, o.availability, o.tags, o.tag_text,
                  o.promo_description, o.is_promo, o.rating, o.review_count, o.seller_name, o.product_url, o.source_method, o.confidence
           FROM v_observations o
           JOIN v_listing_info li ON li.listing_id = o.listing_id
           WHERE o.is_demo = 0 AND o.current_price IS NOT NULL
           ORDER BY o.observed_at, o.id"""
    ).fetchall()
    rows = []
    for o in observations:
        listing = by_code.get(o["listing_code"])
        if listing is None:
            continue
        tags = [t for t in json.loads(o["tags"] or "[]") if t in TAG_LABELS]
        regular = o["regular_price"]
        current = o["current_price"]
        discount = round((regular - current) / regular * 100, 1) if regular and regular > current else None
        on_offer = bool(o["is_promo"]) or discount is not None or any(t in OFFER_TAGS for t in tags)
        observed = pc.parse_utc(o["observed_at"])
        local = observed + dt.timedelta(hours=offsets[listing["retailer_name"]])
        confidence = o["confidence"]
        rows.append(
            {
                "Retailer": listing["retailer_name"], "Market": listing["market_code"], "Listing code": listing["listing_code"], "GTIN": listing["gtin"] or "",
                "Observed at": o["observed_at"], "Local date": local.strftime("%Y-%m-%d"), "Local time": local.strftime("%H:%M"),
                "Brand": listing["brand_name"] or "", "Own / competitor": "Own" if listing["ownership"] == "own" else "Competitor" if listing["ownership"] == "competitor" else "",
                "Category": listing["category"] or "", "Product name": listing["product_name"] or listing["listing_title"] or "",
                "Pack": pack_label(listing["pack_size"], listing["pack_unit"], listing["units_per_pack"]),
                "Current price": current, "Regular price": regular if regular is not None else "", "Discount %": discount if discount is not None else "",
                "Currency": o["currency_code"], "On offer": "Yes" if on_offer else "No", "Promo description": o["promo_description"] or "",
                "Tags": "; ".join(TAG_LABELS[t] for t in tags), "Tag text": o["tag_text"] or "", "Availability": AVAILABILITY.get(o["availability"], "Unknown"),
                "Rating": o["rating"] if o["rating"] is not None else "", "Reviews": o["review_count"] if o["review_count"] is not None else "",
                "Seller": o["seller_name"] or "", "Product URL": o["product_url"] or listing["listing_url"], "Title on page": "",
                "Read from": "", "Collected by": SOURCE_LABELS.get(o["source_method"], "Tracker database"),
                "Confidence": "High" if confidence is not None and confidence >= 0.85 else "Medium" if confidence is not None and confidence >= 0.6 else "Low",
                "Note": "", "Run ID": "tracker-database",
            }
        )
    pc.append_csv(history_path, pc.HISTORY_COLUMNS, rows)
    print(f"{history_path.name}: {len(rows)} price observations already held by the tracker")
    return 0


if __name__ == "__main__":
    sys.exit(main())
