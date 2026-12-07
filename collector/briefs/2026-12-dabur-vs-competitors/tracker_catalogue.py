"""
Writes the file with which the tracker app takes in the prices of the brief:

    python tracker_catalogue.py <final folder> <tracker database> <out folder> [--provider <work folder>/provider]
    node server/cli.ts load-catalogue <out folder>/dabur-vs-competitors-2026-12-02.json --update-products

The tracker database is only read. What goes into the file:

  * Regular offers only. A retailer line that is kept apart in the product list ("In market comparisons" = No: a
    marketplace's imports and other sellers) is not loaded — the tracker has no way to keep such offers out of its
    market-wide figures, and they would decide every average there. They stay in the collector's record.
  * A listing the tracker already follows (same retailer, same item id) only receives its new price.
  * A new listing is joined to a product on stated evidence, strongest first: the same barcode; the same item id
    on the retailer's other country site; the same brand, product group, product type, pack and name words at
    another retailer, when that is unambiguous. Everything else becomes a product of its own. Two products the
    tracker already holds are never merged.
  * The twelve product groups of the brief become the tracker's subcategories. Products already on record that
    belong to one of the groups are filed under it; nothing else about them changes.
"""
import collections
import csv
import datetime as dt
import gzip
import json
import re
import shutil
import sqlite3
import sys
import unicodedata
from pathlib import Path

import scope

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import price_collector as pc

DAY = '2 Dec 2026'
LABEL = f'Dabur ranges against named competitors — prices of {DAY} (Python collector and data provider)'
CHAIN = {'Amazon.ae': 'amazon', 'Amazon.sa': 'amazon', 'Noon UAE': 'noon', 'Noon KSA': 'noon', 'Lulu Hypermarket UAE': 'lulu', 'Lulu Hypermarket KSA': 'lulu',
         'Nahdi Online UAE': 'nahdi', 'Nahdi Online KSA': 'nahdi'}
WEBSITE = {'Amazon.ae': 'https://www.amazon.ae', 'Amazon.sa': 'https://www.amazon.sa', 'Noon UAE': 'https://www.noon.com/uae-en/', 'Noon KSA': 'https://www.noon.com/saudi-en/',
           'Lulu Hypermarket UAE': 'https://gcc.luluhypermarket.com/en-ae', 'Lulu Hypermarket KSA': 'https://gcc.luluhypermarket.com/en-sa',
           'Nahdi Online UAE': 'https://www.nahdionline.com/en-ae', 'Nahdi Online KSA': 'https://www.nahdionline.com/en-sa'}
READ_BY_COLLECTOR = {'lulu', 'nahdi'}
ID_LABEL = {'amazon': 'Amazon ASIN', 'noon': 'Noon SKU', 'lulu': 'Lulu article number', 'nahdi': 'Nahdi article number'}
TITLE_RANK = {'lulu': 0, 'nahdi': 1, 'amazon': 2, 'noon': 3}
# the brief's product group -> (category, subcategory) in the tracker; "Hair Cream" and "Hair Oil" exist there already
GROUPS = {
    'Body wash': ('Body Care', 'Body Wash'), 'Hair cream': ('Hair Care', 'Hair Cream'), 'Leave-in cream': ('Hair Care', 'Leave-in Cream'),
    'Hair serum': ('Hair Care', 'Hair Serum'), 'Curls range': ('Hair Care', 'Curls Range'), 'Hair food': ('Hair Care', 'Hair Food'),
    'Powder hair colour': ('Hair Care', 'Powder Hair Colour'), 'Shampoo hair colour': ('Hair Care', 'Shampoo Hair Colour'),
    'Kit hair colour': ('Hair Care', 'Kit Hair Colour'), 'Hair gel': ('Hair Care', 'Hair Gel'), 'Hair wax': ('Hair Care', 'Hair Wax'), 'Hair oil': ('Hair Care', 'Hair Oil'),
}
# A product on record that has no new price is filed under a group only when every one of its listings says so and
# the move is one of these: out of a subcategory the brief splits up or renames. Nothing is moved into or out of "Hair Oil"
# on the strength of an old title alone ("Hammam Zaith Onion Oil" is a hot-oil treatment, not a hair oil).
MAY_COME_FROM = {
    'Hair cream': {'Hair Styling', 'Hair Treatment'}, 'Leave-in cream': {'Hair Cream', 'Hair Treatment', 'Conditioner'}, 'Hair serum': {'Hair Treatment', 'Hair Styling'},
    'Curls range': {'Shampoo', 'Conditioner', 'Hair Cream', 'Hair Styling', 'Hair Treatment'}, 'Hair food': {'Hair Cream', 'Hair Treatment', 'Hair Styling'},
    'Powder hair colour': {'Hair Colour'}, 'Shampoo hair colour': {'Hair Colour', 'Shampoo'}, 'Kit hair colour': {'Hair Colour'}, 'Hair gel': {'Hair Styling'},
    'Hair wax': {'Hair Styling'}, 'Hair oil': set(), 'Body wash': set(),
}
BRAND_NAME = {'Ekmiveda (as written)': 'Ekmiveda'}  # how a brand of the brief is called in the tracker
DABUR_FAMILY = {'Vatika', 'Dabur Amla', 'Dabur', 'Dabur Herbal'}
AVAILABILITY = {'in stock': 'in_stock', 'limited stock': 'limited', 'out of stock': 'out_of_stock'}
CONFIDENCE = {'high': 0.9, 'medium': 0.7, 'low': 0.4}  # the tracker's own reading of these words (Import price history)


# ---------------------------------------------------------------------------------------------- packs
def pack_of(text):
    """(unit, amount, count) of a pack such as "2 x 300 ml"; None when it states no single size ("1 pkt", "300 ml + 170 ml")."""
    low = str(text or '').lower().replace(',', '.')
    parts = pc.PACK_PART.findall(low)
    if len(parts) != 1 or '+' in low:
        return None
    count, amount, unit = parts[0]
    unit, factor = pc.PACK_UNITS[unit]
    return unit, round(float(amount) * factor, 2), int(count) if count else 1


def pack_of_product(size, unit, count):
    if not size or not unit or unit == 'unit':
        return None
    factor = {'ml': 1, 'l': 1000, 'g': 1, 'kg': 1000}[unit]
    return ('ml' if unit in ('ml', 'l') else 'g'), round(float(size) * factor, 2), int(count or 1)


def packs_compatible(a, b):
    """True unless both packs are known and differ."""
    if a is None or b is None:
        return True
    return a[0] == b[0] and a[2] == b[2] and abs(a[1] - b[1]) <= 0.011 * max(a[1], b[1])


# ---------------------------------------------------------------------------------------------- name words
STOP = set('''the and with for of in by to a an from on per new x plus
ml l g kg gm gms pack pcs pc piece pieces value twin size bottle tube promo offer free
shampoo conditioner hair oil cream'''.split())
SIZE_RE = re.compile(r'(?:\d+\s*[x×*]\s*)?\d+(?:\.\d+)?\s*-?\s*(?:ml|ltrs?|litres?|liters?|lt|l|grams?|gms?|gm|kg|g)\b(?:\s*[x×*]\s*\d+)?', re.I)
PACK_RE = re.compile(r'pack of \d+|\b\d+\s*[- ]?(?:pack|pcs|pc|pieces|piece)\b|\(\s*\)', re.I)
COMPOUNDS = [(r'hair\s*-?\s*fall', 'hairfall'), (r'anti\s*-?\s*dandruff', 'antidandruff'), (r'anti\s*-?\s*hairfall', 'antihairfall'), (r'leave\s*-?\s*on', 'leaveon'),
             (r'leave\s*-?\s*in', 'leavein'), (r'oil\s+replacement', 'oilreplacement'), (r'hot\s+oil', 'hotoil'), (r'black\s*-?\s*seed', 'blackseed'),
             (r'hammam\s+zai(?:th|t)\b', 'hammamzaith'), (r'colou?r', 'color'), (r'body\s*-?\s*wash', 'bodywash'), (r'shower\s*-?\s*gel', 'showergel')]
HEAD_CUT = re.compile(r'\s*\|\s*|\s[-–—]\s|,|:|\(')
CLEAN_TITLES = {'lulu', 'nahdi'}  # the shops' own titles: they name brand, variant and size; a marketplace title is written by a seller


def head_of(title, chain):
    """The product name at the start of a long marketplace title (before the first separator)."""
    if chain in CLEAN_TITLES:
        return title
    cut = HEAD_CUT.split(title, maxsplit=1)[0].strip()
    return cut if len(cut.split()) >= 3 else title


def words(title, brand_words):
    text = unicodedata.normalize('NFKD', title).lower()
    text = re.sub(r'[̀-ͯ]', '', text)
    text = re.sub(r'pro[- ]?v\b', ' ', text)
    for pattern, joined in COMPOUNDS:
        text = re.sub(pattern, joined, text)
    text = re.sub(r'\b([23])\s*-?\s*in\s*-?\s*1\b', r'\1in1', text)
    text = PACK_RE.sub(' ', SIZE_RE.sub(' ', text))
    text = re.sub(r"['’`]", '', text)
    out = []
    for token in re.sub(r'[^a-z0-9]+', ' ', text).split():
        if token in STOP or token in brand_words or (len(token) < 2 and not token.isdigit()):
            continue
        token = token[:-1] if len(token) >= 4 and token.endswith('s') and not token.endswith('ss') else token
        if token not in out:
            out.append(token)
    return out


def one_edit(a, b):
    if abs(len(a) - len(b)) > 1:
        return False
    i = j = edits = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i, j = i + 1, j + 1
            continue
        edits += 1
        if edits > 1:
            return False
        if len(a) > len(b):
            i += 1
        elif len(b) > len(a):
            j += 1
        else:
            i, j = i + 1, j + 1
    return edits + (len(a) - i) + (len(b) - j) <= 1


def covers(hay, needles):
    """Every needle finds a partner of its own in the hay (a spelling slip of one letter in a long word is allowed)."""
    used = [False] * len(hay)
    for word in needles:
        hit = next((i for i, other in enumerate(hay) if not used[i] and (word == other or (len(word) >= 5 and len(other) >= 5 and one_edit(word, other)))), None)
        if hit is None:
            return False
        used[hit] = True
    return True


def same_words(a, b):
    """Every name word of each side is present on the other side — nothing extra, nothing missing."""
    return bool(a) and len(a) == len(b) and covers(b, a)


def same_name(a, b):
    """
    Whether two listings at different retailers carry the same product name.

    Two shop titles, or two seller titles, have to agree word for word. A seller title puts the variant after its
    first comma ("LUX Delicate Fragrance Body Wash, Soft Rose, …"), so its opening words alone say too little: against
    a shop title, the opening words must all be in the shop's name and the shop's name must be in the whole seller title.
    """
    shop_a, shop_b = a['chain'] in CLEAN_TITLES, b['chain'] in CLEAN_TITLES
    if shop_a == shop_b:
        return same_words(a['words'], b['words'])
    shop, seller = (a, b) if shop_a else (b, a)
    return len(seller['head']) >= 2 and covers(shop['words'], seller['head']) and covers(seller['words'], shop['words'])


# ---------------------------------------------------------------------------------------------- reading
def read_final(folder: Path):
    retailers, products = pc.read_watchlist(folder / pc.WATCHLIST_FILE)
    latest = {}
    for row in pc.read_csv(folder / pc.HISTORY_FILE):
        if row['Listing code'] not in latest or row['Observed at'] >= latest[row['Listing code']]['Observed at']:
            latest[row['Listing code']] = row
    return retailers, [p for p in products if p['code'] in latest], latest


def read_tracker(path: Path):
    db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    listings = [dict(r) for r in db.execute(
        '''SELECT l.id, r.name AS retailer, m.code AS market, l.external_id, l.url, l.title, l.gtin, l.product_id, l.is_active,
                  (SELECT o.seller_name FROM listing_state s JOIN price_observations o ON o.id = s.latest_obs_id WHERE s.listing_id = l.id) AS seller
           FROM retailer_listings l JOIN retailers r ON r.id = l.retailer_id JOIN markets m ON m.id = r.market_id
           WHERE l.is_demo = 0 AND l.external_id IS NOT NULL''')]
    products = {r['id']: dict(r) for r in db.execute(
        '''SELECT p.id, p.name, b.name AS brand, b.ownership, b.manufacturer, c.name AS category, sc.name AS subcategory, p.gtin, p.pack_size, p.pack_unit,
                  p.units_per_pack, p.description, p.status
           FROM products p JOIN brands b ON b.id = p.brand_id JOIN categories c ON c.id = p.category_id LEFT JOIN categories sc ON sc.id = p.subcategory_id
           WHERE p.is_demo = 0''')}
    brands = {r['name']: r['ownership'] for r in db.execute('SELECT name, ownership FROM brands')}
    retailers = {r['name']: r['market'] for r in db.execute('SELECT r.name, m.code AS market FROM retailers r JOIN markets m ON m.id = r.market_id')}
    db.close()
    return listings, products, brands, retailers


def gtins_of(text):
    return [code for code in re.split(r'[,\s;]+', str(text or '')) if re.fullmatch(r'\d{8,14}', code)]


def brief_group(brand, name):
    """The group of the brief a product name belongs to, for a brand of the brief; None otherwise."""
    key = next((b for b, shown in BRAND_NAME.items() if shown == brand), brand)
    allowed = scope.GROUPS if key in scope.OWN_BRANDS else scope.SCOPE.get(key)
    if not allowed:
        return None
    fits = scope.groups_of(key, name)
    for group in fits:
        if group in allowed:
            return group
    if 'Leave-in cream' in fits and 'Hair cream' in allowed:
        return 'Hair cream'
    if 'Hair cream' in fits and 'Leave-in cream' in allowed and 'Hair cream' not in allowed:
        return 'Leave-in cream'
    return None


# ---------------------------------------------------------------------------------------------- product names
# how a brand's own name is spelled in titles, where that is not simply the brand name (a sub-brand such as "Elvive" does not count)
OWN_NAME = {"L'Oréal": r"l ?'?or[eé]al", "Johnson's": r"johnson'?s?", "Palmer's": r"palmer'?s", 'Indē Wild': r'ind[eē] ?wild', 'Lifebuoy': r'lifebuoy|lifebouy'}


def product_name(row, whole=False):
    """
    Catalogue name: the listing's name without the pack size, cut at the first separator of a marketplace title (plus
    its variant), with the brand in front when it is missing. `whole` keeps the whole title, for names that would
    otherwise be shared by several products.
    """
    name = row['name']
    if whole:
        name = re.sub(r'\s*[|]\s*', ', ', name)
        name = name if len(name) <= 140 else name[:140].rsplit(' ', 1)[0].rstrip(' ,-–')
    elif row['chain'] not in CLEAN_TITLES:
        pieces = [piece.strip(' )') for piece in HEAD_CUT.split(name)]
        head = pieces[0]
        if len(head.split()) >= 3:
            name = head
            # "LUX Delicate Fragrance Body Wash, Soft Rose, 2x Moisturizing Essence …": the short piece after the product name is its variant
            variant = next((piece for piece in pieces[1:] if piece and SIZE_RE.sub('', PACK_RE.sub('', piece)).strip(' ,-')), '')
            # a claim carries a figure ("2x Moisturizing Essence", "24H Fragrance"); so does a hair-colour shade ("7U Blonde"), which is a variant
            shade = 'colour' in (row.get('group') or '').lower() and not re.search(r'\d\s*(?:%|x\b|h\b|hours?|days?|min)', variant, re.I)
            if len(head.split()) <= 8 and variant and len(variant.split()) <= 5 and len(variant) <= 40 and (shade or not re.search(r'\d', variant)):
                name = f'{head}, {variant}'
    name = re.sub(r'\s*[-–,|]?\s*\(?\s*(?:\d+\s*[x×*]\s*)?\d+(?:\.\d+)?\s*-?\s*(?:ml|ltrs?|litres?|liters?|lt|l|grams?|gms?|gm|kg|g)\b\.?(?:\s*[x×*]\s*\d+)?\s*\)?', ' ', name, flags=re.I)
    name = re.sub(r'\s*[-–,|]?\s*\(?\s*(?:pack of \d+|\d+\s*[- ]?(?:pcs|pc|pieces|piece))\s*\)?', ' ', name, flags=re.I)
    name = re.sub(r'\s+', ' ', name).strip(' -–,|/+&')
    name = name.lstrip('"\'([{ ').rstrip('"\' ')
    if name.isupper():
        name = name.title()
    if name.upper().startswith(row['brand'].upper() + ' '):
        name = row['brand'] + name[len(row['brand']):]  # "NIVEA MEN Shower Gel" → "Nivea MEN Shower Gel"
    key = next((b for b, shown in BRAND_NAME.items() if shown == row['brand']), row['brand'])
    own_name = OWN_NAME.get(row['brand'], re.escape(row['brand'].lower()))
    named = re.search(rf"\b(?:{own_name})\b", scope.clean(name)) or row['brand'].lower() in name.lower()
    if not named:
        words_of_brand = row['brand'].split()
        if len(words_of_brand) > 1 and name.lower().startswith(words_of_brand[-1].lower() + ' '):
            name = f"{' '.join(words_of_brand[:-1])} {name}"  # "Dabur Amla" + "Amla Kids Hair Oil"
        elif not (row['brand'] == 'Dabur' and 'dabur' in name.lower()):
            name = f"{row['brand']} {name}"
    return name[:200] or row['brand']


# ---------------------------------------------------------------------------------------------- main
def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    final, tracker, out = Path(args[0]), Path(args[1]), Path(args[2])
    provider = Path(sys.argv[sys.argv.index('--provider') + 1]) if '--provider' in sys.argv else None
    (out / 'evidence').mkdir(parents=True, exist_ok=True)

    lines, listed, latest = read_final(final)
    old_listings, old_products, old_brands, old_retailers = read_tracker(tracker)
    counted = {name for name, line in lines.items() if line['in_market']}
    apart = sorted(set(lines) - counted)
    unknown = sorted(counted - set(CHAIN))
    if unknown:
        raise SystemExit(f'Retailer lines without a tracker retailer: {unknown}')

    brand_words = set()
    for brand in [*scope.BRAND_WORDS, *old_brands]:
        brand_words |= set(re.sub(r'[^a-z0-9]+', ' ', unicodedata.normalize('NFKD', brand).lower()).split())
    brand_words |= {'loreal', 'paris', 'schwarzkopf', 'johnsons', 'palmers'}

    # ---- the rows: every regular offer of the brief, and every listing the tracker already follows -------------------
    rows = []
    for p in listed:
        if p['retailer'] not in counted:
            continue
        last = latest[p['code']]
        brand = BRAND_NAME.get(p['brand'], p['brand'])
        rows.append({
            'new': True, 'retailer': p['retailer'], 'market': p['market'], 'chain': CHAIN[p['retailer']], 'item_id': p['code'].split('-', 1)[1], 'title': last['Title on page'] or p['product'],
            'name': p['product'], 'brand': brand, 'family': 'Dabur' if brand in DABUR_FAMILY else brand, 'ownership': 'own' if p['ownership'] == 'Own' else 'competitor',
            'group': p['category'], 'pack_text': p['pack'], 'pack': pack_of(p['pack']), 'gtins': gtins_of(p['gtin']), 'url': p['url'], 'last': last, 'product_id': None,
        })
    for l in old_listings:
        p = old_products.get(l['product_id']) if l['product_id'] else None
        if not p or l['retailer'] not in CHAIN:
            continue
        rows.append({
            'new': False, 'retailer': l['retailer'], 'market': l['market'], 'chain': CHAIN[l['retailer']], 'item_id': l['external_id'], 'title': l['title'] or p['name'], 'name': p['name'],
            'brand': p['brand'], 'family': 'Dabur' if p['brand'] in DABUR_FAMILY else p['brand'], 'ownership': p['ownership'], 'group': brief_group(p['brand'], l['title'] or p['name']),
            'pack_text': '', 'pack': pack_of_product(p['pack_size'], p['pack_unit'], p['units_per_pack']), 'gtins': gtins_of(f"{l['gtin'] or ''} {p['gtin'] or ''}"), 'url': l['url'],
            'last': None, 'product_id': l['product_id'], 'listing_id': l['id'], 'is_active': l['is_active'], 'seller': l['seller'],
        })
    for i, r in enumerate(rows):
        r['idx'] = i
        r['kind'] = scope.kind_of(r['title'], None, next((b for b, shown in BRAND_NAME.items() if shown == r['brand']), r['brand']))
        r['words'] = words(r['title'], brand_words)
        r['head'] = words(head_of(r['title'], r['chain']), brand_words)

    # ---- joining, on evidence ------------------------------------------------------------------------------------
    parent = list(range(len(rows)))
    anchor = {r['idx']: r['product_id'] for r in rows if r['product_id']}  # root -> the product on record its group holds

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    refused = collections.Counter()
    basis = {}

    def union(a, b, kind, text):
        ra, rb = find(a), find(b)
        if ra == rb:
            return True
        pa, pb = anchor.get(ra), anchor.get(rb)
        if pa and pb and pa != pb:
            refused['would merge two products already on record (left apart)'] += 1
            return False
        root, child = (ra, rb) if ra < rb else (rb, ra)
        parent[child] = root
        if pa or pb:
            anchor[root] = pa or pb
        for idx in (a, b):
            if rows[idx]['new']:
                basis.setdefault(idx, (kind, text))
        return True

    by_product = collections.defaultdict(list)
    for r in rows:
        if r['product_id']:
            by_product[r['product_id']].append(r['idx'])
    for members in by_product.values():
        for other in members[1:]:
            parent[find(other)] = find(members[0])
    for root, product in list(anchor.items()):
        anchor[find(root)] = product

    # 0. the same listing: same retailer, same item id
    known = {(r['retailer'], r['item_id'].lower()): r for r in rows if not r['new']}
    for r in rows:
        if r['new']:
            same = known.get((r['retailer'], r['item_id'].lower()))
            if same:
                r['existing'] = same
                union(same['idx'], r['idx'], 'listing', 'The tracker already follows this listing')

    # 1. the same barcode
    by_gtin = collections.defaultdict(list)
    for r in rows:
        for code in r['gtins']:
            by_gtin[code.lstrip('0')].append(r)
    for code, group in by_gtin.items():
        first = group[0]
        for other in group[1:]:
            if not (first['new'] or other['new']):
                continue
            if other['family'] != first['family']:
                refused['barcode shared by different brands (not joined)'] += 1
            elif not packs_compatible(first['pack'], other['pack']):
                refused['barcode shared by different pack sizes (not joined)'] += 1
            else:
                union(first['idx'], other['idx'], 'barcode', f'Barcode (GTIN {code}) is identical')

    # 2. the same item id on the retailer's other country site
    by_item = collections.defaultdict(list)
    for r in rows:
        by_item[(r['chain'], r['item_id'].lower())].append(r)
    for (chain, _), group in by_item.items():
        first = group[0]
        for other in group[1:]:
            if not (first['new'] or other['new']) or other['retailer'] == first['retailer']:
                continue
            if other['family'] != first['family'] or not packs_compatible(first['pack'], other['pack']):
                refused["same item id on the retailer's two sites but brand or pack differ (not joined)"] += 1
            else:
                union(first['idx'], other['idx'], 'item_id', f"Same {ID_LABEL[chain]} ({other['item_id']}) on the retailer's other country site")

    # 3. the same brand, product group, product type, pack and name words at another retailer — only when that is unambiguous
    blocks = collections.defaultdict(list)
    for r in rows:
        if r['pack'] is None or len(r['words']) < 2 or not r['group']:
            continue
        blocks[(r['family'], r['group'], r['kind'], r['pack'])].append(r)
    edges = []
    for block in blocks.values():
        for i in range(len(block)):
            for j in range(i + 1, len(block)):
                a, b = block[i], block[j]
                if not (a['new'] or b['new']) or a['retailer'] == b['retailer'] or find(a['idx']) == find(b['idx']):
                    continue  # two different listings of one retailer are different offers until a person says otherwise
                if same_name(a, b):
                    edges.append((a['idx'], b['idx']))
    graph = collections.defaultdict(set)
    for a, b in edges:
        graph[find(a)].add(find(b))
        graph[find(b)].add(find(a))
    members_of = collections.defaultdict(list)
    for r in rows:
        members_of[find(r['idx'])].append(r)
    seen, name_joins, ambiguous = set(), 0, []
    for start in list(graph):
        if start in seen:
            continue
        component, stack = [], [start]
        while stack:
            g = stack.pop()
            if g not in seen:
                seen.add(g)
                component.append(g)
                stack.extend(graph[g] - seen)
        involved = [r for g in component for r in members_of[g]]
        on_record = {anchor[g] for g in component if g in anchor}
        barcodes = {g for g in component if any(r['gtins'] for r in members_of[g])}
        brands = {r['brand'] for r in involved if r['brand'] != 'Dabur'}
        per_retailer = collections.Counter(retailer for g in component for retailer in {r['retailer'] for r in members_of[g]})
        if len(on_record) > 1 or len(barcodes) > 1 or len(brands) > 1 or max(per_retailer.values()) > 1:
            ambiguous.append([f"{r['retailer'][:9]} | {r['title'][:70]}" for r in involved[:4]])
            continue
        first = min(component)
        named_after = members_of[first][0]
        for g in component:
            if g != first and union(named_after['idx'], members_of[g][0]['idx'], 'name',
                                    f"Same brand, product group, pack size and name words as \"{named_after['title'][:90]}\" ({named_after['retailer']})"):
                name_joins += 1

    # ---- products ----------------------------------------------------------------------------------------------------
    groups = collections.defaultdict(list)
    for r in rows:
        groups[find(r['idx'])].append(r)
    products, listings, moved, kept_where, renamed_brand, filled_pack = [], [], collections.Counter(), collections.Counter(), collections.Counter(), 0
    named_from = {}
    new_count = 0
    for root in sorted(groups):
        group = groups[root]
        fresh = [r for r in group if r['new']]
        on_record = anchor.get(find(root))
        chosen = collections.Counter(r['group'] for r in sorted(fresh, key=lambda r: TITLE_RANK[r['chain']])).most_common(1)[0][0] if fresh else None
        if on_record:
            p = old_products[on_record]
            said = {r['group'] for r in group if not r['new']}
            target = chosen or (next(iter(said)) if len(said) == 1 else None)  # without a new price: only when all its listings agree
            category, subcategory = p['category'], p['subcategory']
            description = p['description']
            if target and GROUPS[target] != (category, subcategory):
                if fresh or subcategory in MAY_COME_FROM[target]:
                    moved[(subcategory, GROUPS[target][1])] += 1
                    category, subcategory = GROUPS[target]
                    description = f"{(description or '').strip()} Filed under “{subcategory}” (was “{p['subcategory']}”) with the load of the {DAY} prices: the product groups of the request.".strip()
                else:
                    kept_where[(p['subcategory'], target)] += 1
            if not fresh and (category, subcategory) == (p['category'], p['subcategory']):
                continue  # nothing new for this product and nothing to change
            brand = p['brand']
            specific = collections.Counter(r['brand'] for r in fresh if r['brand'] != 'Dabur')
            if brand == 'Dabur' and specific:  # the tracker knew only the house name; the new listings name the line
                brand = specific.most_common(1)[0][0]
                renamed_brand[brand] += 1
            size, unit, count = p['pack_size'], p['pack_unit'], p['units_per_pack']
            sized = next((r['pack'] for r in sorted(fresh, key=lambda r: TITLE_RANK[r['chain']]) if r['pack']), None)
            if size is None and sized:
                unit, size, count = sized
                filled_pack += 1
            key = f'X{on_record:05d}'
            products.append({'key': key, 'brand': brand, 'ownership': old_brands.get(brand, p['ownership']), 'manufacturer': p['manufacturer'], 'category': category,
                             'subcategory': subcategory, 'name': p['name'], 'gtin': p['gtin'], 'pack_size': size, 'pack_unit': unit, 'units_per_pack': count or 1,
                             'description': description})
            if not any(r.get('existing') for r in fresh):  # the product is recognised through one of its listings on record
                held = next(r for r in group if not r['new'])
                listings.append({'retailer': held['retailer'], 'market': held['market'], 'external_id': held['item_id'], 'product_key': key,
                                 'match_reason': 'On record for this product since an earlier load', 'match_score': 1})
        else:
            new_count += 1
            best = sorted(fresh, key=lambda r: (TITLE_RANK[r['chain']], r['pack'] is None, len(r['name']), r['idx']))[0]
            specific = collections.Counter(r['brand'] for r in fresh if r['brand'] != 'Dabur')
            brand = best['brand'] if best['brand'] != 'Dabur' else (specific.most_common(1)[0][0] if specific else 'Dabur')
            sized = next((r['pack'] for r in sorted(fresh, key=lambda r: TITLE_RANK[r['chain']]) if r['pack']), None)
            mixed = sized is None and any('+' in r['pack_text'] for r in fresh)
            barcodes = collections.Counter(code for r in fresh for code in r['gtins'])
            parts = [f"Created from retailer listings on {DAY} (named from the {best['retailer']} listing {best['item_id']})."]
            if mixed:
                parts.append('The pack combines different sizes, so no single pack size or unit price is recorded.')
            if len(barcodes) > 1:
                parts.append(f"Other barcodes reported by retailers: {', '.join(code for code, _ in barcodes.most_common()[1:7])}.")
            key = f'N{new_count:05d}'
            category, subcategory = GROUPS[chosen]
            named_from[key] = {**best, 'brand': brand}
            products.append({'key': key, 'brand': brand, 'ownership': best['ownership'], 'manufacturer': None, 'category': category, 'subcategory': subcategory,
                             'name': product_name({**best, 'brand': brand}), 'gtin': barcodes.most_common(1)[0][0] if barcodes else None,
                             'pack_size': sized[1] if sized else None, 'pack_unit': sized[0] if sized else None, 'units_per_pack': sized[2] if sized else 1,
                             'description': ' '.join(parts)})
            basis[best['idx']] = ('origin', 'Product created from this listing')
        for r in fresh:
            kind, text = basis.get(r['idx'], ('linked', 'Joined through other listings of this product (barcode, retailer item id or name)'))
            last = r['last']
            current, regular = pc.number(last['Current price']), pc.number(last['Regular price'])
            tag_texts = [t.strip() for t in re.split(r';', last['Tags']) if t.strip()]
            if r['chain'] == 'amazon':  # the provider cut the badge "Amazon's Choice" short; its flag is among the tags
                tag_texts = ["Amazon's Choice" if t == "Retailer's choice" else t for t in tag_texts]
            wording = (last['Tag text'] or '').strip()
            plain = lambda t: re.sub(r'[^a-z0-9]+', '', t.lower())
            if wording and wording != "Amazon's" and plain(wording) not in {plain(t) for t in tag_texts}:
                tag_texts.append(wording)
            promo = (last['Promo description'] or '').strip() or None
            promo_type = 'multi_buy' if promo and promo.lower().startswith('buy ') and not (regular and current and regular > current) else \
                'coupon' if promo and 'coupon' in promo.lower() and not (regular and current and regular > current) else None
            listings.append({
                'retailer': r['retailer'], 'market': r['market'], 'external_id': r['item_id'], 'url': r['url'], 'title': (r['title'] or r['name'])[:500],
                'gtin': r['gtins'][0] if r['gtins'] else None, 'product_key': products[-1]['key'], 'match_reason': text,
                'match_score': {'listing': 1, 'origin': 1, 'barcode': 1, 'item_id': 0.98, 'name': 0.9, 'linked': 0.9}[kind],
                'observation': {
                    'observed_at': last['Observed at'], 'current_price': current, 'regular_price': regular if regular and current and regular > current else None,
                    'promo_type': promo_type, 'promo_description': promo[:500] if promo else None,
                    'availability': AVAILABILITY.get(last['Availability'].strip().lower(), 'unknown'), 'tag_texts': tag_texts,
                    'rating': pc.number(last['Rating']) if last['Rating'] else None, 'review_count': int(pc.number(last['Reviews'])) if last['Reviews'] else None,
                    'seller_name': (last['Seller'] or '').strip() or None, 'note': (last['Note'] or '').strip()[:1000] or None,
                    'confidence': CONFIDENCE.get(last['Confidence'].strip().lower()), 'evidence_key': evidence_key(last),
                },
            })

    # a name several new products would share (the seller put the variant deep in the title) gives way to the whole title
    shared = collections.Counter((p['brand'], p['name'].lower(), p['pack_size'], p['units_per_pack']) for p in products if p['key'] in named_from)
    for p in products:
        if p['key'] in named_from and shared[(p['brand'], p['name'].lower(), p['pack_size'], p['units_per_pack'])] > 1:
            p['name'] = product_name(named_from[p['key']], whole=True)

    # ---- where the prices come from --------------------------------------------------------------------------------
    used = collections.Counter(l['observation']['evidence_key'] for l in listings if l.get('observation'))
    first_at = {}
    for l in listings:
        if l.get('observation'):
            key, at = l['observation']['evidence_key'], l['observation']['observed_at']
            first_at[key] = min(first_at.get(key, at), at)
    sources = json.loads((provider / 'sources.json').read_text(encoding='utf-8')) if provider and (provider / 'sources.json').exists() else {}
    files_of = collections.defaultdict(list)
    for stem, dataset in sources.items():
        if not stem.endswith('.titles'):
            files_of[dataset].append(stem)
    evidence = []
    record = out / 'evidence' / 'collector-price-history-2026-12-02.csv.gz'
    with open(final / pc.HISTORY_FILE, 'rb') as source, gzip.GzipFile(record, 'wb', mtime=0) as target:
        shutil.copyfileobj(source, target)
    if used.get('collector'):
        evidence.append({
            'key': 'collector', 'kind': 'csv_file', 'reference': f'Record of the Python price collector, {DAY}: Nahdi and Lulu product pages read directly',
            'captured_at': first_at['collector'],
            'note': f"{used['collector']} prices were read from the retailers' own product pages by the stand-alone Python collector (collector/price_collector.py), which follows "
                    f"robots.txt and waits between pages. The file is the collector's whole record of that day ({len(latest):,} lines, also holding the Amazon and Noon lines).",
            'file': f'evidence/{record.name}',
        })
    purpose = {'amazon-ae': 'Amazon.ae', 'amazon-sa': 'Amazon.sa', 'noon-ae': 'Noon UAE', 'noon-sa': 'Noon KSA'}
    for key in sorted(k for k in used if k != 'collector'):
        dataset = key.split(':', 1)[1]
        stems = files_of.get(dataset, [])
        site = ' and '.join(sorted({purpose[re.match(r'(?:amazon|noon)-(?:ae|sa)', stem).group(0)] for stem in stems})) or 'marketplace'
        entry = {'key': key, 'kind': 'api_response', 'reference': f'Apify dataset {dataset} — {site} search results for the brands of the request (prices, sellers, delivery)',
                 'captured_at': first_at[key],
                 'note': f"Collected on {DAY} by a third-party data provider (Apify); {used[key]} prices of this load come from it. Search-result prices, not page reads by the collector.",
                 'excerpt': f'https://api.apify.com/v2/datasets/{dataset}/items?format=json&clean=true'}
        if provider and stems and (provider / f'{stems[0]}.results.json').exists():
            target = out / 'evidence' / f'{stems[0]}.results.json.gz'
            with open(provider / f'{stems[0]}.results.json', 'rb') as source, gzip.GzipFile(target, 'wb', mtime=0) as packed:
                shutil.copyfileobj(source, packed)
            entry['file'] = f'evidence/{target.name}'
        evidence.append(entry)

    # ---- which competitor brands each own brand is set against: brands that share a product group with it ---------------
    per_brand = collections.defaultdict(collections.Counter)
    for p in products:
        per_brand[p['brand']][p['subcategory']] += 1
    ownership = {p['brand']: p['ownership'] for p in products}
    benchmarks = [{'own': own, 'competitor': other} for own in per_brand if ownership[own] == 'own' for other in per_brand
                  if ownership[other] == 'competitor' and any(per_brand[own][g] >= 3 and per_brand[other][g] >= 3 for g in per_brand[own])]

    retailers = [{'name': name, 'market': old_retailers.get(name, lines[name]['market']), 'website': WEBSITE[name],
                  'collection_method': 'web_extraction' if CHAIN[name] in READ_BY_COLLECTOR else 'third_party'}
                 for name in CHAIN if name in counted or any(l['retailer'] == name for l in listings)]
    snapshot = {
        'version': 1,
        'source': {'label': LABEL,
                   'note': f"Regular offers at eight retailer sites in the UAE and Saudi Arabia. Not loaded: {', '.join(apart) or 'nothing'} — offers that repeat the same "
                           f"products at other prices; they are in the collector's record."},
        'retailers': retailers, 'evidence': evidence, 'brand_competitors': benchmarks, 'retired_listings': [], 'products': products, 'listings': listings,
    }
    target = out / 'dabur-vs-competitors-2026-12-02.json'
    target.write_text(json.dumps(snapshot, ensure_ascii=False), encoding='utf-8')

    # ---- what came out ---------------------------------------------------------------------------------------------
    priced = [l for l in listings if l.get('observation')]
    held = sum(1 for r in rows if r['new'] and r.get('existing'))
    switched_off = [f"{r['retailer']} {r['item_id']} {r['title'][:60]}" for r in rows if r['new'] and r.get('existing') and not r['existing']['is_active']]
    report = {
        'file': str(target), 'regular offers loaded': len(priced), 'of them on listings the tracker already follows': held, 'new listings': len(priced) - held,
        'kept apart, not loaded': {name: sum(1 for p in listed if p['retailer'] == name) for name in apart},
        'priced listings that are switched off in the tracker': switched_off,
        'products: new': new_count, 'products: on record and in the file': sum(1 for p in products if p['key'].startswith('X')),
        'new listings joined to a product on record': sum(1 for r in rows if r['new'] and not r.get('existing') and anchor.get(find(r['idx']))),
        'match basis of the priced listings': dict(collections.Counter(basis.get(r['idx'], ('linked',))[0] for r in rows if r['new'])),
        'not joined': dict(refused), 'name rule': {'pairs': len(edges), 'joined': name_joins, 'ambiguous sets left apart': len(ambiguous)},
        'products on record filed under a group of the brief': {f'{a} -> {b}': n for (a, b), n in moved.most_common()},
        'left where they were (the group does not fit the subcategory on record)': {f'{a} | {b}': n for (a, b), n in kept_where.most_common()},
        'house brand made specific': dict(renamed_brand), 'pack size filled in from the new listings': filled_pack,
        'benchmarks': [f"{b['own']} vs {b['competitor']}" for b in benchmarks], 'evidence': [e['reference'][:80] for e in evidence],
        'ambiguous name sets (left apart), first few': ambiguous[:6],
    }
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


def evidence_key(last: dict) -> str:
    """Which evidence record a price line belongs to: the collector's own record, or the provider dataset named on the line."""
    dataset = re.search(r'provider dataset ([A-Za-z0-9]+)', last['Read from'] or '')
    return f'dataset:{dataset.group(1)}' if dataset else 'collector'


if __name__ == '__main__':
    sys.exit(main())
