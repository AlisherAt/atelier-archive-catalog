import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pricing import quote


class PricingTest(unittest.TestCase):
    def test_cheap_deep_discount(self):
        self.assertEqual(quote(50, 100, 500)["priceKzt"], 31200)

    def test_reduced_margin_preserves_measurable_savings(self):
        result = quote(78, 100, 500)
        self.assertEqual((result["priceKzt"], result["markup"], result["saving"]), (45428, 12, 9))

    def test_skip_small_discount(self):
        self.assertIsNone(quote(90, 100, 500))

    def test_expensive_offer(self):
        self.assertEqual(quote(400, 900, 500)["markup"], 15)
