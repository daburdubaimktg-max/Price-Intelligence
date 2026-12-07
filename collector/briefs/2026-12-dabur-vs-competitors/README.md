# Brief: Dabur ranges against named competitors (Dec 2026)

The request of 2 Dec 2026: prices of named competitor brands in twelve product groups, set against Dabur's own
ranges (Vatika, Dabur Amla), plus four named Vatika – Parachute hair-oil match-ups, in the UAE and KSA.

- **Nahdi and Lulu** can be read directly: the [Python price collector](../../README.md) read every product page.
- **Amazon and Noon** do not allow direct reading. Their prices are search results collected by a third-party data
  provider (Apify actors) on the same day; every such line says so under *Collected by*, and the collector never
  visits those two sites.

These scripts turn the brief into the product list the collector works from, and assemble the folder that was
handed over. They are the record of how products were chosen and grouped.

| File | What it does |
| --- | --- |
| `scope.py` | The brief itself: which brand was asked for in which group, and the rules that recognise a product's brand and group |
| `nahdi_rules.py` | Nahdi states no brand or product type: classification from the page title (and the name in the page address), pack sizes from titles |
| `nahdi_sitemaps.py` | Lists Nahdi's product pages from its sitemaps |
| `lulu_records.py` | Lists Lulu's hair-care and body-wash products from its category pages, with the shop's own brand, product type, barcode and pack |
| `build_lists.py` | Applies the rules and writes one product list per site |
| `provider_queries.py` | Amazon and Noon: writes the searches of the brief as inputs for the data provider — on Amazon one search per brand and product word, filtered with Amazon's own brand facet |
| `noon-ksa-search-caps.json` | How many results each Noon KSA search was allowed to return: the provider that returns real KSA data charges per result |
| `marketplace_rules.py` | Amazon and Noon: the pack a seller's title states (multipacks, bundles), and whether a result is the marketplace's regular offer or one that is kept apart |
| `provider_rows.py` | Turns the provider's results into a run folder: brand from the search filter (Amazon) or Noon's brand code, group from the title, two retailer lines per marketplace |
| `finalize.py` | After the collection: classifies Nahdi products again from the titles that were read, leaves out what is not part of the brief, and writes the final list (with the *Brands* sheet), the record and the workbook |
| `tracker_catalogue.py` | Writes the file with which the tracker app's bulk load takes in the regular offers: listings the app already follows get their new price, new listings are joined to products on stated evidence (barcode, the retailer's item id, the same name at another retailer), and the twelve groups become the app's subcategories. The kept-apart marketplace lines are not loaded |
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

Amazon and Noon, between the collection and `finalize.py`:

```bash
python provider_queries.py work
```

Run the inputs it writes (`work/provider/*.input.json`) with the data provider, save each result as
`work/provider/<amazon|noon>-<ae|sa>*.results.json`, then:

```bash
python provider_rows.py work
```

It writes `work/run-provider/`, which `finalize.py` takes in like any other run folder. Three things to know:

- Some Amazon results come back with only the brand as their title. `provider_rows.py` lists them in
  `amazon-<ae|sa>.missing-titles.json`; their product pages are fetched through the provider and saved as
  `amazon-<ae|sa>.titles.json` (`{"<ASIN>": {"title": …, "brand": …}}`). A result that still names no product is
  left out.
- A Noon KSA file must be real KSA data. One provider returned its UAE results relabelled as SAR (the same product
  ids, sellers and price figures); that file was thrown away and KSA was collected again with another provider.
  `provider_rows.py` refuses rows whose address or currency belongs to the other market.
- `work/provider/sources.json` (`{"amazon-ae": "<provider dataset id>", …}`) puts the provider's dataset on every
  price line, under *Read from*.

## Amazon and Noon: two lines each

A marketplace lists one product several times. On this brief, an import or seller-shipped offer on Amazon cost
two to four times the regular offer of the same brand and product group, and other sellers on Noon about twice
what noon charges itself. Counted together they would decide every median, so each marketplace has two lines:

| Line | What is on it | In market-wide comparisons |
| --- | --- | --- |
| Amazon.ae, Amazon.sa | Results shown with fast local delivery (tomorrow, today, "on your first order", with Prime) | Yes |
| Amazon.ae / .sa (imports & seller-shipped) | Results shipped from outside the country, by the seller on a later date, or without a delivery promise | No |
| Noon UAE, Noon KSA | Results sold by noon itself ("noon", "noon Grocery") | Yes |
| Noon UAE / KSA (other sellers) | Results sold by another seller on noon | No |

Amazon shows no seller in its search results, which is why the delivery wording decides there; it is kept in the
*Note* of every price line. The lines kept apart still have their own figures in *By brand and retailer* and the
head-to-head sheets — for brands that only importers sell (Gisou, TIGI, IKT) they are the only prices there are.

## How products are put into groups

- **Brand.** Lulu's own brand field decides; at Nahdi the brand has to lead the title (after a parent name at
  most: "Dabur Vatika", "Schwarzkopf Palette") or the name in the page address. A word such as "palette" inside
  another brand's product name does not count. Sub-brand names that stand in for the brand are known
  ("Excellence", "Casting", "Olia", "Ultra Doux"). On Amazon the brand is the one the search was filtered to; on
  Noon it is Noon's brand code. Noon files Vatika's oils under "Dabur" with names that leave the brand out ("Olive
  Enriched Hair Oil 300ml"): *Enriched Hair Oil* is the name of Vatika's range, so such a name is taken as Vatika.
- **Group.** Lulu's product type, refined by the title; at Nahdi, Amazon and Noon the title alone.
  - *Leave-in cream*: leave-in / leave-on creams and oil replacements. *Hair cream*: styling hair creams.
  - *Curls range*: every product of a curl range (shampoo, conditioner, cream, gel) and all Cantu products.
  - *Hair food*: products named hair food, and Palmer's hair creams in jars (Nahdi calls Palmer's Hair Food
    Formula "Palmers Hair Cream").
  - *Kit / powder / shampoo hair colour*: cream colour kits, henna powders, colour shampoos. Bleach, removers and
    root touch-up sprays are left out.
  - *Hair wax*: wax in jars and wax sticks — the sticks of IKT and TIGI are sold at Amazon and Noon only.
- **Pack.** Lulu's own pack field; elsewhere read from the title. Seller titles are read with care ("Pack of 9",
  "550 ml (275 ml x 2)", "300 ml + 170 ml", "6 Fl Oz"); two sizes with nothing that says how they belong together
  give no pack rather than a guess, a colour kit is priced as a kit, and a bundle with a different product (a body
  wash sold with a deodorant) is left out.
- **Head-to-heads.** Every Vatika hair oil belongs to the enriched hair oil range unless it is a jasmine / floral
  one or is named Jawaher or Sampanna (on 2 Dec 2026 a Jawaher oil was listed at Amazon.ae only, a Sampanna oil by
  two sellers on Noon KSA only). Parachute Advansed coconut hair oils are its enriched range; those with Biotin,
  Keratin, Vitamin E, Collagen or Peptide form the match-up named after Vatika Jawaher. Parachute Amla, Gold, Lite
  and plain coconut oil belong to none of the four.
- **Not part of the brief, so left out:** shampoos and conditioners outside curl ranges, hair masks, hot oil
  treatments, hair mayonnaise, L'Oréal Professionnel, brushes and other accessories, soap bars, care shampoos for
  coloured hair.

What was not found is written down rather than left blank: the *Brands* sheet of the final product list names every
brand of the brief, and the workbook's *Coverage* sheet shows "No product page on the list" with the reason.

## Tests

```bash
python -m unittest discover -s collector/briefs/2026-12-dabur-vs-competitors
```
