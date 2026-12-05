"""Collect in-stock, discounted variants from a bounded list of brand and retail storefronts."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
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


# Metadata country and base currency are checked on every run.
STORES = (
    Store("Asphaltgold", "www.asphaltgold.com", "Европа", "DE", "EUR"),
    Store("Slam Jam", "slamjam.com", "Европа", "IT", "EUR"),
    Store("UNDEFEATED", "undefeated.com", "США", "US", "USD"),
    Store("John Elliott", "www.johnelliott.com", "США", "US", "USD"),
    Store("Aurate New York", "auratenewyork.com", "США", "US", "USD", "Aurate New York"),
    Store("COVERCHORD", "coverchord.com", "Япония", "JP", "JPY"),
    Store("HYEIN SEO", "hyeinseo.com", "Корея", "KR", "KRW", "HYEIN SEO"),
    Store("POST ARCHIVE FACTION", "postarchivefaction.com", "Корея", "KR", "KRW", "POST ARCHIVE FACTION"),
    Store("ETA SEOUL", "etaseoul.com", "Корея", "KR", "USD"),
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

    def read(self, path, limit=MAX_BYTES):
        if not allowed(self.rules, path):
            raise ValueError("robots.txt disallows this endpoint")
        sleep(max(0, self.last_request + self.delay - monotonic()))
        self.last_request = monotonic()
        req = Request(self.root + path, headers={"User-Agent": AGENT + "/1.0", "Accept-Encoding": "identity"})
        with self.opener.open(req, timeout=22) as result:
            body = result.read(limit + 1)
        if len(body) > limit:
            raise ValueError("catalog response exceeds byte budget")
        return body.decode("utf-8-sig")


def category_for(item):
    title = str(item["title"])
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


def collect_store(store):
    report = dict(store=store.name, region=store.region, count=0, ok=False)
    try:
        client = ShopClient(store)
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
