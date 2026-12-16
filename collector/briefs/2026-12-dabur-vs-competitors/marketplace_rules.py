"""
Amazon and Noon are marketplaces: a title is written by whoever sells the product, and one product is offered by
several sellers at very different prices. Two things are read here that the retailers' own records gave for
Nahdi and Lulu:

  * the pack a title states — multipacks ("Pack of 9", "250ml x 3", "2 Pcs"), a total beside its parts
    ("550 ml (275 ml x 2)") and bundles ("300 ml + 170 ml");
  * the kind of offer a search result is — the marketplace's regular offer, or one that is kept apart because it
    repeats the same products at a multiple of the price (an import, a seller shipping on its own schedule).
"""
import re

from nahdi_rules import COUNT_WORDS

UNITS = {
    'ml': ('ml', 1.0), 'milliliter': ('ml', 1.0), 'milliliters': ('ml', 1.0), 'millilitre': ('ml', 1.0), 'millilitres': ('ml', 1.0),
    'l': ('ml', 1000.0), 'ltr': ('ml', 1000.0), 'liter': ('ml', 1000.0), 'liters': ('ml', 1000.0), 'litre': ('ml', 1000.0), 'litres': ('ml', 1000.0),
    'g': ('g', 1.0), 'gm': ('g', 1.0), 'gms': ('g', 1.0), 'gram': ('g', 1.0), 'grams': ('g', 1.0), 'kg': ('g', 1000.0),
}
# "2 x 300 ml", "300ml", "250ml x3", "140 ml x 2", "75gx2", "30gm each"
SIZE = re.compile(
    r'(?:(?<![\d.])(\d{1,3})\s*[x×*]\s*)?'
    r'(?<![\d.])(\d+(?:\.\d+)?)\s*(millilit(?:er|re)s?|ml|ltr|lit(?:er|re)s?|l|kg|grams?|gms?|gm|g)(?:\b|(?=[x×*]\s*\d))'
    r'(?:\s*[x×*]\s*(\d{1,3})(?![\d.]))?',
    re.I,
)
FLUID_OUNCES = re.compile(r'(?<![\d.])(\d+(?:\.\d+)?)\s*(?:fl\.?\s*oz|fl\.?\s*ounces?|fluid ounces?)\b', re.I)
ML_PER_FLUID_OUNCE = 29.5735  # US fluid ounce, the one on the imported bottles that state no millilitres
PACK_OF = re.compile(r'\b(?:packs?|set|bundle|box|case|combo|lot) of (\d{1,3})\b', re.I)
PIECES = re.compile(r'(?<![\d.])(\d{1,3}) ?-? ?(?:packs?|pk|pcs?|pieces?|count|ct|bottles?|tubes?|jars?|units?|sachets?)\b', re.I)
LEADING_COUNT = re.compile(r'^\s*(\d{1,2}) ?[x×]\s', re.I)  # "6 x Brylcreem Original 150 ml"
JOINED = re.compile(r'\+|&|\band\b|\bwith\b|\bplus\b', re.I)
# words that name a product: a second one between two sizes means two different products share the price
KINDS = {
    'wash': r'\bbody ?wash\b|\bshower ?gel\b|\bshower cream\b|\bbody cleanser\b|\bbath gel\b', 'shampoo': r'\bshampoo\b', 'conditioner': r'\bconditioner\b', 'oil': r'\boils?\b',
    'cream': r'\bcr[eè]me?\b|\bcream\b', 'serum': r'\bserum\b', 'lotion': r'\blotion\b', 'deodorant': r'\bdeo\b|\bdeodorant\b|\broll[ -]?on\b|\bantiperspirant\b',
    'soap': r'\bsoap\b|\bbars?\b', 'paste': r'\bpaste\b|\btoothpaste\b', 'mask': r'\bmask\b|\bhammam\b', 'gel': r'(?<!shower )(?<!bath )\bgel\b', 'spray': r'\bspray\b|\bmist\b',
    'perfume': r'\bperfume\b|\beau de\b', 'wax': r'\bwax\b', 'colour': r'\bhair colou?r\b|\bdye\b', 'extra': r'\bloofah\b|\bpuff\b|\bbrush\b|\bcomb\b|\brazor\b|\bsponge\b',
}
BUNDLE = 'sold together with another product'


def _kinds(text: str) -> set:
    return {kind for kind, pattern in KINDS.items() if re.search(pattern, text, re.I)}


def _label(count: int, amount: float, unit: str) -> str:
    size = f'{amount:g} {unit}'
    return f'{count} x {size}' if count > 1 else size


def pack_of(title: str, group: str | None = None) -> tuple[str, str]:
    """
    (pack, why not): the pack a marketplace title states, in the spelling the collector reads ("2 x 300 ml",
    "300 ml + 170 ml"), or "" when the title does not say it clearly. The second value is a reason to leave the
    listing out — a bundle with a different product has no unit price of its own — and "" otherwise.
    """
    text = re.sub(r'\s+', ' ', title.replace(',', ' , '))
    parts = []
    for match in SIZE.finditer(text):
        before, amount, unit, after = match.groups()
        unit, factor = UNITS[unit.lower()]
        amount = float(amount) * factor
        if amount > 0:
            parts.append({'count': max(1, int(before or 1) * int(after or 1)), 'amount': amount, 'unit': unit, 'start': match.start(), 'end': match.end()})
    stated = PACK_OF.search(text) or PIECES.search(text) or LEADING_COUNT.search(text)
    multiple = int(stated.group(1)) if stated else next((n for pattern, n in COUNT_WORDS if re.search(pattern, text, re.I)), 1)
    if not parts:  # an imported bottle that states fluid ounces only: "6 Fl Oz" is 177 ml
        ounces = {float(match.group(1)) for match in FLUID_OUNCES.finditer(text)}
        if len(ounces) == 1:
            match = FLUID_OUNCES.search(text)
            parts.append({'count': 1, 'amount': float(round(ounces.pop() * ML_PER_FLUID_OUNCE)), 'unit': 'ml', 'start': match.start(), 'end': match.end()})
    if not parts or group == 'Kit hair colour':
        # a colour kit is priced as a kit: the sizes in its title are the tubes and sachets inside ("50 + 50 + 10 ml")
        return '', ''
    # a total beside its parts ("550 ml (275 ml x 2)", "2 x 100 g, total 200 g") gives way to the parts
    counted = {(p['count'] * p['amount'], p['unit']) for p in parts if p['count'] > 1}
    parts = [p for p in parts if not (p['count'] == 1 and (p['amount'], p['unit']) in counted)]
    # the same size said twice ("47ml … 47.0ml", "1L 1 Liters", "355 ml … 12 oz / 354 ml") is one size, unless a plus sign joins the two
    kept = []
    for part in parts:
        twin = next((k for k in kept if (k['count'], k['unit']) == (part['count'], part['unit']) and abs(k['amount'] - part['amount']) <= 0.02 * k['amount']), None)
        if twin is None or '+' in text[twin['end']:part['start']]:
            kept.append(part)
    if len(kept) == 1:
        part = kept[0]
        count = part['count'] if part['count'] > 1 else multiple if 1 < multiple <= 144 else 1
        return _label(count, part['amount'], part['unit']), ''
    lead = _kinds(text[:kept[0]['end']])
    between = [text[a['end']:b['start']] for a, b in zip(kept, kept[1:])]
    another = any(_kinds(gap) - lead for gap in between)
    together = ' + '.join(_label(p['count'], p['amount'], p['unit']) for p in kept)
    if another:
        # a curl range is compared as a range, so its shampoo + conditioner sets stay; elsewhere the price is not this product's
        return (together, '') if group == 'Curls range' else ('', BUNDLE)
    if all(JOINED.search(gap) for gap in between):
        return together, ''  # the same product in two bottles: "300 ml + 170 ml"
    return '', ''  # two sizes and nothing that says how they belong together


REGULAR, OTHER = 'regular', 'other'
ABROAD = re.compile(r'outside (?:the )?(?:uae|ksa|saudi|country)|international', re.I)
LOCAL = re.compile(r'fastest delivery|with prime|within \d+ mins|on your first order', re.I)


def amazon_offer(delivery: str | None) -> str:
    """
    Amazon shows no seller in its search results, but it shows how a result is delivered. A result with fast local
    delivery (tomorrow, today, "on your first order", with Prime) is the regular offer. One that ships from outside
    the country, on a seller's own later schedule, or shows no delivery at all is kept apart: measured on this
    brief, such results cost two to four times the regular offers of the same brand and product group.
    """
    text = delivery or ''
    return REGULAR if LOCAL.search(text) and not ABROAD.search(text) else OTHER


def noon_offer(seller: str | None) -> str:
    """Sold by noon itself ("noon", "noon Grocery" …), or by another seller on noon."""
    return REGULAR if re.match(r'\s*noon\b', seller or '', re.I) else OTHER
