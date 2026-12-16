# Python price collector

A small Python program that reads product pages at retailers and keeps the prices in Excel. It works on its own —
the tracker app does not have to be running — and what it collects can be loaded into the tracker app as it is.

## What is in the folder

| File | What it is |
| --- | --- |
| `price_collector.py` | The program |
| `products-to-track.xlsx` | **You edit this.** Which retailers to visit (sheet *Retailers*) and which product pages to read (sheet *Products*) |
| `price-tracker.xlsx` | **You open this.** Rebuilt after every run: latest prices with unit prices, own brands against competitors, the full history, price changes, coverage, the run log and the problems |
| `price-history.csv` | The collector's record: one line per price it read. Lines are only ever added, never changed |
| `tracker-history.csv` | Prices the tracker app already held when the folder was prepared, so the workbook does not start empty. Reference only |
| `collector-runs.csv`, `collector-problems.csv` | What each run did, and every page that could not be read with the reason |
| `run-collector.bat` | Windows: double-click to run |

## Running it

1. Install Python 3.9 or newer from python.org (on Windows tick "Add Python to PATH" in the installer).
2. Once, install the two packages it needs:

   ```bash
   pip install requests openpyxl
   ```

3. Open `products-to-track.xlsx`, sheet *Retailers*, and write **Yes** under *Collect* for each retailer you want
   to visit. Writing Yes is your confirmation that you may collect prices from that site — check its terms of use.
4. Run it (Windows: double-click `run-collector.bat`):

   ```bash
   python price_collector.py
   ```

   A trial with a few pages per retailer:

   ```bash
   python price_collector.py --limit 20
   ```

5. Open `price-tracker.xlsx`. Close it again before the next run (Excel locks an open workbook; the collector then
   writes the new one beside it under another name and tells you).

To run it every day, schedule `run-collector.bat` with Windows Task Scheduler (or `python price_collector.py` with
cron on Mac or Linux). The computer has to be on at that time.

## The rules it keeps

- It only visits a retailer that is switched on in the *Retailers* sheet.
- It reads each site's `robots.txt` first and never requests a page that it rules out. A site whose `robots.txt`
  cannot be read is treated as closed.
- It says who it is (`PriceIntelligenceOS/1.0 (price monitoring)`), waits between pages (3 seconds unless the sheet
  says more, never less than 2) and leaves a site alone for the rest of the run after three pages in a row were
  refused or when the site asks it to slow down.
- It never tries to get past a verification page ("are you a human?").
- A page it cannot read is written to *Problems* with the reason. A price is never guessed, and an old price is
  never repeated as if it had been read again.

## What it can read

It reads what the page itself contains: the product data shops publish for search engines, price tags in the page
header and, for Nahdi and Lulu, the shop's own product record on the page — which adds the regular price and, at
Nahdi, the offer wording. Prices that only appear after the browser has run the page's JavaScript are not there.

When it was written (23 Nov 2026), tried from a cloud server:

| Retailer | Result |
| --- | --- |
| Nahdi Online (UAE, KSA) | Read: price, regular price, offer wording, stock, seller — identical to the tracker's stored prices for all 24 pages tried |
| Lulu Hypermarket | Read: price, regular price, stock. Five days earlier the same site refused an automated visit, so expect it to refuse sometimes |
| Amazon | Shows a "continue shopping" check page instead of the product. Not read. Amazon's conditions of use prohibit automated collection |
| Noon | Does not answer: even `robots.txt` cannot be read, so the site is treated as closed |

Results from your own computer and internet connection can differ; the *Run log* and *Problems* sheets say what
happened each time.

## Own brands against competitors

When the *Products* sheet marks products as **Own** and **Competitor**, the workbook compares them:

| Sheet | What it shows |
| --- | --- |
| *Charts* | Share of the range on offer, and the unit-price gap, own brands against competitors |
| *Own vs competitors* | Per market and product group (the *Category* column): share on offer, average discount, median unit price on both sides |
| *Group by brand*, *By brand and retailer* | The same per brand, with each competitor's median unit price set against the own brands' |
| *Group by pack size* | What own brands and competitors charge for the same pack size in each product group |
| *Head to head*, *Head to head by pack*, *Head to head products* | Only when the optional *Compare group* column names match-ups ("Vatika Florals vs Parachute Flora Jasmine"): the two ranges per retailer, the same pack sizes side by side, and every product behind the figures |
| *Coverage* | Per category and brand: product pages on the list and prices read, per retailer |

How the figures are made:

- **Unit price** is the price per 100 ml or per 100 g, worked out from the *Pack* column ("300 ml", "2 x 500 ml",
  "400 ml + 200 ml"). A pack without a volume or weight (a colour kit: "1 pkt") is compared per pack. Two sides are
  compared by the unit most of their listings share; millilitres are never set against grams.
- A product group holds different products, variants and pack sizes, so these are comparisons between ranges. Every
  comparison sheet says so in its first line. *Head to head by pack* is the closest to like for like.
- In *Own vs competitors* the gap in % stays empty where a side has fewer than 3 listings priced by that unit: one
  or two products are not a range. Both medians are still shown, with the number of listings behind each.
- Every line stays within one market and one currency. Prices are never converted or mixed.
- Only a price that was actually read counts. A brand without a product page has no figures; an optional *Brands*
  sheet in `products-to-track.xlsx` (columns *Category*, *Brand*, *Own / competitor*, *Note*) makes such brands
  appear in *Coverage* with "No product page on the list".

### Marketplaces: lines that are kept apart

A marketplace lists one product several times — once from its own stock, again from importers and other sellers
at a multiple of the price. Counted together, those repeats decide every median. Such offers therefore go on a
retailer line of their own ("Noon UAE (other sellers)"), and the optional column *In market comparisons* of the
*Retailers* sheet says **No** for that line:

- it is left out of the market-wide sheets — *Charts*, *Own vs competitors*, *Group by brand*, *Group by pack
  size*, *Brand summary* — and each of them names the lines it leaves out;
- it keeps its own lines in *By brand and retailer* and the head-to-head sheets, and every one of its prices stays
  in *Latest prices* and *Price history*.

Without the column every line counts, as before.

Prices that did not come from this collector — a data provider's results for a site that cannot be read directly —
can sit in the same record: every line names its source under *Collected by*, the first line of the workbook counts
the two kinds separately, and *Latest prices* shows the *Seller* where a marketplace names one.

## Adding products and retailers

- A new product page: add a row to the *Products* sheet with the retailer, brand, product and the full address of
  the page. The listing code can be any text that is unique in the list. Fill in *Own / competitor*, *Category* and
  *Pack* if the product should take part in the comparisons.
- A new retailer: add a row to the *Retailers* sheet (name, market, currency, the market's UTC offset, *Collect*,
  pause, and optionally *In market comparisons*) and its product pages to *Products*. Try it with
  `--retailer "Name" --limit 5` first.

## Loading the prices into the tracker app

*Data Collection Centre → Imports & manual entry → Import price history*, choose `price-history.csv`. The column
names are the ones the import understands, so the mapping is filled in for you; rows that are already in the tracker
are recognised and skipped. Do not import `tracker-history.csv`: the tracker already has those prices.

## The daily round

`collector/daily_refresh.py` does one full round in a single command: it writes today's product list from the
tracker's database, reads the retailers that can be read directly (Nahdi and Lulu by default, side by side), loads
the prices into the tracker with `node server/cli.ts import-prices`, and rebuilds the read-only public edition.

    python collector/daily_refresh.py --work <folder> --publish <checkout of gh-pages>

Run the same command again on the same day and it carries on where it stopped: pages already read that day
are left out. Retailers that are not named in `--sites` are not visited; their prices stay as old as they are and the monitor
shows that age. Pages that could not be read are reported, never filled in.

## For developers

`setup_from_tracker.py` prepares a folder from the tracker's database (the product list and `tracker-history.csv`):

```bash
python setup_from_tracker.py --db ../data/price-intelligence.db --folder ./my-prices
```

`briefs/` holds, per request, the scripts that turned a list of brands and product groups into the product list
(which pages were chosen, how they were grouped) — see `briefs/2026-12-dabur-vs-competitors/README.md`.

Tests:

```bash
python -m unittest discover -s collector
```
