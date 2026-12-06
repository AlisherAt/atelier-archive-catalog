import base64
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from stores import STORES, product_offers
from uniqlo import japan_rows, korea_rows, korea_ids, verified_japan


class RegionalCatalogTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 6, 6, tzinfo=timezone.utc)
        self.jp = next(s for s in STORES if s.name == "UNIQLO Japan")
        self.kr = next(s for s in STORES if s.name == "UNIQLO Korea")

    def jp_listing(self, history):
        record = dict(n="フランネルシャツ",f=["値下げ"],g=["メンズ"],o=["09"],h=history)
        zipped=gzip.compress(json.dumps({"E123456-000": record}).encode())
        return japan_rows('const b64="'+base64.b64encode(zipped).decode()+'"', self.jp, self.now)

    def test_jp_real_prior_not_highest_variant_or_stale_prices(self):
        self.assertEqual(self.jp_listing([["2026-12-06",1990,4990]]),[])
        self.assertEqual(self.jp_listing([["2026-11-30",2990,2990],["2026-12-02",1990,4990]]),[])
        row, = self.jp_listing([["2026-11-30",2990,2990],["2026-12-06",1990,4990]])
        self.assertEqual((row["price"],row["originalPrice"],row["currency"]),(1990,2990,"JPY"))
        self.assertTrue(row["requestSize"])
        self.assertEqual(row["sizes"], [])

    def test_kr_stock_belongs_to_each_colour_and_date(self):
        pid = "E123456-000"
        self.assertEqual(korea_ids('<a href="/uniqlo/E123456-000/">데님셔츠 25%</a>'),[pid])
        item = dict(id=1,productId=pid, name="데님셔츠", url="https://www.uniqlo.com/kr/ko/products/"+pid,
            thumbnail="/img/abc1/sample.webp",checkedAt="2026-12-06 03:11:23",stockCheckedAt="2026-12-06 02:00:00",
            genders="W", originalPrice=39900, currentPrice=29900,payPrice=29900,soldOut=False,
            axes=[dict(name="색상",values=["NAVY","WHITE"]),dict(name="사이즈",values=["S","M"])],
            options=[dict(name="NAVY / S",isAvailable=True,stockQty=2,addPrice=0),
                     dict(name="WHITE / M",isAvailable=False,stockQty=0,addPrice=0)])
        def read():
            return korea_rows(json.dumps({"product":item},separators=(",",":")),pid,self.kr,self.now)
        row, = read()
        self.assertEqual((row["currency"],row["variantLabel"],row["sizes"]),("KRW","NAVY",["S"]))
        item["stockCheckedAt"]="2026-11-15 00:00:00"
        self.assertTrue(read()[0]["requestSize"])
        item["checkedAt"]="2026-11-15 00:00:00"
        self.assertEqual(read(),[])

    def test_japan_photo_must_exist_on_the_brand_cdn(self):
        class Images:
            root="https://image.uniqlo.com"
            def read(self,path,check_photo):
                return check_photo and "/AsianCommon/" in path
        rows = self.jp_listing([["2026-11-30",2990,2990],["2026-12-06",1990,1990]])
        row, = verified_japan(rows,Images())
        self.assertIn("/AsianCommon/",row["image"])
        self.assertNotIn("photoCodes",row)

    def test_everlane_dimensions_are_sizes(self):
        store = next(s for s in STORES if s.name == "Everlane")
        product = dict(id=123, vendor="Everlane",title="Slim Jean | Blue",product_type="Denim",handle="slim",
            images=[dict(src="https://cdn.shopify.com/sample.jpg")],
            options=[dict(name="Waist",position=1),dict(name="Length",position=2)],
            variants=[dict(id=1,price=40,compare_at_price=90,option1="30",option2="32",available=True)])
        row, = product_offers(store,product)
        self.assertEqual((row["sizes"],row["variantLabel"]),(["W30x32"],"Blue"))
