import unittest
from scripts.stores import category_for, footwear_facts, shop_attributes


class TaxonomyTests(unittest.TestCase):
    def test_jewelry_finish_is_not_base_metal(self):
        for finish in ("silver", "gold"):
            item = {"tags": ["finish: " + finish, "metal: plated brass"]}
            self.assertEqual(shop_attributes(item, "www.puravidabracelets.com")["Материал"], "Латунь")
        self.assertNotIn("Материал", shop_attributes({"tags": ["finish: gold", "metal: plated gold"]}, "www.puravidabracelets.com"))

    def test_silver_with_gold_plating(self):
        attrs = shop_attributes({"tags": ["filter-material-Sterling-Silver-18K-gold-plating"]}, "www.pdpaola.com")
        self.assertEqual(attrs["Материал"], "Серебро 925 пробы")
        self.assertEqual(attrs["Покрытие"], "Золото 18 карат")

    def test_boot_season_requires_product_facts(self):
        item = {"title": "Chelsea Boots Warm White", "tags": ["FW26", "winter sale"], "body_html": "Waterproof leather upper"}
        self.assertNotIn("bootSeason", footwear_facts(item, {}))
        self.assertEqual(footwear_facts(item, {"Подкладка": "Wool"})["bootSeason"], "winter")
        self.assertEqual(footwear_facts(item, {"Подкладка": "Textile, Leather + Synthetic"})["bootSeason"], "demi")
        item["body_html"] = "200 grams of insulation"
        self.assertEqual(footwear_facts(item, {"Подкладка": "Textile"})["bootSeason"], "winter")

    def test_running_activity_not_vintage_inspiration(self):
        self.assertEqual(footwear_facts({"tags": ["activity: running"]}, {})["shoeUsage"], "running")
        self.assertNotIn("shoeUsage", footwear_facts({"title": "Retro Runner", "tags": ["running-inspired", "FW26"]}, {}))
        self.assertEqual(footwear_facts({"body_html": "Comfortable running shoes for easy runs"}, {})["shoeUsage"], "running")
        self.assertNotIn("shoeUsage", footwear_facts({"body_html": "Retro running shoes inspired by 1980"}, {}))
        self.assertEqual(footwear_facts({"tags": ["Category:Sneaker", "Sneaker:Loafer"]}, {})["shoeShape"], "loafers")

    def test_bootcut_is_clothing(self):
        self.assertEqual(category_for({"title": "BOOT-CUT TRACK PANT - C/PE VELOUR", "product_type": "P 長"}), "clothing")


if __name__ == "__main__":
    unittest.main()
