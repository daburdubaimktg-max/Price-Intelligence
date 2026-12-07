"""The rules of the brief, pinned on real product titles.  Run:  python -m unittest discover -s collector/briefs/2026-12-dabur-vs-competitors"""
import unittest

import marketplace_rules
import nahdi_rules
import provider_rows
import scope


class LuluRecords(unittest.TestCase):
    """Lulu states a brand and a product type with every product."""

    def check(self, name, brand, product_type, expected):
        self.assertEqual(scope.classify(name, brand, product_type), expected, name)

    def test_the_shop_brand_decides_and_the_product_type_gives_the_group(self):
        self.check("Dabur Vatika Naturals Magical Saffron Body Wash 2 x 500 ml", "Vatika", "Shower Gel & Body Wash", ("Vatika", "Body wash"))
        self.check("Lux Magical Orchid Opulent Fragrance Body Wash 700 ml", "Lux", "Shower Gel & Body Wash", ("Lux", "Body wash"))
        self.check("Himalaya Anti-Hairfall Hair Cream 140 ml", "Himalaya", "Hair Cream", ("Himalaya", "Hair cream"))
        self.check("Elsada Long Lasting Hold Styling Gel 250 ml", "Elsada", "Hair Gel", ("Elsada", "Hair gel"))
        self.check("Emami 7 Oils in One Black Seed Hair Oil 200 ml", "Emami", "Hair Oil", ("Emami", "Hair oil"))
        self.check("Garnier Color Olia 6.60 Intense Red 1 pkt", "Garnier", "Permanent Colorants", ("Garnier", "Kit hair colour"))
        self.check("Vatika Naturals Henna Natural Black 1 Hair Colour 60 g", "Vatika", "Henna Colorants", ("Vatika", "Powder hair colour"))

    def test_a_brand_counts_only_in_the_groups_it_was_asked_for(self):
        self.check("Parachute Body Wash Virgin Coconut Oil Vitamin E 400 ml", "Parachute", "Shower Gel & Body Wash", ("Parachute", None))
        self.check("Gatsby Hair Wax Hard & Free 75 g", "Gatsby", "Hair Gel", ("Gatsby", None))
        self.check("Dove Intense Repair Shampoo 400 ml", "Dove", "Shampoo", ("Dove", None))
        self.check("Koleston Naturals 3/66 Violet 1 pkt", "Koleston", "Permanent Colorants", (None, None))

    def test_the_title_refines_the_group(self):
        self.check("VIP Natural Black Hair Color Shampoo 180 ml", "VIP", "Shampoo", ("VIP", "Shampoo hair colour"))
        self.check("Garnier Men Shampoo Color 3.0 Black Brown 1 pkt", "Garnier", "Permanent Colorants", ("Garnier", "Shampoo hair colour"))
        self.check("Dabur Amla Hair Serum Snake Oil 50 ml", "Dabur", "Hair Oil", ("Dabur Amla", "Hair serum"))
        self.check("Pantene Pro-V Curlastic Sulfate-Free Shampoo 400 ml", "Pantene", "Shampoo", ("Pantene", "Curls range"))
        self.check("Pantene Pro-V Hair Oil Replacement Leave On Cream Daily Care 275 ml", "Pantene", "Hair Cream", ("Pantene", "Leave-in cream"))
        self.check("Sunsilk Defined Curls Leave On Cream 200 ml", "Sunsilk", "Hair Cream", ("Sunsilk", "Leave-in cream"))
        self.check("Sunsilk Honey Anti-Breakage Styling Hair Cream 275 ml", "Sunsilk", "Hair Cream", ("Sunsilk", "Hair cream"))
        self.check("Garnier Ultra Doux Mythic Olive 200 ml", "Garnier", "Hair Cream", ("Garnier", "Leave-in cream"))
        self.check("Parachute Advansed Coconut & Honey Leave In Cream 200 ml", "Parachute", "Hair Cream", ("Parachute", "Hair cream"))
        self.check("Parachute Advansed Hydra Curls Defining Gel 250 ml", "Parachute", "Hair Gel", ("Parachute", "Curls range"))
        self.check("Dabur Vatika Shea Butter & Castor Natural Hair Food Formula 150 ml", "Vatika", "Hair Cream", ("Vatika", "Hair food"))
        self.check("Palmer's Bergamot Formula Conditioning Hair Cream 150 g", "Palmer's", "Hair Cream", ("Palmer's", "Hair food"))
        self.check("Vatika Naturals Strong Hold Medium Shine Shimmer Styling Wax Natural Extracts of Bamboo For Men 150 ml", "Vatika", "Hair Gel", ("Vatika", "Hair wax"))

    def test_what_is_not_part_of_the_brief_is_left_out(self):
        self.check("Vatika Hair Fall Control Hair Mayonnaise For Weak & Falling Hair 500 ml", "Vatika", "Hair Cream", ("Vatika", None))
        self.check("Vatika Naturals Hammam Zaith Hot Oil Treatment For Hair Fall Control 500 g", "Vatika", "Hair Treatments & Mask", ("Vatika", None))
        self.check("Garnier Ultra Doux 3-in-1 Anti-Breakage Hair Food 390 ml", "Garnier", "", ("Garnier", None))
        self.check("Garnier Olivia Bleach Kit & Bonding Care with Flower Oil 1 pkt", "Garnier", "Permanent Colorants", ("Garnier", None))
        self.check("Garnier Hair Color Naturals Honey Blonde without Bleach 8.31 1 pkt", "Garnier", "Permanent Colorants", ("Garnier", "Kit hair colour"))
        self.check("L'Oreal Paris Magic Retouch Concealer Spray Black 75 ml", "L'Oreal Paris", "Permanent Colorants", ("L'Oréal", None))
        self.check("L'Oreal Paris Studio Line Special Fx Out Of Bed 150 ml", "L'Oreal Paris", "Hair Cream", ("L'Oréal", None))
        self.check("Lifebuoy Bodywash Total 10 300 ml + Handwash 180 ml", "Lifebuoy", "Shower Gel & Body Wash", ("Lifebuoy", None))

    def test_a_dabur_line_filed_under_vatika_is_not_called_vatika(self):
        self.check("Dabur Cool King Cooling Hair Oil 200 ml", "Vatika", "Hair Oil", ("Dabur", "Hair oil"))
        self.check("Palette Intensive Color Creme 7-1 Cool Medium Blonde 1 pkt", "Schwarzkopf", "Permanent Colorants", ("Palette", "Kit hair colour"))
        self.check("Schwarzkopf Got2b Glued Spiking Wax 75 ml", "Schwarzkopf", "Hair Gel", (None, None))


class NahdiTitles(unittest.TestCase):
    """Nahdi states neither: the title on the page decides, the name in the page address helps."""

    def check(self, title, expected, slug=""):
        self.assertEqual(nahdi_rules.classify(title, slug or title.lower()), expected, title)

    def test_the_brand_has_to_lead_the_title(self):
        self.check("Relove Colour Cult Brow Palette Dark", (None, None))
        self.check("Wet Wild Color Icon 10 Pan Palette Comfort Zone 10 g", (None, None))
        self.check("Schwarzkopf Palette Intensive Color Creme 1-0 Black", ("Palette", "Kit hair colour"))
        self.check("Dabur Vatika Hair Cream Coconut 140 ml", ("Vatika", "Hair cream"))
        self.check("Dabur-Amla Cream Protein For Weak & Breaking Hair 125/140 Ml", ("Dabur Amla", "Hair cream"))

    def test_sub_brand_names_and_the_page_address_carry_the_brand(self):
        self.check("Excellence Hair Color Dark Brown 3.0", ("L'Oréal", "Kit hair colour"))
        self.check("Casting L'Oreal 415 Iced Brown", ("L'Oréal", "Kit hair colour"), slug="casting hair color iced brown 415")
        self.check("Ultra Doux Grape M Leave In Ba200ml 002", ("Garnier", "Leave-in cream"))
        self.check("Loreal Professionnel Aminexil Hair Loss Serum 90ml", (None, None))

    def test_groups_read_from_titles(self):
        self.check("Vatika Body Wash Bold Mimosa 500ml", ("Vatika", "Body wash"))
        self.check("Vatika Oil Replacement Hair Fall Control 300 ml", ("Vatika", "Leave-in cream"))
        self.check("Vatika Curls Leave In Hair Cream 300 Ml", ("Vatika", "Curls range"))
        self.check("Vatika Hair Wax Extra Strong 150 ml", ("Vatika", "Hair wax"))
        self.check("Dabur Vatika Henna Blue Black 6x10GM Sachet", ("Vatika", "Powder hair colour"))
        self.check("Vatika Henna Color Shampoo Black 20 ml", ("Vatika", "Shampoo hair colour"))
        self.check("Vatika Hair Color Creme Dark Brown 3.0", ("Vatika", "Kit hair colour"))
        self.check("Dabur Vatika Hair Gel Strong Hold 250 ml", ("Vatika", "Hair gel"))
        self.check("Dabur Vatika Gel Cream Wet Look 250 ml", ("Vatika", "Hair gel"))
        self.check("Dabur Amla Snake Oil Heat Protect 50 ml", ("Dabur Amla", "Hair serum"))
        self.check("Palmers Hair Cream Anti Dandruff 150 gm", ("Palmer's", "Hair food"))
        self.check("Parachute - Gold Cnut & Amla-Cream 140ml", ("Parachute", "Hair cream"))
        self.check("Sunsilk Hair Cream Curls Moisture Argan 275ml", ("Sunsilk", "Hair cream"))
        self.check("Dabur Vatika Hair Cream Olive, Henna & Almond 210 Ml", ("Vatika", "Hair cream"))
        self.check("Dabur Vatika Henna Natural Brown 60 gm", ("Vatika", "Powder hair colour"))
        self.check("Parachute Advansed Hair Oil Coconut & Onion - 140 ml", ("Parachute", "Hair oil"))
        self.check("Olaplex Bonding Oil No7 30ml", ("Olaplex", "Hair oil"))
        # titles as the marketplaces write them
        self.check("Gatsby Water Gloss Hyper Solid | Extra Strong Setting Power Gives Extreme Hairtsyles | 150gm", ("Gatsby", "Hair gel"))
        self.check("Palmer's Coconut Oil Formula Moisture GRO Hairdress for Dry, Damaged Hair 150 g", ("Palmer's", "Hair food"))
        self.check("Palmer's Hair Success Gro Treatment 100g", ("Palmer's", "Hair food"))
        self.check("Tigi Bed Head Hair Stick, 2.57 Ounce", ("TIGI", "Hair wax"))
        self.check("NIVEA SHOWER PURE IMPACT FOR MEN 250ML x2", ("Nivea", "Body wash"))
        self.check("EKMIVEDA Ayurvedic Castor & Rosemary Oil For Hair Density With Bhringraj. Hair Loss Treatment For Women & Men, 70 mL", ("Ekmiveda (as written)", "Hair oil"))
        self.check("Garnier Color Shampoo Retouch Permanent Hair Colour Dark Brown", ("Garnier", "Shampoo hair colour"))

    def test_left_out(self):
        self.check("Dabur Vatika Conditioner Henna Exract 400ml", ("Vatika", None))
        self.check("Vatika Shampoo Henna 200 ml", ("Vatika", None))
        self.check("Vatika Hair Mayonnaise Repair and Restore 500 mL", ("Vatika", None))
        self.check("Olia Garnier Hair Color Bleach No Ammonia", ("Garnier", None))
        self.check("Dove Hair Serum Msk Nourish Oil 220ml", ("Dove", None))
        self.check("Cantu Thick Detangle Comb", ("Cantu", None))
        self.check("Loreal Paris Infaillible 24h Tinted Serum 1 2 Rosy Light", ("L'Oréal", None))
        self.check("Dabur Herbolene Aloe Vera Gel Petroleum Jelly 540 ml", ("Dabur", None))
        self.check("Parachute Naturalz Organic Virgin Coconut Oil - 200 ml", ("Parachute", None))
        self.check("Parachute Virgin Coconut Oil 500 ml", ("Parachute", None))
        self.check("Garnier Color Sensation Root Retouch Hair Color, 5.0 Brown", ("Garnier", None))
        self.check("Palmer's Cocoa Butter Formula Body Lotion 250 ml", ("Palmer's", None))
        self.check("Vatika Naturals Hammam Zaith Hot Oil Treatment 500 g", ("Vatika", None))

    def test_pack_sizes_from_titles(self):
        packs = {
            "Dettol Original Shower Gel & Body Wash, Pine Scent, 250ml x 2": "2 x 250 ml", "Dove Body Wash Deeply Nourish 2 Pack20off 250ml": "2 x 250 ml",
            "Dove Deeply Nourishing Body Wash,Original, 250 ml + Loofah": "250 ml", "Lifebuoy Body Wash Charcoal Mint 300 Mlloofah": "300 ml",
            "Vip Hair Colour Shampoo - 2x180 ml Black": "2 x 180 ml", "Dabur Vatika Henna Blue Black 6x10GM Sachet": "6 x 10 g", "Lux Body Wash 500 ml + 250ml": "500 ml + 250 ml",
            "Dabur-Amla Cream Protein 125/140 Ml": "140 ml", "Dove Men + Care Body Wash, Clean Comfort, 400 ml": "400 ml", "Dove Shower Gel 1 L": "1000 ml",
            "VIP Express Hair Color Shampoo - 6 Pack": "", "Vatika Hair Color Creme Black": "",
        }
        for title, expected in packs.items():
            self.assertEqual(nahdi_rules.pack_from(nahdi_rules.tidy(title)), expected, title)


class MatchUps(unittest.TestCase):
    def test_the_four_named_oil_match_ups(self):
        duel = lambda brand, name: scope.head_to_head(brand, "Hair oil", name)
        self.assertEqual(duel("Vatika", "Vatika Naturals Olive Enriched Hair Oil Nourish & Protect 200 ml"), scope.H2H["enriched"])
        self.assertEqual(duel("Vatika", "Vatika Onion Hair Oil 300 ml"), scope.H2H["enriched"], "the titles often leave “enriched” out")
        self.assertEqual(duel("Vatika", "Vatika Jasmine Coconut Hair Oil 250 ml"), scope.H2H["florals"])
        self.assertEqual(duel("Parachute", "Parachute Flora Jasmin Hair Oil 300 ml"), scope.H2H["florals"])
        self.assertEqual(duel("Parachute", "Parachute Sampoorna Hair Oil 275 ml"), scope.H2H["sampanna"])
        self.assertEqual(duel("Parachute", "Parachute Advansed Coconut Hair Oil With Biotin 300 ml"), scope.H2H["jawaher"])
        self.assertEqual(duel("Parachute", "Parachute Advansed Aloe Vera Enriched Coconut Hair Oil 250 ml"), scope.H2H["enriched"])
        self.assertEqual(duel("Parachute", "Parachute Advansed Almond Coconut Hair Oil 300 ml"), scope.H2H["enriched"])
        self.assertEqual(duel("Parachute", "Parachute Advansed Hair Oil Coconut & Onion - 140 ml"), scope.H2H["enriched"])
        for outside in ("Parachute Amla Keratin Hair Oil 500 ml", "Parachute Gold Hair Oil Thick Strong 400 ml", "Parachute Lite Coconut Hair Oil 150 ml", "Parachute Hair Oil For Strong Hair 300 Ml"):
            self.assertIsNone(duel("Parachute", outside), outside)
        self.assertIsNone(scope.head_to_head("Vatika", "Hair cream", "Vatika Styling Hair Cream 140 ml"))
        self.assertIsNone(scope.head_to_head("Emami", "Hair oil", "Emami 7 Oils in One Hair Oil 200 ml"))
        # the two named ranges, as the marketplaces list them
        self.assertEqual(duel("Vatika", "Vatika Naturals Jawaher Coconut Hair Oil 300ml , 100% Pure Coconut Oil for 10x Hair Nourishment"), scope.H2H["jawaher"])
        self.assertEqual(duel("Vatika", "Vatika Sarv-Guna Sampanna Coconut Hair Oil, 150ml - Fights Greying & Split Ends"), scope.H2H["sampanna"])


class Marketplaces(unittest.TestCase):
    """Amazon and Noon: titles written by sellers, and several sellers for one product."""

    def test_packs_are_read_from_seller_titles(self):
        packs = {
            ("Gatsby Japan Water Gloss Super Hard 30g each Pack of 9 Hair Styling Gel for Men Level 5", "Hair gel"): "9 x 30 g",
            ("Gatsby Japan Water Gloss - Super Hard, 75g (Set of 4) , Hair Styling Gloss for Men", "Hair gel"): "4 x 75 g",
            ("Bajaj Almond Drops Hair Oil, 3ml (Pack of 100)", "Hair oil"): "100 x 3 ml",
            ("3x Brylcreem ORIGINAL LIGHT GLOSSY HOLD Mens Hair Styling Cream RED TUB 150ml", "Hair cream"): "3 x 150 ml",
            ("Dove Pampering Shea Butter & Warm Vanilla Body Wash 500ml × 2Pcs", "Body wash"): "2 x 500 ml",
            ("2 Pcs Hair Wax Stick(75gx2) Hair Pomade Stick", "Hair wax"): "2 x 75 g",
            ("Henna Speedy Hair Dye Shampoo - Natural Brown #5, 4 x 30ml (Pack of 4)", "Shampoo hair colour"): "4 x 30 ml",
            ("Dabur Vatika Enriched Coconut Hair Oil - 550 ml (275 ml x 2) , For Strong, Thick & Shiny Hair", "Hair oil"): "2 x 275 ml",
            ("Dabur Almond Hair Oil 600ml (300ml*2)", "Hair oil"): "2 x 300 ml",
            ("Vatika Naturals Repair & Restore Hair Serum 47ml , Black Seed, Castor & Garlic , Clear 47.0ml", "Hair serum"): "47 ml",
            ("Guava & Ginger Baobab Oil Daily Hair Lotion (355 ml) – Daily Moisturizing Hair Lotion, 12 fl oz 354 ml", "Curls range"): "355 ml",
            ("Dabur Amla Hair Oil (2x300 ml) , 10X Stronger Hair , Enriched with Amla", "Hair oil"): "2 x 300 ml",
            ("Vatika Naturals Turkish Blackseed Hair Cream 140 ml x 2 , 2x Stronger Hair", "Hair cream"): "2 x 140 ml",
            ("Parachute Advansed Keratin Protein Coconut Hair Oil, 300 ml + 170 ml", "Hair oil"): "300 ml + 170 ml",
            ("Dabur Amla Hair Oil, 450ml + Free 45ml Amla Hair oil", "Hair oil"): "450 ml + 45 ml",
            ("Pantene Pro-V Curlastic Sulfate-Free Shampoo 400ml + Deep Moisturizing Conditioner 360ml + Leave-On Cream 270ml", "Curls range"): "400 ml + 360 ml + 270 ml",
            ("Cantu Tea Tree & Jojoba Hair & Scalp Oil With Shea Butter, 6 Fl Oz", "Curls range"): "177 ml",
            ("Cantu Shea Butter For Natural Hair Define & Shine Custard,12Oz (340G)", "Curls range"): "340 g",
            ("Dabur Amla Hair Oil For Strong, Long And Thick Hair 550 Ml, Multi, 550 Milliliter (Pack Of 1)", "Hair oil"): "550 ml",
            # not said clearly: no pack rather than a guess
            ("Olia No Ammonia 60% Oil-Rich Permanent Hair Color 2.0 Black 50g 50g 12ml", "Kit hair colour"): "",
            ("Intensive Color Crème 3-65, Dark Chocolate 50+50+10ml", "Kit hair colour"): "",
            ("Cantu Shea Butter Leave-In Conditioning Repair Cream – 453g 453kg", "Curls range"): "",
            ("Garnier Fructis Sleek Shine Leave In Conditioning Cream 10.2 Ounce (3 Pack)", "Leave-in cream"): "",
            ("Vatika Naturals Hair Oil", "Hair oil"): "",
        }
        for (title, group), expected in packs.items():
            self.assertEqual(marketplace_rules.pack_of(title, group), (expected, ""), title)

    def test_a_bundle_with_a_different_product_is_left_out(self):
        for title, group in [
            ("Nivea Bath Care Shower Gel Cool Kick for Men 250ml with Nivea Deo Cool Kick Roll On 50ml", "Body wash"),
            ("Lux Body Wash Magical Orchid Body Wash 1L (1 Pack) & Lux Purple Magical Soap Bars 6 Pack (80g)", "Body wash"),
            ("Emami 7 Oils In One Non Sticky Hair Oil 500ml And Emami Fair Handsome Long Lasting Radiance Cream 60g", "Hair oil"),
            ("Vatika Naturals Hammam Zaith 1kg (Deep Conditioning) + Hair Serum 47ml (Frizz Control)", "Hair serum"),
        ]:
            self.assertEqual(marketplace_rules.pack_of(title, group), ("", marketplace_rules.BUNDLE), title)

    def test_regular_offers_are_told_from_imports_and_other_sellers(self):
        regular, other = marketplace_rules.REGULAR, marketplace_rules.OTHER
        for delivery, expected in [
            ("FREE delivery Fri, 4 Dec on your first orderOr fastest delivery Tomorrow, 3 Dec", regular),
            ("FREE delivery within 15 mins on orders over SAR 50 with Prime", regular),
            ("FREE delivery on your first orderTemporarily out of stock.", regular),
            ("FREE delivery 12 - 15 DecShips from outside UAE", other),
            ("FREE delivery Tue, 8 Dec on SAR 200 of eligible international itemsOr fastest delivery Sat, 5 Dec", other),
            ("FREE delivery 8 - 10 Dec", other), ("SAR 12 delivery", other), ("", other), (None, other),
        ]:
            self.assertEqual(marketplace_rules.amazon_offer(delivery), expected, delivery)
        self.assertEqual([marketplace_rules.noon_offer(seller) for seller in ("noon", "noon Grocery", "NOUR AL HUDA", "", None)], [regular, regular, other, other, other])
        amazon = provider_rows.RETAILERS[("amazon", "ae")]
        self.assertEqual(provider_rows.line_of("amazon", amazon, regular)[0], "Amazon.ae")
        self.assertEqual(provider_rows.line_of("amazon", amazon, other)[:3], ("Amazon.ae (imports & seller-shipped)", "AE", "AED"))
        self.assertEqual(provider_rows.line_of("noon", provider_rows.RETAILERS[("noon", "sa")], other)[0], "Noon KSA (other sellers)")

    def test_noon_brand_codes(self):
        self.assertEqual(provider_rows.noon_brand("vatika_naturals", "Mesmerizing Jasmine Body Wash"), "Vatika")
        self.assertEqual(provider_rows.noon_brand("dabur", "Olive Enriched Hair Oil 300ml"), "Vatika", "“Enriched Hair Oil” is Vatika's range; Noon files it under Dabur")
        self.assertEqual(provider_rows.noon_brand("dabur", "Amla Hair Oil For Long Strong And Dark Hair 300ml"), "Dabur Amla")
        self.assertEqual(provider_rows.noon_brand("dabur", "Jasmine Hair Oil 300ml"), "Dabur", "nothing in the name says whose jasmine oil this is")
        self.assertEqual(provider_rows.noon_brand("schwarzkopf", "Got2b Glued Spiking Wax"), None)
        self.assertEqual(provider_rows.noon_brand("schwarzkopf", "Palette Intensive Color Creme 5-68"), "Palette")
        self.assertEqual(provider_rows.noon_brand("head_and_shoulders", "Anti-Dandruff Shampoo"), None)

    def test_groups_read_from_marketplace_titles(self):
        group = provider_rows.group_of
        self.assertEqual(group("Vatika", "Oil Fusion Colouring Kit"), "Kit hair colour")
        self.assertEqual(group("Vatika", "Permanent Hair Color Creme Colouring Cream Tube + Developer Milk Bottle"), "Kit hair colour", "a kit that names its developer")
        self.assertIsNone(group("Garnier", "Garnier Olia Developer 60 ml"), "a developer on its own")
        self.assertEqual(group("L'Oréal", "L'Oreal Paris Elvive Extraordinary Oil Serum 100 ml", "hair serum"), "Hair serum")
        self.assertIsNone(group("Dettol", "Dettol Antibacterial Soap Bar Multipack, 2 X 100g, Total 200g, Body Cleanser"))
        self.assertIsNone(group("Nivea", "Complete Summer Regime Kit Soft 300Ml Moisturizing Cream & Water Lily 250Ml Refreshing Shower Gel"))
        self.assertIsNone(group("Indē Wild", "indē wild Champi Sleek Stick , Hair Taming Stick With Champi Oil Concentrate"))
        self.assertIsNone(group("Garnier", "Garnier Ultra Doux Shampoo Colour Argan Cranberry 300 ml"), "a care shampoo for coloured hair")
        self.assertEqual(group("Garnier", "Men Shampoo Color 1.0 Natural Black 20ml"), "Shampoo hair colour")
        self.assertEqual(scope.brand_of("Royal Henna Hair Colour 10-Pieces, Red"), "Royal")
        self.assertIsNone(scope.brand_of("Royal Herbs Henna 500g"), "another brand that starts with the same word")
        self.assertTrue(provider_rows.only_a_brand("L'Oreal Paris", "L'Oréal"))
        self.assertFalse(provider_rows.only_a_brand("L'Oreal Paris Excellence Creme 4 Brown", "L'Oréal"))


if __name__ == "__main__":
    unittest.main()
