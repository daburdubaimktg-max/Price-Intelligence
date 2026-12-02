"""The rules of the brief, pinned on real product titles.  Run:  python -m unittest discover -s collector/briefs/2026-12-dabur-vs-competitors"""
import unittest

import nahdi_rules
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


if __name__ == "__main__":
    unittest.main()
