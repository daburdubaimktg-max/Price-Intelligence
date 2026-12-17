#!/usr/bin/env python3
"""
Turns the price record of a provider round (Amazon and Noon search results, assembled by a brief's
provider_rows.py) into a file the tracker loads with `node server/cli.ts import-prices`.

Only prices of listings the tracker already follows are kept: a row is joined to its listing by the retailer and
the retailer's own item id in the product address (the ASIN on Amazon, the item code on Noon). Nothing is joined
by name. Rows of a marketplace's kept-apart line (imports, other sellers) and products the tracker does not
follow are counted and left out.

    python collector/provider_to_tracker.py --db data/price-intelligence.db --run <run folder> --out <file.csv>
"""
from __future__ import annotations

import argparse
import csv
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ITEM_ID = (re.compile(r"/dp/([A-Z0-9]{10})"), re.compile(r"/([A-Z0-9]+)/p/?"))


def item_id(url: str) -> str | None:
    for pattern in ITEM_ID:
        found = pattern.search(url or "")
        if found:
            return found.group(1)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Provider round -> tracker import file.")
    parser.add_argument("--db", required=True)
    parser.add_argument("--run", required=True, help="folder holding the round's price-history.csv")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    db = sqlite3.connect(f"file:{Path(args.db).resolve()}?mode=ro", uri=True)
    listings = {(name, external): code for name, external, code in db.execute(
        "SELECT r.name, l.external_id, l.code FROM retailer_listings l JOIN retailers r ON r.id = l.retailer_id WHERE l.external_id IS NOT NULL AND l.is_active = 1")}
    retailers = {name: 0 for (name,) in db.execute("SELECT name FROM retailers")}
    followed = Counter(name for name, _ in listings)

    with (Path(args.run) / "price-history.csv").open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns, rows = reader.fieldnames, list(reader)
    kept, seen, counts = [], set(), Counter()
    for row in rows:
        name = row["Retailer"]
        if name not in retailers:
            counts[(name, "kept-apart line, not loaded")] += 1
            continue
        code = listings.get((name, item_id(row["Product URL"])))
        if not code:
            counts[(name, "not a listing the tracker follows")] += 1
            continue
        if (code, row["Observed at"]) in seen:
            continue
        seen.add((code, row["Observed at"]))
        row["Listing code"] = code
        kept.append(row)
        retailers[name] += 1
    with Path(args.out).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(kept)
    for name, n in retailers.items():
        if n or any(key[0] == name for key in counts):
            print(f"{name}: {n} prices for the {followed[name]} listings the tracker follows there")
    for (name, why), n in sorted(counts.items()):
        print(f"  left out — {name}: {n} ({why})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
