from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from nike_sale import item_row
from stores import Store


class NikeSaleTest(unittest.TestCase):
    def setUp(self):
        self.store = Store("Nike SNKRS Japan", "www.nike.com", "Япония", "JP", "JPY")
        self.url = "https://www.nike.com/jp/launch/t/sample"
        self.now = datetime.now(timezone.utc)
        size = {"available": True, "level": "LOW", "method": "SHIP",
                "country_specifications": [{"country": "JP", "localized_size": "25", "localized_size_prefix": "JP"}]}
        self.item = {"merchGroup": "JP", "currency": "JPY", "isActive": True, "merchStatus": "ACTIVE",
                     "exclusiveAccess": False, "discounted": True, "title": "Example", "styleColor": "AB1234-001",
                     "imageSrc": "https://static.nike.com/a/images/example.jpg", "productType": "FOOTWEAR",
                     "currentPrice": 5000, "fullPrice": 9000, "skus": [size]}

    def test_requires_local_shippable_stock_for_each_size(self):
        size = self.item["skus"][0]
        self.item["skus"].extend([
            {**size, "level": "OOS", "country_specifications": [{"country": "JP", "localized_size": "26"}]},
            {**size, "method": "PICKUP", "country_specifications": [{"country": "JP", "localized_size": "27"}]},
            {**size, "country_specifications": [{"country": "US", "localized_size": "10"}]},
        ])
        row = item_row(self.item, self.store, self.url, self.now)
        self.assertEqual(row["sizes"], ["JP 25"])
        self.assertEqual((row["price"], row["originalPrice"]), (5000, 9000))

    def test_equal_prices_and_member_exclusives_are_not_offers(self):
        for change in ({"currentPrice": 9000}, {"exclusiveAccess": True}, {"merchGroup": "US"},
                       {"commerceEndDate": "2000-01-01T00:00:00Z"}):
            with self.subTest(change=change):
                self.assertIsNone(item_row({**self.item, **change}, self.store, self.url, self.now))
