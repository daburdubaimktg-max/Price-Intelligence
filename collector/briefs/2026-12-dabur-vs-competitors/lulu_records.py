"""
Lists the products of Lulu's hair-care and body-wash categories from its category pages.

Category pages are allowed by the site's robots.txt (search and API paths are not, and are not used). Each page
carries the shop's own record of 50 products; every record is decoded as data, so a product's name, brand,
barcode, pack and address always come from one and the same record.

    python lulu_records.py <work folder> <ae|sa>

Writes <work folder>/lulu/lulu-<market>.records.jsonl: one product record per line.
"""
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import requests

import price_collector as pc

CATEGORIES = [
    'grocery-beauty-wellness-shower-bath-bath-wash-care',
    'grocery-beauty-wellness-hair-care-hair-cream-gel',
    'grocery-beauty-wellness-hair-care-hair-treatment-masks',
    'grocery-beauty-wellness-hair-care-hair-oil-spray',
    'grocery-beauty-wellness-hair-care-colorants',
    'grocery-beauty-wellness-hair-care-shampoo-conditioners',
]
PAUSE = 3.0
CHUNK = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', re.S)


def records_of(html: str) -> tuple[list[dict], int | None, int | None]:
    """The product records of a category page, with the number of pages and of products the shop states."""
    try:
        flight = ''.join(json.loads(chunk) for chunk in CHUNK.findall(html))
    except ValueError:
        return [], None, None
    start = re.search(r'"products":\[\{"pk"', flight)
    if not start:
        return [], None, None
    try:
        products, _ = json.JSONDecoder().raw_decode(flight, start.start() + len('"products":'))
    except ValueError:
        return [], None, None
    pages = re.search(r'"num_pages":"?(\d+)', flight)
    total = re.search(r'"total_count":"?(\d+)', flight)
    return products, int(pages.group(1)) if pages else None, int(total.group(1)) if total else None


def row_of(product: dict, category: str, market: str, listed_at: str, listing_page: str) -> dict | None:
    path = product.get('absolute_url') or ''
    if not re.fullmatch(r'/[^/]+/p/[^/]+/', path):
        return None
    attributes = product.get('attributes') or {}
    return {
        'category': category, 'url': f'https://gcc.luluhypermarket.com/en-{market}{path}', 'pk': product.get('pk'), 'sku': product.get('sku'),
        'name': (product.get('name') or '').strip(), 'brand': (attributes.get('brand') or '').strip(), 'ean': str(attributes.get('ean') or '').strip(),
        'content': (attributes.get('content') or '').strip(), 'product_type': (attributes.get('lulu_product_type') or '').strip(),
        'price': product.get('price'), 'retail_price': product.get('retail_price'), 'in_stock': product.get('in_stock'),
        'currency': (product.get('currency_type') or '').upper(), 'basket_offers': product.get('basket_offers') or [],
        'discount_ratio': product.get('discount_ratio'), 'listed_at': listed_at, 'listing_page': listing_page,
    }


def main() -> int:
    out_dir, market = Path(sys.argv[1]) / 'lulu', sys.argv[2]
    out_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers['User-Agent'] = pc.USER_AGENT
    robots = pc.Robots(session)
    seen, rows = set(), []
    for category in CATEGORIES:
        short = category.rsplit('-wellness-', 1)[-1]
        page_no, pages = 1, 1
        while page_no <= pages:
            url = f'https://gcc.luluhypermarket.com/en-{market}/{category}/' + (f'?page={page_no}' if page_no > 1 else '')
            allowed, why, _ = robots.check(url)
            if not allowed:
                print('  not allowed:', url, why[:80])
                break
            time.sleep(PAUSE)
            try:
                response = session.get(url, timeout=90, headers={'Accept': 'text/html', 'Accept-Language': 'en'})
            except requests.RequestException as error:
                print('  no answer:', type(error).__name__, url)
                break
            products, stated_pages, total = records_of(response.text) if response.status_code == 200 else ([], None, None)
            if not products:
                print('  no product records: HTTP', response.status_code, url, '(verification page)' if pc.looks_like_verification(response.text) else '')
                break
            pages = stated_pages or pages
            listed_at = pc.iso_utc(pc.utc_now())
            new = 0
            for product in products:
                row = row_of(product, short, market, listed_at, url)
                if row and row['url'] not in seen:
                    seen.add(row['url'])
                    rows.append(row)
                    new += 1
            print(f'  {short} page {page_no}/{pages}: {len(products)} records, {new} new (the shop states {total} in the category)', flush=True)
            page_no += 1
    target = out_dir / f'lulu-{market}.records.jsonl'
    target.write_text('\n'.join(json.dumps(row, ensure_ascii=False) for row in rows), encoding='utf-8')
    print(f'lulu-{market}: {len(rows)} products listed → {target.name}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
