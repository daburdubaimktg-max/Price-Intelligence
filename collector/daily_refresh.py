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


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def read_today(folder: Path, today: str) -> dict[str, set[str]]:
    """Listing codes with a price read today, per retailer."""
    done: dict[str, set[str]] = {}
    for row in read_csv(folder / "price-history.csv"):
        if (row.get("Observed at") or "").startswith(today):
            done.setdefault(row["Retailer"], set()).add(row["Listing code"])
    return done


def leave_out_read(list_file: Path, done: dict[str, set[str]]) -> None:
    """Track = No for the pages already read today, so a round that was cut short carries on where it stopped."""
    codes = set().union(*done.values()) if done else set()
    if not codes:
        return
    wb = load_workbook(list_file)
    ws = wb["Products"]
    header = [c.value for c in ws[1]]
    code_col, track_col = header.index("Listing code") + 1, header.index("Track") + 1
    for row in range(2, ws.max_row + 1):
        if ws.cell(row=row, column=code_col).value in codes:
            ws.cell(row=row, column=track_col).value = "No"
    wb.save(list_file)


def planned(list_file: Path, site: str) -> dict[str, int]:
    """How many pages each of the site's retailers has on the list."""
    wb = load_workbook(list_file, read_only=True)
    out: dict[str, int] = {}
    for name, *_rest in wb["Retailers"].iter_rows(min_row=2, values_only=True):
        if name and name.lower().startswith(site.lower()):
            out[name] = 0
    for row in wb["Products"].iter_rows(min_row=2, values_only=True):
        if row[1] in out:
            out[row[1]] += 1
    return out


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
    master = day / "products-to-track.xlsx"
    if not master.exists():
        made = run([sys.executable, str(HERE / "setup_from_tracker.py"), "--db", args.db, "--folder", str(day), "--no-history"])
        if made.returncode != 0:
            print(made.stdout + made.stderr)
            return 1
    if not args.skip_collect:
        procs = {}
        for site in sites:
            folders[site].mkdir(exist_ok=True)
            # A fresh copy of today's list each time; pages already read today are left out, so running the
            # round again on the same day carries on where it stopped instead of reading everything twice.
            shutil.copyfile(master, folders[site] / "products-to-track.xlsx")
            leave_out_read(folders[site] / "products-to-track.xlsx", read_today(folders[site], today))
            on = switch_on(folders[site] / "products-to-track.xlsx", site)
            if not on:
                summary["problems"].append(f"No retailer in the tracker starts with “{site}”.")
                continue
            cmd = [sys.executable, str(HERE / "price_collector.py"), "--folder", str(folders[site])]
            if args.limit:
                cmd += ["--limit", str(args.limit)]
            procs[site] = subprocess.Popen(cmd, cwd=ROOT, stdout=(day / f"{site.lower()}.log").open("a"), stderr=subprocess.STDOUT)
        for site, proc in procs.items():
            code = proc.wait()
            if code != 0:
                summary["problems"].append(f"The collector ended with an error for {site} (see {site.lower()}.log).")

    for site in sites:
        done = read_today(folders[site], today)
        runs = [r for r in read_csv(folders[site] / "collector-runs.csv") if (r.get("Run ID") or "").startswith("run-" + today.replace("-", ""))]
        summary["sites"][site] = [
            {"retailer": name, "pages_on_list": pages, "prices_read_today": len(done.get(name, ())), "not_read": pages - len(done.get(name, ())),
             "stopped_early": "; ".join(sorted({r["Note"] or "yes" for r in runs if r["Retailer"] == name and r["Stopped early"] == "Yes"}))}
            for name, pages in planned(master, site).items()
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
