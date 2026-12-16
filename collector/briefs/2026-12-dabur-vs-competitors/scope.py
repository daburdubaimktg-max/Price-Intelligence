"""
The brief of 2 Dec 2026: which competitor brands in which product groups are set against Dabur's ranges, and how
a product is recognised.

A product is classified from its title, helped — where the retailer states them — by the retailer's own brand
name and product type. Brand words must lead the title (after a parent name at most), so that a word such as
"palette" inside another brand's product name does not count.
"""
import re

OWN_BRANDS = ['Vatika', 'Dabur Amla', 'Dabur']

GROUPS = ['Body wash', 'Hair cream', 'Leave-in cream', 'Hair serum', 'Curls range', 'Hair food', 'Powder hair colour', 'Shampoo hair colour',
          'Kit hair colour', 'Hair gel', 'Hair wax', 'Hair oil']

# competitor brand -> the groups it was listed under; own brands are compared in every group
SCOPE = {
    'Lux': ['Body wash'], 'Nivea': ['Body wash'], 'Lifebuoy': ['Body wash'], 'Dettol': ['Body wash'], "Johnson's": ['Body wash'], 'Dove': ['Body wash', 'Hair serum'],
    'Cosmo': ['Body wash', 'Shampoo hair colour'],
    'Parachute': ['Hair cream', 'Curls range', 'Hair oil'], 'Himalaya': ['Hair cream'], 'Brylcreem': ['Hair cream'],
    'Sunsilk': ['Hair cream', 'Leave-in cream', 'Hair oil'],
    'Garnier': ['Leave-in cream', 'Powder hair colour', 'Shampoo hair colour', 'Kit hair colour'],
    "L'Oréal": ['Leave-in cream', 'Hair serum', 'Kit hair colour'], 'Pantene': ['Leave-in cream', 'Curls range'],
    'Energy': ['Hair serum'], 'Cantu': ['Curls range'], "Palmer's": ['Hair food'],
    'Black Gold': ['Powder hair colour'], 'Royal': ['Powder hair colour'],
    'Henna Speedy': ['Shampoo hair colour'], 'VIP': ['Shampoo hair colour'], 'Palette': ['Kit hair colour'],
    'Elsada': ['Hair gel'], 'Gatsby': ['Hair gel'], 'IKT': ['Hair wax'], 'TIGI': ['Hair wax'],
    'Emami': ['Hair oil'], 'Indē Wild': ['Hair oil'], 'Olaplex': ['Hair oil'], 'Gisou': ['Hair oil'], 'Bajaj': ['Hair oil'], 'Ekmiveda (as written)': ['Hair oil'],
}

# brand -> how it is written at the start of a title (after clean()); the parent names that may come before it
BRAND_WORDS = {
    'Vatika': r'vatika', 'Dabur Amla': r'dabur amla', 'Dabur': r'dabur',
    'Lux': r'lux', 'Nivea': r'nivea', 'Lifebuoy': r'lifebuoy|lifebouy', 'Dettol': r'dettol', "Johnson's": r"johnson'?s?|johnson & johnson", 'Cosmo': r'cosmo', 'Dove': r'dove',
    'Parachute': r'parachute', 'Himalaya': r'himalaya', 'Brylcreem': r'brylcreem', 'Sunsilk': r'sunsilk', 'Garnier': r'garnier|ganier|olia|ultra ?doux|colou?r naturals|fructis',
    "L'Oréal": r"l ?'?or[eé]al|elvive|elseve|excellence|casting|preference|magic retouch", 'Pantene': r'pantene', 'Energy': r'energy', 'Cantu': r'cantu', "Palmer's": r"palmer'?s",
    'Black Gold': r'black gold', 'Royal': r'royal(?! herbs| jelly| oud)', 'Henna Speedy': r'henna speedy|speedy', 'VIP': r'vip', 'Palette': r'palette',
    'Elsada': r'elsada', 'Gatsby': r'gatsby', 'IKT': r'ikt', 'TIGI': r'tigi|bed head', 'Emami': r'emami', 'Indē Wild': r'ind[eē] ?wild|indie ?wild',
    'Olaplex': r'olaplex', 'Gisou': r'gisou', 'Bajaj': r'bajaj', 'Ekmiveda (as written)': r'ekmiveda|ekam ?veda',
}
PARENTS = r"(?:dabur|schwarzkopf|l ?'?or[eé]al(?: paris)?|marico|unilever|mandom|new|johnson'?s? baby)"
LEADS = {brand: re.compile(rf"^(?:{PARENTS} )?(?:{words})\b") for brand, words in BRAND_WORDS.items()}

# the retailer's own brand field -> brand here (None: decided by the title, e.g. "Dabur" covers Vatika and Dabur Amla)
RETAILER_BRANDS = {
    'vatika': 'Vatika', 'dabur': None, "l'oreal paris": "L'Oréal", "l'oreal": "L'Oréal", 'garnier': 'Garnier', 'parachute': 'Parachute', 'dove': 'Dove', 'sunsilk': 'Sunsilk',
    'pantene': 'Pantene', 'lux': 'Lux', 'nivea': 'Nivea', 'johnson & johnson': "Johnson's", "johnson's": "Johnson's", 'lifebuoy': 'Lifebuoy', 'dettol': 'Dettol',
    'himalaya': 'Himalaya', "palmer's": "Palmer's", 'cantu': 'Cantu', 'brylcreem': 'Brylcreem', 'henna speedy': 'Henna Speedy', 'vip': 'VIP', 'palette': 'Palette',
    'schwarzkopf': None, 'elsada': 'Elsada', 'gatsby': 'Gatsby', 'energy': 'Energy', 'cosmo': 'Cosmo', 'emami': 'Emami', 'bajaj': 'Bajaj', 'olaplex': 'Olaplex',
    'gisou': 'Gisou', 'tigi': 'TIGI', 'ikt': 'IKT', 'black gold': 'Black Gold', 'royal': 'Royal',
}


def clean(text: str) -> str:
    text = text.lower().replace('’', "'").replace('&amp;', '&').replace('cnut', 'coconut')
    text = re.sub(r'[-_/]+', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()


def brand_of(name: str, retailer_brand: str | None = None):
    """The brand a title belongs to, or None. With the retailer's own brand field, that field decides."""
    n = clean(name)
    if retailer_brand is not None:
        key = clean(retailer_brand)
        if key not in RETAILER_BRANDS:
            return None
        mapped = RETAILER_BRANDS[key]
        # a retailer files other Dabur lines under "Vatika" now and then: the title has to say Vatika too
        if mapped and not (mapped == 'Vatika' and not re.search(r'\bvatika\b', n)):
            return mapped
        if key == 'schwarzkopf':
            return 'Palette' if LEADS['Palette'].search(n) else None
    for brand in ('Vatika', 'Dabur Amla', 'Dabur', *[b for b in BRAND_WORDS if b not in OWN_BRANDS]):
        if LEADS[brand].search(n):
            if brand == "L'Oréal" and re.search(r'\bprofessionn?el\b|\bprofessional\b', n):
                return None
            if brand == 'Dabur':  # "Dabur Vatika …" was caught above; "Dabur Amla" too
                return 'Dabur Amla' if re.search(r'\bamla\b', n) else 'Dabur'
            return brand
    return None


COLOUR_SHAMPOO = r'\b(colou?r|dye)(ing)? shampoo\b|\bshampoo[ -]?(in )?(hair )?(colou?r|dye)\b'
NOT_HAIR = r'\b(face|facial|skin|eye|lip|body lotion|body oil|hand|foot|deodorant|roll[ -]?on|antiperspirant|soap|toothpaste|toothbrush|mouthwash|baby oil|massage|cooking|edible|sunscreen|sun ?block|shaving|shave|razor|perfume|eau de|beard|mustache|moustache)\b'
NOT_BODY_WASH = r'\b(hand ?wash|face ?wash|facial|intimate|feminine|baby|kids|laundry|dish|mouth|bath salt|bubble bath|soak|soap bars?|bar soap|bathing bars?|beauty bars?|regime|gift ?set)\b'
ACCESSORY = r'\b(brush|comb|wrap|bonnet|cap|scarf|towel|pillow|pillowcase|durag|clips?|bands?|scrunchies?|pick|diffuser|turban)\b'
LEAVE_IN = r'\bleave[ -]?(in|on)\b|\boil replacement\b|\bno[ -]rinse\b'
CURLS = r'\bcurl(s|y|ing|astic)?\b|\bcoil(s|y)?\b|\bwaves\b'
HAIR_KINDS = ('Hair Cream', 'Hair Gel', 'Hair Serum', 'Hair Treatments & Mask', 'Hair Oil', 'Hair Spray', 'Shampoo', 'Conditioner', '')

BODY_WASH_BRANDS = {'Lux', 'Nivea', 'Lifebuoy', 'Dettol', "Johnson's", 'Dove', 'Cosmo'}
# Palmer's hair jars: its Hair Food Formula and the sister formulas sold beside it (retailers name them differently)
PALMERS_JAR = r'\bhair ?food\b|\bhairdress\b|\bhair success\b|\bmoisture gro\b|\bbergamot\b|\bpressing oil\b|\bhair cream\b|\bhair silk\b'
# brands that sell hair products only: their "cream" is a hair cream even when the title does not say hair
HAIR_ONLY = {'Vatika', 'Dabur Amla', 'Parachute', 'Brylcreem', 'Sunsilk', 'Pantene', 'Cantu', 'Elsada', 'Gatsby'}
HENNA_INGREDIENT = r'\b(shampoo|conditioner|cream|mask|extract|exract|hair oil)\b|\boil\b.*\bhenna\b|\bhenna ?(&|,|and )'


# the retailer's product type, or the same idea read from the title when the retailer states none
def kind_of(name: str, product_type: str | None = None, brand: str | None = None) -> str:
    n = clean(name)
    if re.search(r'\bshampoo\b', n) and re.search(r'\bultra ?doux\b|\bfructis\b|\bcolou?r (protect|care|radiance|vive|last)\b', n):
        return 'Shampoo'  # a care shampoo for coloured hair ("Ultra Doux Shampoo Colour Argan & Cranberry"), not a colouring shampoo
    if re.search(COLOUR_SHAMPOO, n):
        return 'Permanent Colorants'
    if re.search(r'\bhair serum\b', n) and product_type in ('Hair Oil', 'Hair Cream', 'Hair Treatments & Mask', ''):
        return 'Hair Serum'
    if product_type:
        return product_type
    if re.search(r'\bbody ?wash\b|\bshower (gel|cream|oil|foam|mousse)\b|\bshower\b.*\b(gel|cream)\b|\bbody cleanser\b|\bbath gel\b|\bbath (&|and) shower\b', n) \
            or (brand in BODY_WASH_BRANDS and re.search(r'\bshower\b', n) and not re.search(r'\b(cap|head|filter|scrub|puff|sponge)\b', n)):
        return 'Shower Gel & Body Wash'
    if re.search(r'\bshampoo\b', n) and re.search(r'\bcolou?r\b|\bdye\b', n) and not re.search(r'\b(colou?red|colou?r protect|protect)\b', n):
        return 'Permanent Colorants'
    if re.search(r'\bshampoo\b', n):
        return 'Shampoo'
    if re.search(r'\bconditioner\b|\bconditiner\b', n) and not re.search(r'\bleave', n):
        return 'Conditioner'
    if re.search(r'\bhenna\b', n) and not re.search(HENNA_INGREDIENT, n):
        return 'Henna Colorants'
    if re.search(r'\bhair (colou?r|dye)\b|\bcolou?r naturals\b|\bexcellence\b|\bcasting\b|\bolia\b|\bintensive colou?r\b|\bcolou?r cr[eè]me?\b|\bpermanent\b.*\bcolou?r\b|\bcolou?ring (kit|cream)\b', n):
        return 'Permanent Colorants'
    if re.search(r'\bhot oil\b|\bmask\b|\bmasque\b|\bmsk\b|\bmayonnaise\b', n):
        return 'Hair Treatments & Mask'
    if brand == 'Gatsby' and re.search(r'\bwater gloss\b', n):
        return 'Hair Gel'
    if brand == "Palmer's" and re.search(PALMERS_JAR, n) and not re.search(r'\b(shampoo|conditioner|gel|spray|serum|lotion|body|pack)\b', n):
        return 'Hair Cream'
    if re.search(r'\bserum\b', n) and not re.search(r'\bcream\b', n):
        return 'Hair Serum'
    # Dabur Amla's small "Snake Oil" bottles (heat protect, split end seal, repair therapy) are its serum range
    if brand == 'Dabur Amla' and re.search(r'\bsnake oil\b', n) and not re.search(r'\bhair oil\b|\bcream\b|\bshampoo\b', n):
        return 'Hair Serum'
    if re.search(r'\bspray\b|\bmist\b|\bmousse\b', n):
        return 'Hair Spray'
    if re.search(r'\bhair food\b|\bhair (styling )?cream\b|\bstyling( hair)? cream\b|\bhair dressing\b|\boil replacement\b|\bleave[ -]?(in|on)\b|\bcream\b.*\bhair\b|\bcurl(ing|s)? (activator )?cream\b|\bcurl activator\b', n):
        return 'Hair Cream'
    if re.search(r'\bwax\b|\b(hair|styling) gel\b|\bgel\b', n):
        return 'Hair Gel'
    if brand in HAIR_ONLY and re.search(r'\bcream\b', n) and not re.search(NOT_HAIR, n):
        return 'Hair Cream'
    if re.search(r'\bhair oi(l|ls)\b|\boil for hair\b|\boil\b.*\bfor hair\b', n):
        return 'Hair Oil'
    if re.search(r'\btreatment\b', n):
        return 'Hair Treatments & Mask'
    if re.search(r'\boil\b', n):
        return 'Hair Oil'
    return ''


def groups_of(brand: str, name: str, product_type: str | None = None) -> list:
    """Every group a product fits, the most specific first."""
    n = clean(name)
    kind = kind_of(name, product_type, brand)
    out = []
    if kind == 'Shower Gel & Body Wash':
        return [] if re.search(NOT_BODY_WASH, n) else ['Body wash']
    if kind in ('Permanent Colorants', 'Henna Colorants'):
        if re.search(r'\b(remover|oxidant|spray|concealer|mascara)\b|\bmagic retouch\b|\broot (retouch|rescue|touch)', n) or (re.search(r'\bbleach\b', n) and not re.search(r'\b(without|no) bleach\b', n)):
            return []
        if re.search(r'\bdeveloper\b', n) and not re.search(r'\b(cream|cr[eè]me|kit|tube)\b', n):  # a developer on its own, not a kit that names its developer
            return []
        if re.search(r'\bshampoo\b', n):
            return ['Shampoo hair colour']
        if kind == 'Henna Colorants' or re.search(r'\bhenna\b|\bpowder\b', n):
            return ['Powder hair colour']
        return ['Kit hair colour']
    if kind not in HAIR_KINDS or (re.search(NOT_HAIR, n) and not re.search(r'\bhair\b|\bcurl', n)):
        return []
    if not product_type:
        if brand == 'Dabur' and not re.search(r'\bhair\b', n):
            return []
        if kind == 'Hair Serum' and brand not in HAIR_ONLY and brand != 'Energy' and not re.search(r'\bhair\b|\belvive\b|\belseve\b|\bextraordinary\b|\bfrizz\b|\bsplit\b|\bkeratin\b|\bbond\b', n):
            return []
    if re.search(r'\bwax\b|\bhair stick\b', n) and kind in ('Hair Gel', 'Hair Cream', ''):
        return ['Hair wax']
    if kind in ('Hair Cream', 'Hair Treatments & Mask', '') and (re.search(r'\bhair food\b', n) or (brand == "Palmer's" and kind == 'Hair Cream')):
        out.append('Hair food')
    if (brand == 'Cantu' and not re.search(ACCESSORY, n)) or (brand != 'Cantu' and re.search(CURLS, n)):
        out.append('Curls range')
    if re.search(LEAVE_IN, n) and kind in ('Hair Cream', 'Conditioner', 'Hair Treatments & Mask', '') and not re.search(r'\bserum\b|\bspray\b', n):
        out.append('Leave-in cream')
    if kind == 'Hair Serum':
        out.append('Hair serum')
    if kind == 'Hair Gel' and re.search(r'\bgel\b|\bwet look\b|\bgloss\b', n) and not re.search(r'\bclay\b', n):
        out.append('Hair gel')
    if kind == 'Hair Cream' and 'Hair food' not in out and not re.search(r'\b(mayonnaise|removal|remover|colou?r|dye|bleach|studio line)\b', n):
        out.append('Hair cream')
    if kind == 'Hair Oil' and not re.search(r'\b(hot oil|shampoo|conditioner|mask|soap|lotion|serum|spray|mist|edible|cooking|body|baby|massage|virgin|stick|toothpaste|paste)\b', n):
        out.append('Hair oil')
    return out


def classify(name: str, retailer_brand: str | None = None, product_type: str | None = None):
    """(brand, group) when the product is one that was asked for; (brand, None) when the brand fits but the product does not; (None, None) otherwise."""
    brand = brand_of(name, retailer_brand)
    if brand is None:
        return None, None
    allowed = GROUPS if brand in OWN_BRANDS else SCOPE.get(brand, [])
    fits = groups_of(brand, name, product_type)
    for group in fits:
        if group in allowed:
            return brand, group
    # creams left in the hair are one family: a brand listed under one of the two names is taken there
    if 'Leave-in cream' in fits and 'Hair cream' in allowed:
        return brand, 'Hair cream'
    if 'Hair cream' in fits and 'Leave-in cream' in allowed and 'Hair cream' not in allowed:
        return brand, 'Leave-in cream'
    return brand, None


H2H = {
    'enriched': 'Vatika enriched hair oils vs Parachute enriched hair oils',
    'florals': 'Vatika Florals vs Parachute Flora Jasmine',
    'sampanna': 'Vatika Sampanna vs Parachute Sampoorna',
    'jawaher': 'Vatika Jawaher vs Parachute Advansed (Biotin, Keratin, Vitamin E, Collagen, Peptide)',
}


def head_to_head(brand: str, group, name: str):
    """
    The four named oil match-ups of the request; None for everything else.

    Vatika: a hair oil named Jawaher, Sampanna or a jasmine / floral one goes to its match-up; every other Vatika hair oil
    is of the enriched hair oil range (the titles often leave the word out: "Vatika Onion Hair Oil").
    Parachute: Sampoorna; Flora / Jasmine; Advansed coconut hair oils with Biotin, Keratin, Vitamin E, Collagen or Peptide;
    the other Advansed coconut hair oils (aloe vera, olive, almond …) are its enriched range. Parachute Amla, Gold, Lite
    and plain coconut oil belong to none of the four.
    """
    if group != 'Hair oil' or brand not in ('Vatika', 'Parachute'):
        return None
    n = clean(name)
    if brand == 'Vatika':
        if re.search(r'\bjawaher\b|\bjawahir\b', n): return H2H['jawaher']
        if re.search(r'\bsampanna\b', n): return H2H['sampanna']
        if re.search(r'\bfloral?s?\b|\bjasmine?\b', n): return H2H['florals']
        return H2H['enriched']
    if re.search(r'\bsampoorna\b', n): return H2H['sampanna']
    if re.search(r'\bflora\b|\bjasmine?\b', n): return H2H['florals']
    if re.search(r'\bamla\b|\bgold\b|\blite\b|\bvirgin\b', n): return None
    if re.search(r'\bbiotin\b|\bkeratin\b|\bvit(amine?)? e\b|\bcollagen\b|\bpeptide\b', n): return H2H['jawaher']
    if re.search(r'\badvansed\b|\badvanced\b|\badv\b|\benriched\b|\baloe\b', n): return H2H['enriched']
    return None
