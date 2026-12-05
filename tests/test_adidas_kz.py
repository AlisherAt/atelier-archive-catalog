from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from adidas_kz import make_offer
from stores import Store


class AdidasKzTest(unittest.TestCase):
    def setUp(self):
        self.store = Store("adidas Казахстан", "adidas.kz", "Казахстан", "KZ", "KZT", "adidas")
        url = "https://adidas.kz/krossovki-test-ab0001"
        self.item = dict(article="AB0001", isAvailable=True, sizeChart="size_shoes",
                         url={"absolute": url}, price={"currency": "₸", "sale": 100, "first": 200},
                         productPath=["Обувь"], baseInfo={"modelNumber": "MODEL"}, displayName="Test",
                         sizes=[dict(id=1, title="36", balance=1, isAvailable=True),
                                dict(id=2, title="37", balance=0, isAvailable=True),
                                dict(id=3, title="38", balance=2, isAvailable=False)])
        self.schema = dict(brand="adidas", url=url, image="https://proxy-media.adidas.kz/images/example.jpg",
                           offers={"priceCurrency": "KZT", "availability": "https://schema.org/InStock",
                                   "sku": "AB0001", "price": 100})

    def test_exact_size_stock_only(self):
        row = make_offer(self.store, self.item, self.schema)
        self.assertEqual(row["sizes"], ["36"])
        self.assertEqual(row["sizeSkus"], {"36": "1"})
        self.assertEqual(row["price"], 100)

    def test_cart_only_discount_does_not_qualify(self):
        self.item["price"].update(first=100, couponPrice=80)
        self.assertIsNone(make_offer(self.store, self.item, self.schema))

    def test_size_article_and_public_price_must_match(self):
        for key, value in [("sku", "ZZ0000"), ("price", 80), ("priceCurrency", "USD")]:
            with self.subTest(key=key):
                changed = {**self.schema, "offers": {**self.schema["offers"], key: value}}
                self.assertIsNone(make_offer(self.store, self.item, changed))
