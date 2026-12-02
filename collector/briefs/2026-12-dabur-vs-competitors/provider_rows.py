"""
Turns the search results a data provider collected at Amazon and Noon into a run folder the assembly step
(finalize.py) understands: a product list, one price check per product and a run log.

The results are not read by the collector: Amazon and Noon do not allow direct reading, so a third-party
provider (Apify actors) ran the searches written by provider_queries.py. Every line says so.

  Amazon   the brand of a result is the brand its search was filtered to (Amazon's own brand facet); the
           group is read from the title. Some results come back with only the brand as their title: their
           full title is taken from the product page (amazon-<m>.titles.json) where it was fetched, and a
           result that still names no product type is left out — nothing is guessed from the search words.
  Noon     the brand is Noon's brand code on the result; the group is read from the product name. Two
           providers' formats are understood. A Noon KSA file must be real KSA data: one provider returned
           its UAE results relabelled as SAR, and that file was thrown away.

A marketplace lists one product several times, from several sellers. Each marketplace therefore becomes two
lines (marketplace_rules.py): its regular offers — Amazon results with fast local delivery, Noon results sold
by noon itself — and the other offers (imports, sellers shipping on their own schedule, other sellers on noon),
which repeat the same products at a multiple of the price and would otherwise decide every median.

    python provider_rows.py <work folder>

Reads <work folder>/provider/{amazon,noon}-<ae|sa>*.results.json, *.searches.json, *.titles.json and
sources.json (file name -> provider dataset), writes <work folder>/run-provider/.
"""
import datetime as dt
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import Workbook

import marketplace_rules
import nahdi_rules
import scope

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import price_collector as pc

RETAILERS = {
    ('amazon', 'ae'): ('Amazon.ae', 'AE', 'AED', 4, 'AMZAE'), ('amazon', 'sa'): ('Amazon.sa', 'SA', 'SAR', 3, 'AMZSA'),
    ('noon', 'ae'): ('Noon UAE', 'AE', 'AED', 4, 'NOONAE'), ('noon', 'sa'): ('Noon KSA', 'SA', 'SAR', 3, 'NOONSA'),
}
# the line of a marketplace's other offers, and what sets the two lines apart
OTHER_LINE = {'amazon': '{} (imports & seller-shipped)', 'noon': '{} (other sellers)'}
LINES = {
    ('amazon', marketplace_rules.REGULAR): 'Results Amazon shows with fast local delivery (tomorrow, today, “on your first order”, with Prime).',
    ('amazon', marketplace_rules.OTHER): 'Results shipped from outside the country, by the seller on a later date, or shown without a delivery promise. '
                                         'They repeat products of the regular line at a multiple of the price, so they are kept apart.',
    ('noon', marketplace_rules.REGULAR): 'Results sold by noon itself (“noon”, “noon Grocery”).',
    ('noon', marketplace_rules.OTHER): 'Results sold by another seller on noon. Many repeat products noon sells itself, at higher prices, so they are kept apart.',
}
RETAILER_COLUMNS = ['Retailer', 'Market', 'Currency', 'UTC offset (hours)', 'Collect', 'Pause (seconds)', 'In market comparisons', 'Listings', 'Note']
PRODUCT_COLUMNS = ['Listing code', 'Retailer', 'Market', 'Currency', 'Brand', 'Own / competitor', 'Category', 'Product', 'Pack', 'Barcode', 'Product page', 'Track', 'Compare group']
NOT_READ_DIRECTLY = 'Not read by this collector: the site does not allow direct reading. Prices come from a data provider; leave “Collect” at No.'


def line_of(site: str, retailer: tuple, offer: str) -> tuple:
    """The retailer line a result belongs to: the marketplace's own name for its regular offers, a second line for the others."""
    return retailer if offer == marketplace_rules.REGULAR else (OTHER_LINE[site].format(retailer[0]), *retailer[1:])

# Noon's brand code (underscores as spaces) -> brand of the brief
NOON_BRANDS = {
    'Vatika': r'vatika( naturals)?', 'Dabur Amla': r'dabur amla', 'Dabur': r'dabur', 'Lux': r'lux', 'Nivea': r'nivea( men)?', 'Lifebuoy': r'lifebuoy', 'Dettol': r'dettol',
    "Johnson's": r"johnson ?'?s?( baby)?|johnson (and|&)? ?johnson|johnsons( baby)?", 'Cosmo': r'cosmo', 'Dove': r'dove( men care)?', 'Parachute': r'parachute( advansed| gold)?',
    'Himalaya': r'himalaya( herbals| wellness)?', 'Brylcreem': r'brylcreem', 'Sunsilk': r'sunsilk', 'Garnier': r'garnier', "L'Oréal": r"l ?'?oreal( paris)?|l oreal( paris)?|loreal( paris)?",
    'Pantene': r'pantene( pro v)?', 'Energy': r'energy( cosmetics)?', 'Cantu': r'cantu', "Palmer's": r"palmer ?'?s|palmers", 'Black Gold': r'black gold', 'Royal': r'royal',
    'Henna Speedy': r'henna speedy|speedy', 'VIP': r'vip', 'Palette': r'palette|schwarzkopf( palette)?', 'Elsada': r'elsada', 'Gatsby': r'gatsby', 'IKT': r'ikt',
    'TIGI': r'tigi|bed head( by tigi)?', 'Emami': r'emami', 'Indē Wild': r'ind[eē]? ?wild', 'Olaplex': r'olaplex', 'Gisou': r'gisou', 'Bajaj': r'bajaj( almond drops)?',
    'Ekmiveda (as written)': r'ekmiveda',
}
DEAL_BADGE = re.compile(r'limited[ -]time deal|deal of the day|lightning deal|\bdeal\b', re.I)


def noon_brand(code: str, name: str):
    text = scope.clean((code or '').replace('_', ' '))
    for brand, pattern in NOON_BRANDS.items():
        if re.fullmatch(pattern, text):
            if brand == 'Dabur':
                # Noon files Vatika and Dabur Amla products under "dabur" as well, often with names that leave the brand out
                # ("Olive Enriched Hair Oil 300ml"): "Enriched Hair Oil" is the name of Vatika's range, so such a name is Vatika's
                low = scope.clean(name)
                return 'Vatika' if re.search(r'\bvatika\b|\benriched hair oil\b', low) else 'Dabur Amla' if re.search(r'\bamla\b', low) else 'Dabur'
            if brand == 'Palette' and text.startswith('schwarzkopf') and not re.search(r'\bpalette\b', scope.clean(name)):
                return None
            return brand
    return None


def group_of(brand: str, title: str, searched: str = ''):
    """
    The group of the brief a title belongs to, for a brand that is already known; None when the title does not say.
    A result of a search for hair serums that calls itself a serum is a hair serum, even when its title leaves "hair" out.
    """
    allowed = scope.GROUPS if brand in scope.OWN_BRANDS else scope.SCOPE.get(brand, [])
    low = scope.clean(title)
    if 'hair serum' in searched and re.search(r'\bserum\b', low) and not re.search(scope.NOT_HAIR, low) and not re.search(r'\bhair\b', low):
        title = f'{title} hair'
    fits = scope.groups_of(brand, title)
    for group in fits:
        if group in allowed:
            return group
    if 'Leave-in cream' in fits and 'Hair cream' in allowed:
        return 'Hair cream'
    if 'Hair cream' in fits and 'Leave-in cream' in allowed and 'Hair cream' not in allowed:
        return 'Leave-in cream'
    return None


def only_a_brand(title: str, brand: str) -> bool:
    """Amazon shows the brand on a line of its own; some results come back with that line as their whole title."""
    words = scope.clean(title)
    return len(words.split()) <= 3 and not re.search(r'\d', words) and scope.kind_of(title, None, brand) == ''


def history_row(retailer, listing, observed: str, current: float, regular, promo: str, tags: str, tag_text: str, availability: str, seller: str, title: str, read_from: str, by: str, note: str, run: str, rating=None, reviews=None) -> dict:
    name, market, currency, offset, _ = retailer
    moment = pc.parse_utc(observed)
    local = moment + dt.timedelta(hours=offset)
    discount = round((regular - current) / regular * 100, 1) if regular and regular > current + 0.005 else None
    return {
        'Retailer': name, 'Market': market, 'Listing code': listing['code'], 'GTIN': '', 'Observed at': pc.iso_utc(moment), 'Local date': local.strftime('%Y-%m-%d'),
        'Local time': local.strftime('%H:%M'), 'Brand': listing['brand'], 'Own / competitor': listing['side'], 'Category': listing['group'], 'Product name': listing['product'],
        'Pack': listing['pack'], 'Current price': current, 'Regular price': regular if discount is not None else None, 'Discount %': discount, 'Currency': currency,
        'On offer': 'Yes' if discount is not None or promo else 'No', 'Promo description': promo, 'Tags': tags, 'Tag text': tag_text, 'Availability': availability,
        'Rating': rating, 'Reviews': reviews, 'Seller': seller, 'Product URL': listing['url'], 'Title on page': title, 'Read from': read_from, 'Collected by': by,
        'Confidence': 'Medium', 'Note': note, 'Run ID': run,
    }


def main() -> int:
    work = Path(sys.argv[1])
    source = work / 'provider'
    out = work / 'run-provider'
    out.mkdir(parents=True, exist_ok=True)
    for name in (pc.HISTORY_FILE, pc.RUNS_FILE, pc.PROBLEMS_FILE):
        (out / name).unlink(missing_ok=True)

    listings, history, runs, retailer_rows, names = [], [], [], [], []
    sources = json.loads((source / 'sources.json').read_text(encoding='utf-8')) if (source / 'sources.json').exists() else {}
    missing_titles = defaultdict(list)
    for (site, market), retailer in RETAILERS.items():
        files = sorted(source.glob(f'{site}-{market}*.results.json'))
        if not files:
            continue
        searches = json.loads((source / f'{site}-{market}.searches.json').read_text(encoding='utf-8'))
        rows = []
        for file in files:  # an Amazon file can hold both marketplaces: only this one's results count
            rows += [{**row, '_file': file.name} for row in json.loads(file.read_text(encoding='utf-8')) if site != 'amazon' or row.get('marketplace') == f'amazon.{market}']
        pages = json.loads((source / f'{site}-{market}.titles.json').read_text(encoding='utf-8')) if (source / f'{site}-{market}.titles.json').exists() else {}
        seen, kept, why = set(), Counter(), Counter()
        first_at = last_at = None
        for row in rows:
            if site == 'amazon':
                search = next((s for s in searches if s['url'] == row.get('sourceUrl')), None)
                key, title, observed = row.get('asin'), nahdi_rules.tidy(row.get('title') or ''), row.get('scrapedAt')
                page, shown = pages.get(key), row.get('title') or ''
                brand = search['brand'] if search and search['brand'] else scope.brand_of(title)
                if page and (not brand or only_a_brand(title, brand)):
                    # the search result carried only a brand line: the product page says what the product is, and whose
                    named = scope.brand_of(page['title'], None) or scope.brand_of(f"{page.get('brand') or ''} {page['title']}")
                    if brand and named and {brand, named} - {'Vatika', 'Dabur', 'Dabur Amla'} and named != brand:
                        why['product page names another brand'] += 1
                        continue
                    brand, title, shown = brand or named, nahdi_rules.tidy(page['title']), page['title']
                if brand == 'Dabur':
                    low = scope.clean(title)
                    brand = 'Vatika' if re.search(r'\bvatika\b', low) else 'Dabur Amla' if re.search(r'\bamla\b', low) else 'Dabur'
                current, regular = row.get('priceValue'), row.get('listPriceValue')
                url = f'https://www.amazon.{market}/dp/{key}'
            else:
                if 'sku' in row and 'productId' not in row:  # the second provider's field names
                    row = {**row, 'productId': row.get('sku'), 'brandCode': row.get('brand_code'), 'salePrice': row.get('sale_price'), 'scrapedAt': row.get('_scrapedAt'),
                           'inStock': row.get('is_buyable'), 'seller': row.get('store_name'), 'query': row.get('_input'), 'isBestseller': row.get('is_bestseller'),
                           'rating': (row.get('product_rating') or {}).get('value'), 'ratingCount': (row.get('product_rating') or {}).get('count'),
                           'discount': row.get('discount_tag_title'), 'discountDetail': '', 'discountCode': row.get('discount_code_display_text'),
                           '_by': 'Data provider (Apify · fanndev/noon-scraper)'}
                if row.get('recordType') not in (None, 'PRODUCT'):
                    continue
                key, title, observed = row.get('productId') or row.get('catalogSku'), nahdi_rules.tidy(row.get('name') or ''), row.get('scrapedAt')
                if (row.get('currency') or '').upper() != retailer[2] or f'/{"uae" if market == "ae" else "saudi"}-en/' not in (row.get('productUrl') or ''):
                    why['other currency or market'] += 1
                    continue
                brand = noon_brand(row.get('brandCode') or row.get('brand') or '', title)
                sale, price = row.get('salePrice'), row.get('price')
                current, regular = (sale, price) if sale else (price, None)
                url = row.get('productUrl') or ''
            observed = pc.iso_utc(pc.parse_utc(observed))  # the providers write the moment in different ways
            first_at, last_at = min(first_at or observed, observed), max(last_at or observed, observed)
            if not key or key in seen:
                why['same product found by another search'] += 1
                continue
            if not brand:
                why['another brand'] += 1
                continue
            if current is None or current <= 0:
                why['no price shown'] += 1
                continue
            if site == 'amazon' and only_a_brand(title, brand):
                missing_titles[(site, market)].append(key)
                why['title is only the brand name'] += 1
                continue
            group = group_of(brand, title, (search or {}).get('words', '') if site == 'amazon' else str(row.get('query') or ''))
            if not group:
                why['not a product of the brief, or the title names no product type'] += 1
                continue
            slug = re.sub(r'[-_]+', ' ', url.rsplit('/', 3)[-3]) if site == 'noon' and url.count('/') > 5 else ''
            pack, bundle = marketplace_rules.pack_of(title, group)
            if bundle:
                why[bundle] += 1
                continue
            seen.add(key)
            offer = marketplace_rules.amazon_offer(row.get('deliveryText')) if site == 'amazon' else marketplace_rules.noon_offer(row.get('seller'))
            line = line_of(site, retailer, offer)
            listing = {
                'code': f'{retailer[4]}-{key}', 'brand': brand, 'side': 'Own' if brand in scope.OWN_BRANDS else 'Competitor', 'group': group, 'product': title,
                'pack': pack or marketplace_rules.pack_of(nahdi_rules.tidy(slug), group)[0], 'url': url, 'compare': scope.head_to_head(brand, group, title) or '',
            }
            run = f'provider-{site}-{market}' + ('-other' if offer == marketplace_rules.OTHER else '')
            dataset = sources.get(row['_file'].rsplit('.', 2)[0])
            where = f' (provider dataset {dataset})' if dataset else ''
            if site == 'amazon':
                badge, coupon = (row.get('badge') or '').strip(), (row.get('couponText') or '').strip()
                labels = [label for label, hit in (('Limited-time deal', DEAL_BADGE.search(badge)), ('Coupon / extra discount', coupon), ('Best seller', row.get('isBestSeller')),
                                                    ("Retailer's choice", row.get('isAmazonChoice'))) if hit]
                promo = '; '.join(text for text in (badge if DEAL_BADGE.search(badge) else '', coupon) if text)
                delivery = re.sub(r'(?<=[a-z0-9.)])(?=[A-Z][a-z])', '. ', (row.get('deliveryText') or '').strip())  # "…first orderOr fastest…" → two sentences
                availability = 'Out of stock' if re.search(r'out of stock', delivery, re.I) else 'Limited stock' if re.search(r'only \d+ left', delivery, re.I) else 'In stock' if delivery else 'Unknown'
                note = 'Price shown in Amazon’s search results, collected by a third-party data provider — not read by this collector.'
                note += f' Delivery shown with the result: {delivery.rstrip(".")}.' if delivery else ' No delivery shown with the result.'
                if row.get('monthlyBought'):
                    note += f' Bought in the past month, as Amazon shows it: {str(row["monthlyBought"]).rstrip(".")}.'
                history.append(history_row(
                    line, listing, observed, float(current), float(regular) if regular else None, promo, '; '.join(labels), badge, availability, '', shown,
                    'search results on Amazon, filtered to the brand' + ('; product name from its product page' if shown != (row.get('title') or '') else '') + where,
                    'Data provider (Apify · memo23/amazon-search)', note, run, row.get('ratingValue'), row.get('reviewsCount'),
                ))
            else:
                coupon = ' '.join(str(row.get(k) or '') for k in ('discount', 'discountDetail')).strip()
                code = row.get('discountCode')
                note = 'Price shown in Noon’s search results, collected by a third-party data provider — not read by this collector.'
                if coupon:
                    note += f' Coupon shown on the listing: {coupon}' + (f' (code {code})' if code else '') + '.'
                history.append(history_row(
                    line, listing, observed, float(current), float(regular) if regular else None, '', 'Best seller' if row.get('isBestseller') else '', '',
                    'In stock' if row.get('inStock') else 'Out of stock', row.get('seller') or '', row.get('name') or '', 'search results on Noon' + where,
                    row.get('_by') or 'Data provider (Apify · scrapesmith/noon-com-product-seller-scraper)', note, run, row.get('rating'), row.get('ratingCount'),
                ))
            listings.append((line, listing))
            kept[offer] += 1
        left_out = '; '.join(f'{n} {reason}' for reason, n in why.most_common())
        datasets = ', '.join(sorted({sources[file.name.rsplit('.', 2)[0]] for file in files if file.name.rsplit('.', 2)[0] in sources}))
        for offer in (marketplace_rules.REGULAR, marketplace_rules.OTHER):
            line = line_of(site, retailer, offer)
            names.append(line[0])
            apart = offer == marketplace_rules.OTHER
            retailer_rows.append([line[0], line[1], line[2], line[3], 'No', 3, 'No' if apart else 'Yes', kept[offer], f'{LINES[(site, offer)]} {NOT_READ_DIRECTLY}'])
            runs.append({
                'Run ID': f'provider-{site}-{market}' + ('-other' if apart else ''), 'Started at': first_at, 'Finished at': last_at, 'Retailer': line[0],
                'Market': line[1], 'Pages planned': len(searches), 'Pages requested': len(searches), 'Prices stored': kept[offer], 'Not read': 0, 'Stopped early': 'No',
                'Note': f'Collected by a data provider (Apify), not by this collector. “Pages” are searches here: {len(searches)} searches returned {len(rows)} results; '
                        f'{sum(kept.values())} kept, {kept[offer]} of them on this line. {LINES[(site, offer)]} Left out: {left_out or "none"}.'
                        + (f' Provider datasets: {datasets}.' if datasets else ''),
            })
        print(f'{retailer[0]}: {len(rows)} results, {dict(kept)} kept; left out: {dict(why)}')

    order = {name: i for i, name in enumerate(names)}
    listings.sort(key=lambda item: (order[item[0][0]], scope.GROUPS.index(item[1]['group']), item[1]['side'] != 'Own', item[1]['brand'], item[1]['product']))
    wb = Workbook()
    wb.remove(wb.active)
    sheet = wb.create_sheet('Retailers')
    sheet.append(RETAILER_COLUMNS)
    for row in retailer_rows:
        sheet.append(row)
    sheet = wb.create_sheet('Products')
    sheet.append(PRODUCT_COLUMNS)
    for retailer, item in listings:
        sheet.append([item['code'], retailer[0], retailer[1], retailer[2], item['brand'], item['side'], item['group'], item['product'], item['pack'], '', item['url'], 'Yes', item['compare']])
    wb.save(out / pc.WATCHLIST_FILE)
    pc.append_history(out / pc.HISTORY_FILE, history)
    pc.append_csv(out / pc.RUNS_FILE, pc.RUN_COLUMNS, runs)
    for (site, market), asins in missing_titles.items():
        (source / f'{site}-{market}.missing-titles.json').write_text(json.dumps(sorted(set(asins))), encoding='utf-8')
        print(f'{site}-{market}: {len(set(asins))} results with only a brand name as title')
    print(f'{out.name}: {len(listings)} products')
    return 0


if __name__ == '__main__':
    sys.exit(main())
