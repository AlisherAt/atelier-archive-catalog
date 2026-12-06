from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from stores import STORES, audience_for, category_for, choose_models, read_collection, product_offers


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.store = next(s for s in STORES if s.name == "Everlane")
        self.product = dict(id=78, title="Relaxed Shirt | Navy", vendor="Everlane", product_type="Woven Tops",
            tags=["female"], handle="shirt", options=[dict(name="Size", position=1, values=["XS", "S"])],
            images=[dict(src="https://cdn.shopify.com/a.jpg")],
            variants=[dict(id=104, option1="S", available=True, price=50, compare_at_price=100)])

    def test_colour_siblings_and_stock(self):
        row, = product_offers(self.store, self.product)
        other, = product_offers(self.store, {**self.product, "id":79,"title":"Relaxed Shirt | Red"})
        self.assertEqual(row["groupId"], other["groupId"])
        self.assertNotEqual(row["id"], other["id"])
        self.assertEqual((row["sizes"],row["variantLabel"],row["gender"]), (["S"],"Navy","women"))
        self.assertFalse(product_offers(self.store, {**self.product,"vendor":"Unknown"}))
        self.product["variants"][0]["available"] = False
        self.assertFalse(product_offers(self.store, self.product))

    def test_department_and_accessories(self):
        self.assertEqual(audience_for({"tags":["department:women"]}), "women")
        self.assertEqual(audience_for({"title":"Men's Wool Shoes"}), "men")
        self.assertEqual(category_for({"title":"Button Down Blouse"}), "clothing")
        self.assertIsNone(category_for({"title":"D Ring Belt"}))

    def test_spread_and_model_budget(self):
        rows = [dict(groupId=i,category="shoes",brand="A") for i in range(20)]
        rows.insert(0,dict(rows[0]))
        rows.append(dict(groupId=21,category="jewelry",brand="B"))
        self.assertEqual(choose_models(rows,4),{0,1,2,21})

    @patch("stores.PAGE_SIZE",1)
    def test_first_page_preserved_if_second_page_limited(self):
        import json
        class Client:
            def read(client,path):
                if "page=2" in path:
                    raise HTTPError(path,429,"rate limited",{},None)
                return json.dumps({"products":[self.product]})
        report = {}
        self.assertEqual(len(read_collection(Client(),self.store,report)),1)
        self.assertTrue(report["partial"])
