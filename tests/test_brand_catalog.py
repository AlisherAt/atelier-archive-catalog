from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from refresh import build


class BrandCatalogTests(unittest.TestCase):
    def test_local_price_and_market_only_offers(self):
        now = datetime(2026, 12, 5, tzinfo=timezone.utc)
        store = {"id": "local-1", "sourceUrl": "https://adidas.kz/item", "image": "https://adidas.kz/photo",
                 "price": 5000, "originalPrice": 10000, "currency": "KZT", "sizes": ["M"],
                 "brand": "adidas", "store": "adidas Казахстан", "title": "Tee", "category": "clothing"}
        reference = {**store, "id": "jp-1", "brand": "Nike", "sourceUrl": "https://www.nike.com/jp/launch/t/test",
                     "store": "Nike SNKRS Japan", "currency": "JPY", "referenceOnly": True}
        rates = {"JPY": {"rate": 3, "asOf": "2026-12-05", "kind": "cross", "source": "https://kaspi.kz"}}
        snapshot = build([store, reference], [{"ok": True}], rates, now)
        self.assertEqual([(p["id"], p["priceKzt"]) for p in snapshot["products"]], [("local-1", 6240)])
        self.assertEqual([p["id"] for p in snapshot["brandReferences"]], ["jp-1"])
