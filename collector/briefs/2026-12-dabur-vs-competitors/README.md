# Brief: Dabur ranges against named competitors (Dec 2026)

The request of 2 Dec 2026: prices of named competitor brands in twelve product groups, set against Dabur's own
ranges (Vatika, Dabur Amla), plus four named Vatika – Parachute hair-oil match-ups. Collected from the two retailers
that can be read directly, Nahdi and Lulu, in the UAE and KSA.

These scripts turn the brief into the product list the [Python price collector](../../README.md) works from, and
assemble the folder that was handed over. They are the record of how products were chosen and grouped.

| File | What it does |
| --- | --- |
| `scope.py` | The brief itself: which brand was asked for in which group, and the rules that recognise a product's brand and group |
| `nahdi_rules.py` | Nahdi states no brand or product type: classification from the page title (and the name in the page address), pack sizes from titles |
| `nahdi_sitemaps.py` | Lists Nahdi's product pages from its sitemaps |
| `lulu_records.py` | Lists Lulu's hair-care and body-wash products from its category pages, with the shop's own brand, product type, barcode and pack |
| `build_lists.py` | Applies the rules and writes one product list per site |
| `finalize.py` | After the collection: classifies Nahdi products again from the titles that were read, leaves out what is not part of the brief, and writes the final list (with the *Brands* sheet), the record and the workbook |
| `test_scope.py` | The rules, pinned on real titles |

## Refreshing the list and the prices

```bash
python nahdi_sitemaps.py work
```

```bash
python lulu_records.py work ae
```

```bash
python lulu_records.py work sa
```

```bash
python build_lists.py work --collect
```

```bash
python ../../price_collector.py --folder work/run-nahdi
```

```bash
python ../../price_collector.py --folder work/run-lulu
```

```bash
python finalize.py work final
```

`--collect` writes Yes under *Collect* for the four retailer sites: use it only when you have decided that you may
collect from them. The two collector runs can go side by side (they visit different sites); each waits between
pages and obeys `robots.txt`.

## How products are put into groups

- **Brand.** Lulu's own brand field decides; at Nahdi the brand has to lead the title (after a parent name at
  most: "Dabur Vatika", "Schwarzkopf Palette") or the name in the page address. A word such as "palette" inside
  another brand's product name does not count. Sub-brand names that stand in for the brand are known
  ("Excellence", "Casting", "Olia", "Ultra Doux").
- **Group.** Lulu's product type, refined by the title; at Nahdi the title alone.
  - *Leave-in cream*: leave-in / leave-on creams and oil replacements. *Hair cream*: styling hair creams.
  - *Curls range*: every product of a curl range (shampoo, conditioner, cream, gel) and all Cantu products.
  - *Hair food*: products named hair food, and Palmer's hair creams in jars (Nahdi calls Palmer's Hair Food
    Formula "Palmers Hair Cream").
  - *Kit / powder / shampoo hair colour*: cream colour kits, henna powders, colour shampoos. Bleach, removers and
    root touch-up sprays are left out.
  - *Hair wax*: wax in jars — no wax stick is listed at either retailer.
- **Head-to-heads.** Every Vatika hair oil belongs to the enriched hair oil range unless it is a jasmine / floral
  one. Parachute Advansed coconut hair oils are its enriched range; those with Biotin, Keratin, Vitamin E, Collagen
  or Peptide form the match-up named after Vatika Jawaher. Parachute Amla, Gold, Lite and plain coconut oil belong
  to none of the four.
- **Not part of the brief, so left out:** shampoos and conditioners outside curl ranges, hair masks, hot oil
  treatments, hair mayonnaise, L'Oréal Professionnel, brushes and other accessories.

What was not found is written down rather than left blank: the *Brands* sheet of the final product list names every
brand of the brief, and the workbook's *Coverage* sheet shows "No product page on the list" with the reason.

## Tests

```bash
python -m unittest discover -s collector/briefs/2026-12-dabur-vs-competitors
```
