"""
Assembles the folder that is handed over from the collection runs of the brief.

  * Every Nahdi product is classified again from the title read on its own page; pages that turn out not to be
    part of the brief (a make-up "palette", a henna shampoo) are left out.
  * Lulu products keep the brand, barcode and pack of the shop's own record.
  * The price facts of every kept page (time, prices, offer wording, title, address) are copied unchanged;
    the describing columns (brand, group, product, pack) come from the final product list.

    python finalize.py <work folder> <final folder> [run folder names …]

Without run folder names, every folder of the work folder that starts with "run-" is taken.
Writes products-to-track.xlsx (with the Brands sheet of the brief), price-history.csv, the run log, the problems
and the workbook into the final folder.
"""
import datetime as dt
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import nahdi_rules
import scope
from nahdi_rules import pack_from, tidy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import price_collector as pc

S, final = Path(sys.argv[1]), Path(sys.argv[2])
final.mkdir(parents=True, exist_ok=True)
RUNS = sys.argv[3:] or sorted(folder.name for folder in S.glob('run-*') if folder.is_dir())
RETAILERS = [('Nahdi Online UAE', 'AE', 'AED', 4), ('Nahdi Online KSA', 'SA', 'SAR', 3), ('Lulu Hypermarket UAE', 'AE', 'AED', 4), ('Lulu Hypermarket KSA', 'SA', 'SAR', 3)]

# ---- what the runs hold -----------------------------------------------------------------------
history, listed, runs, problems = [], {}, [], []
for run in RUNS:
    folder = S / run
    if not (folder / pc.WATCHLIST_FILE).exists():
        continue
    _, products = pc.read_watchlist(folder / pc.WATCHLIST_FILE)
    for p in products:
        listed.setdefault(p['code'], p)
    history += pc.read_csv(folder / pc.HISTORY_FILE)
    runs += pc.read_csv(folder / pc.RUNS_FILE)
    problems += pc.read_csv(folder / pc.PROBLEMS_FILE)
seen, unique = set(), []
for row in sorted(history, key=lambda r: r['Observed at']):
    key = (row['Listing code'], row['Observed at'])
    if key not in seen:
        seen.add(key)
        unique.append(row)
history = unique
title_of = {}
for row in history:
    title_of[row['Listing code']] = row['Title on page']
newest = max((row['Local date'] for row in history), default=dt.date.today().isoformat())
DAY = f"{dt.date.fromisoformat(newest).day} {dt.date.fromisoformat(newest):%b %Y}"  # the day the sites were read

lulu_records = {}
for market in ('ae', 'sa'):
    for line in (S / 'lulu' / f'lulu-{market}.records.jsonl').read_text(encoding='utf-8').split('\n'):
        if line.strip():
            record = json.loads(line)
            lulu_records[record['url']] = record

# ---- the final product list -------------------------------------------------------------------
kept, dropped = [], []
for code, p in listed.items():
    if p['retailer'].startswith('Nahdi'):
        title = tidy(title_of.get(code, ''))
        slug = nahdi_rules.slug_name(p['url'])
        brand, group = nahdi_rules.classify(title, slug)
        if not (brand and group):
            dropped.append((p['retailer'], p['brand'], p['category'], title or slug))
            continue
        name = title or p['product']
        pack = pack_from(title) or pack_from(tidy(slug))
        compare = scope.head_to_head(brand, group, title or slug) or ''  # the title on the page says which range it is
        gtin = ''
    else:
        record = lulu_records[p['url']]
        brand, group = scope.classify(record['name'], record['brand'], record['product_type'])
        if not (brand and group):
            dropped.append((p['retailer'], p['brand'], p['category'], record['name']))
            continue
        name, pack, gtin = tidy(record['name']), record['content'], record['ean']
        compare = scope.head_to_head(brand, group, record['name']) or ''
    kept.append({**p, 'brand': brand, 'ownership': 'Own' if brand in scope.OWN_BRANDS else 'Competitor', 'category': group, 'product': name, 'pack': pack, 'gtin': gtin, 'compare': compare})

order = {name: i for i, (name, *_rest) in enumerate(RETAILERS)}
kept.sort(key=lambda p: (order[p['retailer']], scope.GROUPS.index(p['category']), p['ownership'] != 'Own', p['brand'], p['product']))
by_code = {p['code']: p for p in kept}

# ---- the brief: which brands were asked for in which group --------------------------------------
found_pairs = Counter((p['category'], p['brand']) for p in kept)
NOT_LISTED = f'Not listed at Nahdi or Lulu (UAE and KSA) when the sites were read on {DAY}.'
NOTES = {
    ('Body wash', 'Cosmo'): f'No Cosmo body wash at Nahdi or Lulu on {DAY}. Lulu UAE lists Cosmo only with kids’ hair products.',
    ('Shampoo hair colour', 'Cosmo'): f'No Cosmo colour shampoo at Nahdi or Lulu on {DAY}.',
    ('Hair oil', 'Gisou'): f'No Gisou hair oil at Nahdi or Lulu on {DAY} (Nahdi lists Gisou lip oils only).',
    ('Hair oil', 'Ekmiveda (as written)'): 'No brand of this name at Nahdi or Lulu. Please confirm the spelling of the brand.',
    ('Hair oil', 'Vatika Jawaher (named range)'): f'No product named Jawaher at Nahdi or Lulu on {DAY}. The Parachute Advansed oils with Biotin, Keratin and Vitamin E are listed under the head-to-head of this name, without a Vatika side.',
    ('Hair oil', 'Vatika Sampanna (named range)'): f'No product named Sampanna at Nahdi or Lulu on {DAY}. Parachute Sampoorna is listed under the head-to-head of this name, without a Vatika side.',
    ('Hair wax', 'Vatika'): 'The Vatika products found are hair wax in jars; no wax stick is listed at Nahdi or Lulu.',
}
brief = []
for group in scope.GROUPS:
    brief.append((group, 'Vatika', 'Own'))
    if group == 'Hair oil':
        brief += [(group, 'Dabur Amla', 'Own'), (group, 'Vatika Jawaher (named range)', 'Own'), (group, 'Vatika Sampanna (named range)', 'Own')]
    for brand, groups in scope.SCOPE.items():
        if group in groups:
            brief.append((group, brand, 'Competitor'))

# ---- products-to-track.xlsx --------------------------------------------------------------------
wb = Workbook()
wb.remove(wb.active)
readme = wb.create_sheet('Read me')
readme.column_dimensions['A'].width = 125
for line in [
    f'Products to track — Dabur ranges against the competitor brands of the request of {DAY}',
    '',
    'Retailers sheet: one row per retailer site. The collector only visits a retailer whose “Collect” cell says Yes. Nahdi and Lulu are switched on',
    f'because this list was collected from them on {DAY}; write No to stop. The collector follows each site’s robots.txt and waits between pages.',
    '',
    'Products sheet: one row per product page. “Category” is the product group of the request, “Compare group” the named Vatika – Parachute match-up.',
    'Add rows for new products, or set “Track” to No to stop following one. The collector never changes this file.',
    '',
    'Brands sheet: the brands asked for in each group — including those for which no product page was found. The workbook’s Coverage sheet uses it.',
    '',
    'How products were put into groups',
    '  • Nahdi: from the title read on each product page. Lulu: from the shop’s own brand, product type, barcode and pack fields.',
    '  • Leave-in cream = leave-in / leave-on creams and oil replacements. Hair cream = styling hair creams.',
    '  • Curls range = every product of a curl range (shampoo, conditioner, cream, gel); all Cantu products.',
    '  • Hair food = products named hair food, and Palmer’s hair creams in jars (Nahdi names its Hair Food Formula “Palmers Hair Cream”).',
    '  • Kit hair colour = cream colour kits; Powder hair colour = henna powders; Shampoo hair colour = colour shampoos.',
    '  • Hair wax = hair wax in jars (no wax stick is listed at these retailers).',
    '  • Head-to-heads: every Vatika hair oil belongs to the enriched hair oil range unless it is a jasmine / floral one; Parachute Advansed coconut hair oils',
    '    are its enriched range, those with Biotin, Keratin or Vitamin E form the “Jawaher” match-up; Parachute Amla, Gold, Lite and plain coconut oil belong to none.',
    '  • Dabur Amla’s small “Snake Oil” bottles (heat protect, split end seal, repair therapy) are counted as serums.',
    '  • Not included because they are not on the list: shampoos and conditioners outside curl ranges, hair masks, hot oil treatments, Vatika hair mayonnaise,',
    '    plain (virgin) coconut oil, L’Oréal Professionnel (salon range), brushes and other accessories.',
]:
    readme.append([line])
readme['A1'].font = Font(bold=True, size=13)
readme['A11'].font = Font(bold=True)


def sheet(title, headers, widths):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for i, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
        cell = ws.cell(row=1, column=i)
        cell.font = Font(bold=True)
        cell.fill = PatternFill('solid', fgColor='E9E7E0')
        cell.alignment = Alignment(vertical='top', wrap_text=True)
    ws.freeze_panes = 'A2'
    return ws


rs = sheet('Retailers', ['Retailer', 'Market', 'Currency', 'UTC offset (hours)', 'Collect', 'Pause (seconds)', 'Listings', 'Note'], [26, 9, 10, 12, 10, 12, 10, 90])
for name, market, currency, offset in RETAILERS:
    rs.append([name, market, currency, offset, 'Yes', 3, sum(1 for p in kept if p['retailer'] == name), f'Collected on {DAY} for this list. Write No under “Collect” to stop visiting this site.'])
ps = sheet('Products', ['Listing code', 'Retailer', 'Market', 'Currency', 'Brand', 'Own / competitor', 'Category', 'Product', 'Pack', 'Barcode', 'Product page', 'Track', 'Compare group'],
           [16, 24, 8, 9, 16, 13, 20, 64, 14, 16, 70, 7, 60])
for p in kept:
    ps.append([p['code'], p['retailer'], p['market'], p['currency'], p['brand'], p['ownership'], p['category'], p['product'], p['pack'], p['gtin'], p['url'], 'Yes', p['compare']])
ps.auto_filter.ref = f'A1:M{len(kept) + 1}'
bs = sheet('Brands', ['Category', 'Brand', 'Own / competitor', 'Note'], [24, 30, 14, 120])
for group, brand, ownership in brief:
    note = NOTES.get((group, brand), '')
    if not note and not found_pairs.get((group, brand)):
        note = NOT_LISTED if ownership == 'Competitor' else f'No Vatika product of this group at Nahdi or Lulu on {DAY}.'
    bs.append([group, brand, ownership, note])
wb.save(final / pc.WATCHLIST_FILE)

# ---- the record, the run log and the problems ---------------------------------------------------
for name in (pc.HISTORY_FILE, pc.RUNS_FILE, pc.PROBLEMS_FILE):
    (final / name).unlink(missing_ok=True)
rows = []
for row in history:
    p = by_code.get(row['Listing code'])
    if p is None:
        continue
    rows.append({**row, 'Brand': p['brand'], 'Own / competitor': p['ownership'], 'Category': p['category'], 'Product name': p['product'], 'Pack': p['pack'], 'GTIN': p['gtin']})
pc.append_history(final / pc.HISTORY_FILE, rows)
pc.append_csv(final / pc.RUNS_FILE, pc.RUN_COLUMNS, sorted(runs, key=lambda r: r['Started at']))
pc.append_csv(final / pc.PROBLEMS_FILE, pc.PROBLEM_COLUMNS, [
    {**q, 'Brand': by_code[q['Listing code']]['brand'], 'Product name': by_code[q['Listing code']]['product']} for q in problems if q['Listing code'] in by_code
])
target = pc.build_workbook(final)

# ---- what came out --------------------------------------------------------------------------------
priced = {row['Listing code'] for row in rows}
print(f'pages on the final list: {len(kept)}; with a price: {len(priced & set(by_code))}; price checks kept: {len(rows)}; left out as not on the list: {len(dropped)}')
print('left out, by first grouping:', Counter((d[0].split()[0], d[1], d[2]) for d in dropped).most_common(12))
per = defaultdict(Counter)
for p in kept:
    per[p['retailer']]['pages'] += 1
    per[p['retailer']]['priced'] += p['code'] in priced
for name in order:
    print(f'  {name}: {per[name]["priced"]} of {per[name]["pages"]} pages with a price')
print('runs:', [(r['Retailer'], r['Pages planned'], r['Prices stored'], r['Not read'], r['Stopped early']) for r in runs])
print('problems:', Counter(q['What happened'] for q in problems if q['Listing code'] in by_code))

# Lulu: the product page against the shop's category listing, read the same day — two readings of the same record
same = differ = regular_same = regular_differ = 0
examples = []
latest = {row['Listing code']: row for row in rows}
for p in kept:
    if not p['retailer'].startswith('Lulu') or p['code'] not in latest:
        continue
    record, row = lulu_records[p['url']], latest[p['code']]
    listed, listed_regular = float(record['price']), float(record['retail_price'] or 0)
    if abs(listed - float(row['Current price'])) < 0.005:
        same += 1
        on_page = float(row['Regular price']) if row['Regular price'] else None
        expected = listed_regular if listed_regular > listed + 0.005 else None
        if (on_page is None) == (expected is None) and (on_page is None or abs(on_page - expected) < 0.005):
            regular_same += 1
        else:
            regular_differ += 1
    else:
        differ += 1
        examples.append((p['product'][:50], record['price'], row['Current price']))
print(f'Lulu: product page and category listing agree on {same} prices, differ on {differ}', examples[:6])
print(f'Lulu: of the {same} that agree, the regular price agrees for {regular_same} and differs for {regular_differ}')
print('workbook:', target)
