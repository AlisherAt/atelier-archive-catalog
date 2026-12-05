from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from stores import Store, product_offers


class ProductVariantTests(unittest.TestCase):
    def setUp(self):
        self.store = Store("Test", "test.example", "США", "US", "USD")
        self.product = {
            "id": 41, "handle": "shirt", "title": "Oxford Shirt", "vendor": "Tailor", "product_type": "Shirt",
            "options": [{"name": "Color", "position": 1, "values": ["Green", "Blue"]},
                        {"name": "Size", "position": 2, "values": ["S", "M"]}],
            "images": [{"src": "https://cdn.shopify.com/green.jpg", "variant_ids": [1, 2]},
                       {"src": "https://cdn.shopify.com/blue.jpg", "variant_ids": [3, 4]}],
            "variants": [
                dict(id=i, option1=color, option2=size, price=price, compare_at_price="100", available=available)
                for i, color, size, price, available in [
                    (1, "Green", "S", "65", True), (2, "Green", "M", "65", True),
                    (3, "Blue", "S", "60", True), (4, "Blue", "M", "70", True)]],
        }

    def test_prices_sizes_and_images_stay_with_their_own_variant(self):
        rows = product_offers(self.store, self.product)
        self.assertEqual(len({row["id"] for row in rows}), 3)
        self.assertEqual(len({row["groupId"] for row in rows}), 1)
        self.assertEqual([(r["variantLabel"],r["price"],r["sizes"]) for r in rows],
                         [("Green", 65, ["S","M"]), ("Blue", 60, ["S"]), ("Blue", 70, ["M"])])
        for row in rows:
            self.assertTrue(row["image"].endswith(row["attributes"]["Цвет"].lower() + ".jpg"))

    def test_id_survives_stock_and_price_changes_and_legacy_links_still_resolve(self):
        before = product_offers(self.store, self.product)[0]
        changed = deepcopy(self.product)
        for v in changed["variants"][:2]:
            v["price"] = "62"
        changed["variants"][0]["available"] = False
        row = product_offers(self.store, changed)[0]
        self.assertEqual(row["id"], before["id"])
        self.assertEqual(row["sizes"], ["M"])
        self.assertTrue(row["sourceUrl"].endswith("variant=2"))
        previous_id = sha256(b"test.example:41:Green:1").hexdigest()[:20]
        self.assertIn(previous_id, row["legacyIds"])


if __name__ == "__main__":
    unittest.main()
