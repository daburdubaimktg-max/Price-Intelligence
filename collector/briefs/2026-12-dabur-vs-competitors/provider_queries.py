"""
The searches of the brief for the two marketplaces that cannot be read directly, Amazon and Noon. They are run
by a data provider (Apify actors), not by the collector; this script only writes the provider inputs.

  Amazon   one search address per brand and product word, filtered with Amazon's own brand facet
           (rh=p_89:<brand>), so every result of an address belongs to that brand. A brand that returns
           nothing through the facet is searched once more by name alone.
  Noon     one keyword search per brand and product word; every result carries Noon's brand code.
           The provider used for the UAE returns its UAE results relabelled as SAR when asked for KSA, so KSA
           goes to a second provider. That one costs ten times as much per result, so each KSA search is capped
           by what the same search had yielded in the UAE (noon-ksa-search-caps.json: the caps that were used).

    python provider_queries.py <work folder>

Writes <work folder>/provider/amazon-<ae|sa>*.input.json, noon-ae.input.json and noon-sa-<1…4>.input.json.
"""
import json
import sys
import urllib.parse
from pathlib import Path

import scope

# brand -> the spellings of Amazon's brand facet (several are joined with "|", which Amazon reads as "or")
AMAZON_FACET = {
    'Vatika': ['Vatika'], 'Dabur': ['Dabur', 'Dabur Amla'],
    'Lux': ['Lux'], 'Nivea': ['NIVEA', 'Nivea'], 'Lifebuoy': ['Lifebuoy'], 'Dettol': ['Dettol'], "Johnson's": ["Johnson's", "Johnson's Baby", 'Johnson & Johnson'],
    'Cosmo': ['Cosmo', 'COSMO'], 'Dove': ['Dove'], 'Parachute': ['Parachute', 'Parachute Advansed'], 'Himalaya': ['Himalaya', 'Himalaya Herbals', 'Himalaya Wellness'],
    'Brylcreem': ['Brylcreem'], 'Sunsilk': ['Sunsilk', 'SUNSILK'], 'Garnier': ['Garnier'], "L'Oréal": ["L'Oreal Paris", "L'Oréal Paris", "L'Oreal", "L'Oréal"],
    'Pantene': ['Pantene'], 'Energy': ['Energy', 'Energy Cosmetics'], 'Cantu': ['Cantu'], "Palmer's": ["Palmer's", 'Palmers'], 'Black Gold': ['Black Gold'],
    'Royal': ['Royal'], 'Henna Speedy': ['Henna Speedy', 'Speedy'], 'VIP': ['VIP'], 'Palette': ['Schwarzkopf', 'Palette', 'Schwarzkopf Palette'],
    'Elsada': ['Elsada'], 'Gatsby': ['Gatsby'], 'IKT': ['IKT'], 'TIGI': ['TIGI', 'Bed Head', 'Bed Head by TIGI'], 'Emami': ['Emami'],
    'Indē Wild': ['indē wild', 'inde wild', 'Inde Wild'], 'Olaplex': ['Olaplex', 'OLAPLEX'], 'Gisou': ['Gisou', 'GISOU'], 'Bajaj': ['Bajaj', 'Bajaj Almond Drops'],
    'Ekmiveda (as written)': ['EKMIVEDA', 'Ekmiveda'],
}
# how the brand is typed into a search box
SEARCH_NAME = {"L'Oréal": 'loreal', "Johnson's": 'johnsons', "Palmer's": 'palmers', 'Indē Wild': 'inde wild', 'Ekmiveda (as written)': 'ekmiveda', 'Palette': 'schwarzkopf palette',
               'Energy': 'energy cosmetics'}
# product group -> the words searched for
WORDS = {
    'Body wash': ['body wash', 'shower gel'], 'Hair cream': ['hair cream'], 'Leave-in cream': ['leave in cream', 'oil replacement'], 'Hair serum': ['hair serum'],
    'Curls range': ['curl'], 'Hair food': ['hair food'], 'Powder hair colour': ['henna'], 'Shampoo hair colour': ['hair color shampoo'], 'Kit hair colour': ['hair color'],
    'Hair gel': ['hair gel'], 'Hair wax': ['hair wax'], 'Hair oil': ['hair oil'],
}
# where the brand's own wording differs
BRAND_WORDS = {('Cantu', 'Curls range'): ['hair'], ("Palmer's", 'Hair food'): ['hair'], ('Palette', 'Kit hair colour'): ['palette hair color']}
# more of the two ranges the named match-ups are about
DEEP = {('Vatika', 'Hair oil'), ('Parachute', 'Hair oil')}
OWN = {'Vatika': scope.GROUPS, 'Dabur': ['Hair oil', 'Hair cream', 'Hair serum']}
# names searched as written, without a brand filter
BY_NAME = ['vatika jawaher hair oil', 'vatika sampanna hair oil', 'vatika floral hair oil', 'ekmiveda hair oil']
# Amazon only: brands whose facet search returned nothing are searched once more by name, to tell "not sold here"
# from "the facet is spelled differently". A result counts only when its title or its product page names the brand.
AMAZON_BY_NAME = ['emami 7 oils in one hair oil', 'elsada hair gel', 'ikt hair wax stick', 'inde wild hair oil', 'royal henna hair color', 'black gold henna hair color',
                  'henna speedy hair color shampoo', 'cosmo hair color shampoo']
PER_SEARCH, PER_DEEP_SEARCH = 60, 120


def pairs() -> list[tuple[str, str, str]]:
    """(brand, group, words) for every search of the brief, own brands first."""
    out = []
    for brand, groups in {**OWN, **scope.SCOPE}.items():
        for group in groups:
            for words in BRAND_WORDS.get((brand, group), WORDS[group]):
                out.append((brand, group, words))
    return out


def amazon_url(domain: str, words: str, brand: str | None) -> str:
    query = {'k': words}
    if brand:
        query['rh'] = 'p_89:' + '|'.join(AMAZON_FACET[brand])
    query['language'] = 'en_AE'
    return f'https://www.amazon.{domain}/s?' + urllib.parse.urlencode(query)


def main() -> int:
    out = Path(sys.argv[1]) / 'provider'
    out.mkdir(parents=True, exist_ok=True)
    plan = pairs()
    for domain in ('ae', 'sa'):
        searches = [{'url': amazon_url(domain, words, brand), 'brand': brand, 'group': group, 'words': words, 'cap': PER_DEEP_SEARCH if (brand, group) in DEEP else PER_SEARCH}
                    for brand, group, words in plan]
        searches += [{'url': amazon_url(domain, words, None), 'brand': None, 'group': None, 'words': words, 'cap': 20} for words in BY_NAME + AMAZON_BY_NAME]
        (out / f'amazon-{domain}.searches.json').write_text(json.dumps(searches, ensure_ascii=False, indent=1), encoding='utf-8')
        # the provider takes one cap for all addresses of a run: the deep searches go into a run of their own
        for name, chosen, cap in (('', [s for s in searches if s['cap'] == PER_SEARCH], PER_SEARCH), ('-deep', [s for s in searches if s['cap'] != PER_SEARCH and s['brand']], PER_DEEP_SEARCH),
                                  ('-names', [s for s in searches if not s['brand']], 20)):
            (out / f'amazon-{domain}{name}.input.json').write_text(json.dumps({
                'startUrls': [{'url': s['url']} for s in chosen], 'language': 'en', 'includeSponsored': False, 'maxItemsPerQuery': cap,
                'maxSearchPagesPerStartUrl': 4 if cap > PER_SEARCH else 3, 'maxItems': cap * len(chosen),
            }, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'amazon.{domain}: {len(searches)} searches, at most {sum(s["cap"] for s in searches)} rows')
    caps = json.loads((Path(__file__).parent / 'noon-ksa-search-caps.json').read_text(encoding='utf-8'))  # results per search -> searches
    for country in ('ae', 'sa'):
        queries, seen = [], set()
        for brand, group, words in plan:
            name = SEARCH_NAME.get(brand, brand.lower())
            name = 'dabur amla' if brand == 'Dabur' else name
            text = words if words.split()[0] in name.split() else f'{name} {words}'  # "palette hair color", not "… palette palette …"
            if text not in seen:
                seen.add(text)
                queries.append({'query': text, 'brand': brand, 'group': group})
        queries += [{'query': words, 'brand': None, 'group': None} for words in BY_NAME if words not in seen]
        (out / f'noon-{country}.searches.json').write_text(json.dumps(queries, ensure_ascii=False, indent=1), encoding='utf-8')
        wanted = [q['query'] for q in queries]
        if country == 'ae':  # scrapesmith/noon-com-product-seller-scraper
            (out / 'noon-ae.input.json').write_text(json.dumps({'searchQueries': wanted, 'country': 'uae-en', 'maxResults': 100}, ensure_ascii=False, indent=1), encoding='utf-8')
            print(f'noon ae: {len(wanted)} searches, at most {100 * len(wanted)} rows')
            continue
        capped = {query for group in caps.values() for query in group}
        if set(wanted) != capped:
            print('noon sa: noon-ksa-search-caps.json does not cover these searches:', sorted(set(wanted) ^ capped))
        for number, (label, group) in enumerate(caps.items(), 1):  # fanndev/noon-scraper, one run per line of the caps file
            cap = int(label.split()[0])  # "20 (second run)": five searches were first left out and run afterwards
            chosen = [query for query in wanted if query in group]
            (out / f'noon-sa-{number}.input.json').write_text(json.dumps(
                {'mode': 'search', 'searchKeywords': chosen, 'country': 'sa', 'limitPerPage': cap, 'maxPages': 1, 'maxItems': cap * len(chosen)}, ensure_ascii=False, indent=1), encoding='utf-8')
            print(f'noon sa, run {number}: {len(chosen)} searches, at most {cap * len(chosen)} rows')
    return 0


if __name__ == '__main__':
    sys.exit(main())
