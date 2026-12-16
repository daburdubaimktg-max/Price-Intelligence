"""
Nahdi states no brand or product type with a product: it is classified from the title read on its page, and from
the product name in its page address where the title is too terse. Pack sizes are read from the title too.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import price_collector as pc

import scope

COUNT_WORDS = [(r'\btwin ?pack\b|\b1 ?\+ ?1\b|\bbuy 1 get 1\b|\bduo\b', 2), (r'\b2 ?\+ ?1\b|\btriple pack\b', 3)]


def classify(title: str, slug: str):
    """(brand, group) of a product; group is None when the brand fits and the product does not."""
    brand = scope.brand_of(title) if title else None
    brand = brand or scope.brand_of(slug)
    if not brand:
        return None, None
    allowed = scope.GROUPS if brand in scope.OWN_BRANDS else scope.SCOPE.get(brand, [])
    for text in (title, slug):
        if not text:
            continue
        fits = scope.groups_of(brand, text)
        for group in fits:
            if group in allowed:
                return brand, group
        if 'Leave-in cream' in fits and 'Hair cream' in allowed:
            return brand, 'Hair cream'
        if 'Hair cream' in fits and 'Leave-in cream' in allowed and 'Hair cream' not in allowed:
            return brand, 'Leave-in cream'
    return brand, None


def slug_name(url: str) -> str:
    """The product name inside a Nahdi page address."""
    match = re.search(r'/([^/]+)/pdp/(\d+)', url)
    return match.group(1).replace('-', ' ') if match else ''


def tidy(text: str) -> str:
    text = re.sub(r'(?i)(\d\s*ml)(?=[a-z]{3,})', r'\1 ', text)  # "300 Mlloofah" → "300 Ml loofah"
    return re.sub(r'\s+', ' ', text.replace('|', ', ')).strip(' ,')


def title_case(text: str) -> str:
    return ' '.join(word if re.fullmatch(r'\d+(ml|g|gm|kg|l)?', word) else word.capitalize() for word in text.split())


def pack_from(text: str) -> str:
    """The pack stated in a title: "2 x 180 ml", "300 ml", "500 ml + 250 ml"; "" when it states no size."""
    low = text.lower().replace(',', '.')
    found = pc.PACK_PART.findall(low)
    if not found:
        return ''

    def label(part):
        count, amount, unit = part
        unit, factor = pc.PACK_UNITS[unit]
        size = f'{float(amount) * factor:g} {unit}'
        return f'{int(count)} x {size}' if count and int(count) > 1 else size

    if len(found) > 1 and re.search(r'\d\s*(ml|l|g|gm|kg)\s*\+\s*\d', low):
        return ' + '.join(label(part) for part in found)
    part = found[0] if found[0][0] else found[-1]
    if not part[0]:
        after = re.search(r'\d\s*(?:ml|l|g|gm|kg)\s*[x×*]\s*(\d)\b', low)  # "250ml x 2"
        pieces = re.search(r'\bpack of (\d)\b|\b(\d) ?(?:pcs?|pieces|pack)(?![a-z])', low)
        count = int(after.group(1)) if after else int(pieces.group(1) or pieces.group(2)) if pieces else next((n for pattern, n in COUNT_WORDS if re.search(pattern, low)), 1)
        if 1 < count <= 6:
            part = (str(count), part[1], part[2])
    return label(part)
