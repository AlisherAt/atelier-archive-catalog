"""Collect in-stock, discounted variants from a bounded list of brand and retail storefronts."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from html import unescape
import gzip
import json
from pathlib import Path
import re
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit, urljoin
from urllib.request import build_opener, HTTPRedirectHandler, Request


AGENT = "AtelierCatalog"
PAGE_SIZE = 250
MAX_PAGES = 2
MAX_BYTES = 24 * 1024 * 1024


@dataclass(frozen=True)
class Store:
    name: str
    domain: str
    region: str
    country: str
    currency: str
    own_brand: str = ""
    sale_tag: str = ""


# Metadata country and base currency are checked on every run.
STORES = (
    Store("Asphaltgold", "www.asphaltgold.com", "Европа", "DE", "EUR"),
    Store("Slam Jam", "slamjam.com", "Европа", "IT", "EUR"),
    Store("UNDEFEATED", "undefeated.com", "США", "US", "USD"),
    Store("John Elliott", "www.johnelliott.com", "США", "US", "USD"),
    Store("EF Collection", "www.efcollection.com", "США", "US", "USD", "EF Collection", "final-sale"),
    Store("PDPAOLA Outlet", "www.pdpaola.com", "Европа", "ES", "EUR", "PDPAOLA", "outlet"),
    Store("COVERCHORD", "coverchord.com", "Япония", "JP", "JPY"),
    Store("Okayama Denim", "www.okayamadenim.com", "Япония", "JP", "USD"),
    Store("HYEIN SEO", "hyeinseo.com", "Корея", "KR", "KRW", "HYEIN SEO"),
    Store("POST ARCHIVE FACTION", "postarchivefaction.com", "Корея", "KR", "KRW", "POST ARCHIVE FACTION"),
    Store("6pm", "www.6pm.com", "США", "US", "USD"),
    Store("29CM · The Barnnet", "www.29cm.co.kr", "Корея", "KR", "KRW", "The Barnnet"),
)

PATTERNS = {
    "shoes": r"\b(sneakers?|footwear|shoe[s]?|boot[s]?|loafers?|moccasins?|sandals?|slippers?|derby|oxfords?)\b|スニーカー|シューズ",
    "jewelry": r"\b(earrings?|bracelets?|rings?|necklaces?|pendants?|ear\s*cuffs?|jewell?ery|bangles?|studs?)\b|ジュエリー",
    "clothing": r"\b(clothing|apparel|sweaters?|sweatpants?|sweatshirts?|shirts?|tees?|jackets?|blazers?|parkas?|cardigans?|coats?|jeans?|denim|trousers?|pants?|skirts?|dresses?|shorts?|knitwear|hoodies?|hoody|pullovers?|polos?|vests?|swimsuits?|tops?|knits?|jerseys?|outerwear|jumpsuits?|bottoms?)\b|アウター|トップス|シャツ|パンツ",
}
EXCLUDE = re.compile(r"\b(key\s*(rings?|chains?)|gift\s*cards?|bags?|shoe\s*care|laces?|hat[s]?|socks?|tote[s]?|posters?|caps?|wallets?|pins?|charms?\s+for\s+bags?|box(es)?|cases?|replicas?|pre[- ]owned|second[- ]hand)\b", re.I)


class NoRedirect(HTTPRedirectHandler):
    """Only contact the reviewed host and market. Detect domain or locale changes."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def robot_groups(body):
    groups, agents, rules = [], [], []
    for line in body.splitlines():
        key, sep, value = line.split("#", 1)[0].strip().partition(":")
        if not sep:
            continue
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if rules:
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(value.lower())
        elif agents and key in ("allow", "disallow", "crawl-delay"):
            rules.append((key, value))
    groups.append((agents, rules))
    selected = [r for a, r in groups if any(x != "*" and x in AGENT.lower() for x in a if x)]
    if not selected:
        selected = [r for a, r in groups if "*" in a]
    return [rule for group in selected for rule in group]


def allowed(rules, path):
    matches = [(0, True)]
    for key, value in rules:
        if key == "crawl-delay" or not value:
            continue
        pattern = re.escape(value.rstrip("$")).replace(r"\*", ".*")
        if re.match(pattern + ("$" if value.endswith("$") else ""), path):
            matches.append((len(value.replace("*", "").rstrip("$")), key == "allow"))
    return max(matches)[1]


class ShopClient:
    def __init__(self, store):
        self.root = "https://" + store.domain
        self.opener = build_opener(NoRedirect())
        self.last_request = 0
        self.rules = []
        self.delay = 1
        try:
            self.rules = robot_groups(self.read("/robots.txt", 512_000))
        except HTTPError as err:
            if err.code != 404:
                raise
        for key, value in self.rules:
            if key == "crawl-delay":
                self.delay = max(self.delay, float(value))
                if self.delay > 30:
                    raise ValueError("crawl-delay exceeds collection window")

    def read(self, path, limit=MAX_BYTES, redirects=0):
        if not allowed(self.rules, path):
            raise ValueError("robots.txt disallows this endpoint")
        sleep(max(0, self.last_request + self.delay - monotonic()))
        self.last_request = monotonic()
        req = Request(self.root + path, headers={"User-Agent": AGENT + "/1.0", "Accept-Encoding": "identity"})
        try:
            result = self.opener.open(req, timeout=22)
        except HTTPError as err:
            if err.code not in (301, 302, 303, 307, 308) or redirects >= 3:
                raise
            location = urlsplit(urljoin(req.full_url, err.headers.get("Location", "")))
            if location.scheme != "https" or location.netloc != urlsplit(self.root).netloc:
                raise ValueError("unexpected storefront redirect") from err
            return self.read(location.path + ("?" + location.query if location.query else ""), limit, redirects + 1)
        with result:
            if result.headers.get("Content-Encoding", "").lower() == "gzip":
                with gzip.GzipFile(fileobj=result) as decoded:
                    body = decoded.read(limit + 1)
            else:
                body = result.read(limit + 1)
        if len(body) > limit:
            raise ValueError("catalog response exceeds byte budget")
        return body.decode("utf-8-sig")


def category_for(item):
    title = str(item["title"]).replace("_", " ")
    if EXCLUDE.search(str(item.get("product_type", ""))) or EXCLUDE.search(title):
        return None
    tags = item.get("tags") or []
    tags = tags.split(",") if isinstance(tags, str) else tags
    category_tags = " ".join(t for t in tags if re.match(r"^(category:|macro-category_|footwear$|long sleeve shirts$|outerwear$)", t, re.I))
    # Product type / collection is more reliable than incidental words in a title.
    for field in (str(item.get("product_type", "")), category_tags, title):
        for category, pattern in PATTERNS.items():
            if re.search(pattern, field, re.I):
                return category
    return None


def safe_image(value, domain):
    parsed = urlsplit(value)
    if parsed.scheme == "https" and parsed.hostname in (domain, "cdn.shopify.com"):
        return value
    return ""


def product_offers(store, item):
    if store.sale_tag and store.sale_tag not in {str(t).lower() for t in (item.get("tags") or [])}:
        return []
    category = category_for(item)
    brand = store.own_brand or str(item.get("vendor") or "").strip()
    if not category or not brand or brand.lower() in {"vendor", "unknown", "no brand", "unbranded", "default vendor"}:
        return []
    handle = quote(item["handle"], safe="-")
    source_url = f"https://{store.domain}/products/{handle}"
    images = item.get("images", [])
    default_image = next((url for img in images if (url := safe_image(img.get("src", ""), store.domain))), "")
    if not default_image:
        return []
    title = unescape(item["title"]).strip()
    size_positions = {int(opt["position"]) for opt in item.get("options", []) if re.search(r"size|サイズ|사이즈|talla|taille|größe", opt["name"], re.I)}
    groups = {}
    for v in item.get("variants", []):
        if v.get("available") is not True:
            continue
        try:
            price, original = (Decimal(str(v[k])) for k in ("price", "compare_at_price"))
        except (InvalidOperation, TypeError, KeyError):
            continue
        if not (price.is_finite() and original.is_finite() and 0 < price < original):
            continue
        sizes, choices = [], []
        for idx in (1, 2, 3):
            value = unescape(str(v.get(f"option{idx}") or "")).strip()
            if not value or value.lower() in {"default title", "-", title.lower()}:
                continue
            (sizes if idx in size_positions else choices).append(value)
        label = " / ".join(sizes) or "Один размер"
        key = (tuple(choices), price, original)
        if key not in groups:
            vid = str(v["id"])
            featured = next((img.get("src", "") for img in images if v["id"] in (img.get("variant_ids") or [])), "")
            digest = sha256((store.domain + ":" + str(item["id"]) + ":" + " / ".join(choices) + ":" + vid).encode()).hexdigest()[:20]
            groups[key] = dict(id=digest, title=title + (" · " + " / ".join(choices) if choices else ""),
                               brand=brand, category=category, region=store.region, store=store.name,
                               sourceUrl=source_url + "?variant=" + vid, image=safe_image(featured, store.domain) or default_image,
                               currency=store.currency, price=float(price), originalPrice=float(original), sizes=[], variantUrls={})
        group = groups[key]
        if label not in group["variantUrls"]:
            group["sizes"].append(label)
            group["variantUrls"][label] = source_url + "?variant=" + str(v["id"])
    return list(groups.values())


def sixpm_offers(client, store):
    """Use listed product links, then read the exact stock-level prices on each page."""
    landing = client.read("/")
    links = {}
    for text in re.findall(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', landing, re.S | re.I):
        product = json.loads(text)
        if not isinstance(product, dict) or product.get("@type") != "Product":
            continue
        offer = product.get("offers", {})
        path = offer.get("url", "") if isinstance(offer, dict) else ""
        if re.fullmatch(r"/p/[\w-]+/product/(\d+)/color/\d+", path):
            links.setdefault(product.get("sku"), path)
    if not links:
        raise ValueError("no product links in public 6pm feed")
    rows = []
    for path in list(links.values())[:8]:
        page = client.read(path)
        marker = "window.__INITIAL_STATE__ = "
        if marker not in page:
            raise ValueError("6pm page data format changed")
        detail = json.JSONDecoder().raw_decode(page.split(marker, 1)[1])[0]["product"].get("detail") or {}
        category = category_for({"title": detail.get("productName", ""), "product_type": detail.get("defaultProductType", "")})
        brand, title = detail.get("brandName"), detail.get("productName")
        if not category or not brand or not title:
            continue
        for style in detail.get("styles", []):
            if style.get("onSale") != "true" or not re.fullmatch(r"[A-Za-z0-9_-]+",style.get("imageId") or ""):
                continue
            if not re.fullmatch(r"/product/\d+/color/\d+", style.get("productUrl", "")):
                continue
            source_url = client.root + style["productUrl"]
            prices = {}
            for stock in style.get("stocks", []):
                if int(stock.get("onHand") or 0) < 1 or not stock.get("size"):
                    continue
                amounts = [str(stock.get(key, "")).replace(",", "") for key in ("price", "originalPrice")]
                if not all(re.fullmatch(r"\$\d+(?:\.\d{1,2})?", value) for value in amounts):
                    continue
                price, original = map(lambda s: float(s[1:]), amounts)
                if not 0 < price < original:
                    continue
                label = " / ".join(str(v) for v in (stock["size"], stock.get("width")) if v)
                prices.setdefault((price, original), []).append(label)
            if not prices:
                continue
            (price, original), sizes = min(prices.items(), key=lambda x:x[0][0] / x[0][1])
            rows.append(dict(id="sixpm-" + str(style["styleId"]), title=title + " · " + style["color"],
                             brand=brand, category=category, region=store.region, store=store.name,
                             sourceUrl=source_url, image=f"https://m.media-amazon.com/images/I/{style['imageId']}._AC_SR768,1024_.jpg",
                             currency="USD", price=price, originalPrice=original, sizes=list(dict.fromkeys(sizes))))
    return rows


def barnnet_offer(page, store, sku):
    # The brand publishes its Korean business registration on thebarnnet.com/shopinfo/contact.html.
    # Recheck the actual seller disclosure on EVERY marketplace listing.
    visible = re.sub(r"<[^>]+>", " ", page.partition("<script>self.__next")[0])
    if not re.search(r"판매자정보\s+상호명\s+주식회사 더바넷\s+사업자등록번호\s+4848802179\b", visible):
        return None
    schemas = [json.loads(t) for t in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)]
    product = next((p for p in schemas if isinstance(p, dict) and p.get("@type") == "Product" and str(p.get("sku")) == sku), {})
    quote_data = product.get("offers", {})
    old = quote_data.get("priceSpecification", {})
    if (product.get("brand", {}).get("@id") != "urn:29cm:brand:76630" or
            quote_data.get("availability") != "https://schema.org/InStock" or
            quote_data.get("priceCurrency") != "KRW" or old.get("priceCurrency") != "KRW" or
            old.get("priceType") != "https://schema.org/StrikethroughPrice"):
        return None
    # Read the public product page's serialized option list and its per-option price policy.
    fragments = {}
    for payload in re.findall(r'self\.__next_f\.push\((\[1,"(?:[^"\\]|\\.)*"\])\)', page):
        for line in json.loads(payload)[1].splitlines():
            key, _, content = line.partition(":")
            if re.fullmatch("[0-9a-f]+", key) and content.startswith(("{", "[")):
                try:
                    fragments["$" + key] = json.loads(content)
                except ValueError:
                    continue
    item = next((v for v in fragments.values() if isinstance(v,dict) and str(v.get("itemNo")) == sku and "sellPrice" in v), {})
    price, original = quote_data["price"], old["price"]
    if (item.get("isMembersOnly") is not False or item.get("hasVisibleOptionExtraPrice") is not False or
            item.get("visibleMaxExtraPrice") != 0 or item.get("visibleMinExtraPrice") != 0 or
            (price, original) != (item.get("sellPrice"), item.get("consumerPrice")) or not 0 < price < original):
        return None
    relation = fragments.get(item.get("relationItemGroup"), {})
    options = [fragments.get(ref,{}) for ref in fragments.get(relation.get("options"), [])]
    sizes = [o["optionItemValue"] for o in options if o.get("optionStatusTypeName") == "ON_STOCK"
             and o.get("isSoldOut") is False and o.get("isVisible") is True and o.get("optionItemName","").lower() == "size"]
    category = category_for({"title":product["name"]})
    image = next((i["contentUrl"] for i in product.get("image", []) if i.get("contentUrl","").startswith("https://img.29cm.co.kr/item/")), "")
    if not sizes or not image or not category:
        return None
    return dict(id="29cm-" + sku, title=unescape(product["name"]), brand=store.own_brand, category=category,
                region=store.region, store=store.name, sourceUrl=f"https://{store.domain}/products/{sku}",
                image=image, price=price, originalPrice=original, currency="KRW", sizes=list(dict.fromkeys(sizes)))


def barnnet_offers(client, store):
    landing = client.read("/")
    featured = re.findall(r'href="https://www\.29cm\.co\.kr/product/catalog/(\d+)"', landing)
    # Include previously reviewed items while they remain on sale, plus new editorial picks.
    candidates = dict.fromkeys(["4383656", "4383655", "4383652", *featured])
    rows = []
    for sku in list(candidates)[:8]:
        try:
            page = client.read("/product/catalog/" + sku)
        except HTTPError as err:
            if err.code in (404, 410):
                continue
            raise
        row = barnnet_offer(page, store, sku)
        if row:
            rows.append(row)
    return rows


def collect_store(store):
    report = dict(store=store.name, region=store.region, count=0, ok=False)
    try:
        client = ShopClient(store)
        custom = {"www.6pm.com": sixpm_offers, "www.29cm.co.kr": barnnet_offers}
        if store.domain in custom:
            rows = custom[store.domain](client, store)
            report.update(ok=True, count=len(rows))
            return rows, report
        metadata = json.loads(client.read("/meta.json", 1_000_000))
        if (metadata.get("domain"), metadata.get("country"), metadata.get("currency")) != (store.domain, store.country, store.currency):
            raise ValueError("store market or currency has changed")
        items = {}
        for page in range(1, MAX_PAGES + 1):
            path = f"/products.json?limit={PAGE_SIZE}" + (f"&page={page}" if page > 1 else "")
            products = json.loads(client.read(path))["products"]
            if not isinstance(products, list):
                raise ValueError("invalid products feed")
            for product in products:
                for offer in product_offers(store, product):
                    items[offer["id"]] = offer
            if len(products) < PAGE_SIZE:
                break
        # Keep one material/colour at each model's best available discount.
        ranked = sorted(items.values(), key=lambda offer: (offer["price"] / offer["originalPrice"], -len(offer["sizes"])))
        picked = {}
        for offer in ranked:
            picked.setdefault(offer["sourceUrl"].partition("?")[0], offer)
        values = list(picked.values())[:60]
        report.update(ok=True, count=len(values))
        return values, report
    except (OSError, ValueError, TypeError, KeyError, UnicodeError) as err:
        report["error"] = str(err)[:180]
        return [], report


def collect():
    offers, reports = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for rows, status in pool.map(collect_store, STORES):
            offers.extend(rows)
            reports.append(status)
    return offers, reports


if __name__ == "__main__":
    offers, reports = collect()
    cache = Path(__file__).resolve().parents[1] / ".cache" / "offers.json"
    cache.parent.mkdir(exist_ok=True)
    cache.write_text(json.dumps(dict(offers=offers, reports=reports), ensure_ascii=False), encoding="utf-8")
    print(json.dumps(reports, ensure_ascii=True, indent=2))
