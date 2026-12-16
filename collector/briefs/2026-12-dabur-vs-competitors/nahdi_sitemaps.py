"""
Lists the product pages Nahdi publishes in its sitemaps (UAE and KSA, English).

robots.txt is read first and obeyed; there is a pause between requests. Search pages are not used: Nahdi's
robots.txt rules them out.

    python nahdi_sitemaps.py <work folder>

Writes <work folder>/sitemaps/nahdi-ae.txt and nahdi-sa.txt: one product page address per line.
"""
import gzip
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import requests

import price_collector as pc

INDEXES = {
    'nahdi-sa': 'https://www.nahdionline.com/sitemap_index_en.xml',
    'nahdi-ae': 'https://www.nahdionline.com/sitemap_index_uae_en.xml',
}
PRODUCT_PAGE = r'/pdp/\d+'
PAUSE = 2.5


def main() -> int:
    out_dir = Path(sys.argv[1]) / 'sitemaps'
    out_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers['User-Agent'] = pc.USER_AGENT
    robots = pc.Robots(session)

    def get(url: str) -> str | None:
        allowed, why, _ = robots.check(url)
        if not allowed:
            print('   not allowed:', url, '|', why[:90])
            return None
        time.sleep(PAUSE)
        try:
            response = session.get(url, timeout=60, headers={'Accept': 'application/xml,text/xml,*/*'})
        except requests.RequestException as error:
            print('   no answer:', url, type(error).__name__)
            return None
        if response.status_code != 200:
            print('   HTTP', response.status_code, url)
            return None
        data = response.content
        if data[:2] == b'\x1f\x8b':
            data = gzip.decompress(data)
        return data.decode('utf-8', errors='replace')

    for key, index_url in INDEXES.items():
        text = get(index_url)
        if text is None:
            print(key, ': the sitemap index could not be read')
            continue
        entries = re.findall(r'<loc>\s*([^<\s]+)\s*</loc>', text)
        pages = [entry for entry in entries if re.search(PRODUCT_PAGE, entry)]
        for child in (entry for entry in entries if entry != index_url and 'sitemap' in entry.rsplit('/', 1)[-1]):
            sub = get(child)
            if sub is not None:
                pages += [entry for entry in re.findall(r'<loc>\s*([^<\s]+)\s*</loc>', sub) if re.search(PRODUCT_PAGE, entry)]
        pages = sorted(set(pages))
        (out_dir / f'{key}.txt').write_text('\n'.join(pages), encoding='utf-8')
        print(f'{key}: {len(pages)} product pages')
    return 0


if __name__ == '__main__':
    sys.exit(main())
