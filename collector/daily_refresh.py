#!/usr/bin/env python3
"""
One daily round of the price monitor, start to finish:

  1. writes today's product list from the tracker's database (every listing the tracker follows),
  2. reads the product pages of the retailers that can be read directly (Nahdi and Lulu unless --sites says
     otherwise), one process per site so they run side by side,
  3. loads the prices that were read into the tracker (node server/cli.ts import-prices): prices already
     stored are skipped, nothing is overwritten,
  4. rebuilds the read-only public edition and, with --publish, pushes it to the gh-pages branch.

    python collector/daily_refresh.py --work <folder> [--sites Nahdi,Lulu] [--limit N] [--publish <gh-pages checkout>]

Naming a site in --sites is the confirmation that prices may be collected from it; the collector still obeys
its robots.txt, waits between pages and never passes a verification page. Retailers that are not named are not
visited: their prices in the tracker stay as old as they are, and the monitor shows that age.

It prints a summary and writes it to <work>/<date>/summary.json. A site that refused, or pages that could not
be read, are reported as such; no price is carried forward.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import shutil
import subprocess
import sys
from pathlib import Path

from openpyxl import load_workbook

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, **kw)


def switch_on(list_file: Path, site: str) -> list[str]:
    """Collect = Yes for the retailers whose name starts with the site's name, No for all others."""
    wb = load_workbook(list_file)
    ws = wb["Retailers"]
    header = [c.value for c in ws[1]]
    name_col, collect_col = header.index("Retailer") + 1, header.index("Collect") + 1
    on = []
    for row in range(2, ws.max_row + 1):
        name = ws.cell(row=row, column=name_col).value
        if not name:
            continue
        yes = name.lower().startswith(site.lower())
        ws.cell(row=row, column=collect_col).value = "Yes" if yes else "No"
        if yes:
            on.append(name)
    wb.save(list_file)
    return on


def read_runs(folder: Path) -> list[dict]:
    path = folder / "collector-runs.csv"
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def main() -> int:
    parser = argparse.ArgumentParser(description="One daily round of the price monitor.")
    parser.add_argument("--work", required=True, help="folder for the daily working files (one sub-folder per day)")
    parser.add_argument("--db", default=str(ROOT / "data" / "price-intelligence.db"), help="the tracker's database")
    parser.add_argument("--sites", default="Nahdi,Lulu", help="retailer sites to read, by the start of their name")
    parser.add_argument("--limit", type=int, help="at most this many pages per retailer (for a trial)")
    parser.add_argument("--publish", help="a checkout of the gh-pages branch: rebuild the public edition, commit and push it there")
    parser.add_argument("--skip-collect", action="store_true", help="do not visit any site: load and publish what today's folder already holds")
    args = parser.parse_args()

    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    day = Path(args.work).resolve() / today
    day.mkdir(parents=True, exist_ok=True)
    sites = [s.strip() for s in args.sites.split(",") if s.strip()]
    summary: dict = {"date": today, "sites": {}, "imports": {}, "published": None, "problems": []}

    # 1 + 2: product list and collection
    folders = {site: day / site.lower() for site in sites}
    if not args.skip_collect:
        first = folders[sites[0]]
        first.mkdir(exist_ok=True)
        made = run([sys.executable, str(HERE / "setup_from_tracker.py"), "--db", args.db, "--folder", str(first), "--no-history"])
        if made.returncode != 0:
            print(made.stdout + made.stderr)
            return 1
        for site in sites[1:]:
            folders[site].mkdir(exist_ok=True)
            shutil.copyfile(first / "products-to-track.xlsx", folders[site] / "products-to-track.xlsx")
        procs = {}
        for site in sites:
            on = switch_on(folders[site] / "products-to-track.xlsx", site)
            if not on:
                summary["problems"].append(f"No retailer in the tracker starts with “{site}”.")
                continue
            cmd = [sys.executable, str(HERE / "price_collector.py"), "--folder", str(folders[site])]
            if args.limit:
                cmd += ["--limit", str(args.limit)]
            procs[site] = subprocess.Popen(cmd, cwd=ROOT, stdout=(day / f"{site.lower()}.log").open("w"), stderr=subprocess.STDOUT)
        for site, proc in procs.items():
            code = proc.wait()
            if code != 0:
                summary["problems"].append(f"The collector ended with an error for {site} (see {site.lower()}.log).")

    for site in sites:
        runs = read_runs(folders[site])
        latest = runs[-1]["Run ID"] if runs else None
        summary["sites"][site] = [
            {"retailer": r["Retailer"], "pages": int(r["Pages requested"] or 0), "prices": int(r["Prices stored"] or 0), "not_read": int(r["Not read"] or 0),
             "stopped_early": r["Stopped early"], "note": r["Note"]}
            for r in runs if r["Run ID"] == latest
        ]

    # 3: load into the tracker
    for site in sites:
        record = folders[site] / "price-history.csv"
        if not record.exists():
            summary["imports"][site] = "nothing was read"
            continue
        loaded = run(["node", "server/cli.ts", "import-prices", str(record)], env={**__import__("os").environ, "PIOS_DATA_DIR": str(Path(args.db).resolve().parent)})
        summary["imports"][site] = (loaded.stdout.strip() or loaded.stderr.strip()).splitlines()[-2:]
        if loaded.returncode != 0:
            summary["problems"].append(f"Loading {site} into the tracker failed: {loaded.stderr.strip()[-300:]}")

    # 4: public edition
    if args.publish:
        pages = Path(args.publish).resolve()
        built = run(["node", "scripts/build-snapshot.mjs", "--db", args.db])
        if built.returncode != 0:
            summary["problems"].append("Building the public edition failed: " + built.stderr.strip()[-300:])
        else:
            for child in pages.iterdir():
                if child.name == ".git":
                    continue
                shutil.rmtree(child) if child.is_dir() else child.unlink()
            shutil.copytree(ROOT / "dist" / "pages", pages, dirs_exist_ok=True)
            git = lambda *a: subprocess.run(["git", "-C", str(pages), *a], text=True, capture_output=True)
            git("add", "-A")
            if git("diff", "--cached", "--quiet").returncode == 0:
                summary["published"] = "no change"
            else:
                label = dt.datetime.now(dt.timezone.utc).strftime("%-d %b %Y")
                commit = git("commit", "-m", f"Publish the read-only snapshot (database as of {label})")
                push = git("push", "origin", "gh-pages")
                summary["published"] = "pushed" if commit.returncode == 0 and push.returncode == 0 else "failed: " + (commit.stderr + push.stderr).strip()[-300:]
                if summary["published"] != "pushed":
                    summary["problems"].append("Publishing failed.")

    (day / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    return 0 if not summary["problems"] else 2


if __name__ == "__main__":
    sys.exit(main())
