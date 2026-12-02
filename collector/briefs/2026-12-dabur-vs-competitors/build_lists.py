"""
Builds the product lists of the brief from what the two retailers publish.

  Nahdi   the product page addresses of its sitemaps (nahdi_sitemaps.py), classified from the product name in
          the address. The title on the page is only known after the page was read: finalize.py classifies again.
  Lulu    the product records of its category pages (lulu_records.py), classified from the shop's own brand and
          product type; barcode and pack come from the same record.

    python build_lists.py <work folder> [--collect]

Writes <work folder>/run-nahdi/products-to-track.xlsx and <work folder>/run-lulu/products-to-track.xlsx — one
folder per site, so that the two sites can be collected side by side. Without --collect every retailer is
switched off: writing Yes under “Collect” is the confirmation that prices may be collected from that site.
"""
import json
import re
import sys
from pathlib import Path

from openpyxl import Workbook

import nahdi_rules
import scope

RETAILER_COLUMNS = ['Retailer', 'Market', 'Currency', 'UTC offset (hours)', 'Collect', 'Pause (seconds)', 'Listings', 'Note']
PRODUCT_COLUMNS = ['Listing code', 'Retailer', 'Market', 'Currency', 'Brand', 'Own / competitor', 'Category', 'Product', 'Pack', 'Barcode', 'Product page', 'Track', 'Compare group']
NAHDI = {'nahdi-ae': ('Nahdi Online UAE', 'AE', 'AED', 4, 'NAE'), 'nahdi-sa': ('Nahdi Online KSA', 'SA', 'SAR', 3, 'NSA')}
LULU = {'ae': ('Lulu Hypermarket UAE', 'AE', 'AED', 4, 'LAE'), 'sa': ('Lulu Hypermarket KSA', 'SA', 'SAR', 3, 'LSA')}


def side(brand: str) -> str:
    return 'Own' if brand in scope.OWN_BRANDS else 'Competitor'


def order(row: list) -> tuple:
    return scope.GROUPS.index(row[6]), row[5] != 'Own', row[4], row[7]


def save(folder: Path, retailers: list, products: list) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    sheet = wb.create_sheet('Retailers')
    sheet.append(RETAILER_COLUMNS)
    for row in retailers:
        sheet.append(row)
    sheet = wb.create_sheet('Products')
    sheet.append(PRODUCT_COLUMNS)
    for row in products:
        sheet.append(row)
    wb.save(folder / 'products-to-track.xlsx')
    print(f'{folder.name}: {len(products)} product pages')


def main() -> int:
    work = Path(sys.argv[1])
    collect = 'Yes' if '--collect' in sys.argv[2:] else 'No'

    retailers, products = [], []
    for site, (retailer, market, currency, offset, prefix) in NAHDI.items():
        rows = []
        for url in (work / 'sitemaps' / f'{site}.txt').read_text(encoding='utf-8').split('\n'):
            url = url.strip()
            page_id = re.search(r'/pdp/(\d+)', url)
            if not page_id:
                continue
            slug = nahdi_rules.slug_name(url)
            brand, group = nahdi_rules.classify('', slug)
            if brand and group:
                rows.append([f'{prefix}-{page_id.group(1)}', retailer, market, currency, brand, side(brand), group, nahdi_rules.title_case(slug),
                             nahdi_rules.pack_from(nahdi_rules.tidy(slug)), '', url, 'Yes', scope.head_to_head(brand, group, slug) or ''])
        rows.sort(key=order)
        products += rows
        retailers.append([retailer, market, currency, offset, collect, 3, len(rows), ''])
    save(work / 'run-nahdi', retailers, products)

    retailers, products = [], []
    for market, (retailer, code, currency, offset, prefix) in LULU.items():
        rows = []
        for line in (work / 'lulu' / f'lulu-{market}.records.jsonl').read_text(encoding='utf-8').split('\n'):
            if not line.strip():
                continue
            record = json.loads(line)
            brand, group = scope.classify(record['name'], record['brand'], record['product_type'])
            if brand and group:
                rows.append([f"{prefix}-{record['sku']}", retailer, code, currency, brand, side(brand), group, record['name'], record['content'], record['ean'], record['url'], 'Yes',
                             scope.head_to_head(brand, group, record['name']) or ''])
        rows.sort(key=order)
        products += rows
        retailers.append([retailer, code, currency, offset, collect, 3, len(rows), ''])
    save(work / 'run-lulu', retailers, products)
    return 0


if __name__ == '__main__':
    sys.exit(main())
