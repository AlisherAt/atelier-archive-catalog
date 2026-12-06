"""Collect in-stock, discounted variants from a bounded list of brand and retail storefronts."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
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

from adidas_sale import collect_adidas
from adidas_kz import collect_adidas_kz
from nike_sale import collect_nike
from uniqlo import collect_uniqlo


AGENT = "AtelierCatalog"
PAGE_SIZE = 250
MAX_PAGES = 6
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
    channel: str = ""
    vendor_aliases: tuple[str, ...] = ()
    sale_collection: str = ""


# Metadata country and base currency are checked on every run.
STORES = (
    Store("UNIQLO Japan", "m-ey.net", "Япония", "JP", "JPY", "UNIQLO", channel="priceHistory"),
    Store("UNIQLO Korea", "naamu.net", "Корея", "KR", "KRW", "UNIQLO", channel="priceHistory"),
    Store("Asphaltgold", "www.asphaltgold.com", "Европа", "DE", "EUR"),
    Store("Slam Jam", "slamjam.com", "Европа", "IT", "EUR"),
    Store("UNDEFEATED", "undefeated.com", "США", "US", "USD"),
    Store("John Elliott", "www.johnelliott.com", "США", "US", "USD", channel="brand"),
    Store("EF Collection", "www.efcollection.com", "США", "US", "USD", "EF Collection", "final-sale", channel="brand"),
    Store("PDPAOLA Outlet", "www.pdpaola.com", "Европа", "ES", "EUR", "PDPAOLA", "outlet", channel="brand"),
    Store("COVERCHORD", "coverchord.com", "Япония", "JP", "JPY"),
    Store("Okayama Denim", "www.okayamadenim.com", "Япония", "JP", "USD"),
    Store("HYEIN SEO", "hyeinseo.com", "Корея", "KR", "KRW", "HYEIN SEO", channel="brand"),
    Store("POST ARCHIVE FACTION", "postarchivefaction.com", "Корея", "KR", "KRW", "POST ARCHIVE FACTION", channel="brand"),
    Store("6pm", "www.6pm.com", "США", "US", "USD"),
    Store("29CM · The Barnnet", "www.29cm.co.kr", "Корея", "KR", "KRW", "The Barnnet", channel="flagship"),
    Store("Nike SNKRS Japan", "www.nike.com", "Япония", "JP", "JPY", "Nike", channel="brand"),
    Store("adidas Казахстан", "adidas.kz", "Казахстан", "KZ", "KZT", "adidas", channel="brand"),
    Store("adidas Japan · Rakuten Fashion", "brandavenue.rakuten.co.jp", "Япония", "JP", "JPY", "adidas", channel="flagship"),
    Store("K-Swiss US", "kswiss.com", "США", "US", "USD", "K-Swiss",
          channel="brand", vendor_aliases=("kswiss-us",)),
    Store("Karhu EU", "karhu.com", "Европа", "NL", "EUR", "Karhu", channel="brand", vendor_aliases=("karhu eu",)),
    Store("Brain Dead", "wearebraindead.com", "США", "US", "USD", "Brain Dead", channel="brand", vendor_aliases=("brain dead",)),
    Store("BAPE Pirate Store", "bapepirate.com", "Япония", "JP", "JPY", "A BATHING APE",
          channel="brand", vendor_aliases=("a bathing ape",)),
    Store("HUF", "hufworldwide.com", "США", "US", "USD", "HUF", channel="brand", vendor_aliases=("huf",)),
    Store("PLEASURES", "pleasuresnow.com", "США", "US", "USD", "PLEASURES", channel="brand", vendor_aliases=("pleasures",)),
    Store("Los Angeles Apparel", "losangelesapparel.net", "США", "US", "USD", "Los Angeles Apparel",
          channel="brand", vendor_aliases=("los angeles apparel",)),
    Store("adidas Combat Sports US", "adidascombatsports.com", "США", "US", "USD", "adidas", channel="licensee"),
    Store("adidas Wrestling US", "adidaswrestling.com", "США", "US", "USD", "adidas", channel="licensee"),
    Store("Everlane", "www.everlane.com", "США", "US", "USD", "Everlane", channel="brand", vendor_aliases=("everlane",)),
    Store("Faherty", "fahertybrand.com", "США", "US", "USD", "Faherty", channel="brand",
          vendor_aliases=("faherty",), sale_collection="sale"),
    Store("Alex Mill", "www.alexmill.com", "США", "US", "USD", "Alex Mill", channel="brand", vendor_aliases=("alex mill",)),
    Store("UNTUCKit", "www.untuckit.com", "США", "US", "USD", "UNTUCKit", channel="brand", vendor_aliases=("untuckit",)),
    Store("Velvet", "velvet-tees.com", "США", "US", "USD", "Velvet by Graham & Spencer", channel="brand",
          vendor_aliases=("velvet by graham & spencer",)),
    Store("Allbirds", "www.allbirds.com", "США", "US", "USD", "Allbirds", channel="brand", vendor_aliases=("allbirds",)),
    Store("Reebok", "www.reebok.com", "США", "US", "USD", "Reebok", channel="brand", vendor_aliases=("reebok",)),
    Store("Dolce Vita", "www.dolcevita.com", "США", "US", "USD", "Dolce Vita", channel="brand",
          vendor_aliases=("dolcevita", "dolce vita")),
    Store("Steve Madden", "www.stevemadden.com", "США", "US", "USD", "Steve Madden", channel="brand",
          vendor_aliases=("stevemadden", "steve madden")),
    Store("Linjer", "www.linjer.co", "США", "US", "USD", "Linjer", channel="brand", vendor_aliases=("linjer",)),
    Store("Pura Vida", "www.puravidabracelets.com", "США", "US", "USD", "Pura Vida", channel="brand",
          vendor_aliases=("pura vida bracelets", "pura vida")),
    Store("NIC+ZOE", "www.nicandzoe.com", "США", "US", "USD", "NIC+ZOE", channel="brand",
          vendor_aliases=("nic+zoe", "nz by nic+zoe")),
)

PATTERNS = {
    "shoes": r"\b(sneakers?|footwear|shoe[s]?|boot[s]?|loafers?|moccasins?|sandals?|slippers?|derby|oxfords?)\b|スニーカー|シューズ",
    "jewelry": r"\b(earrings?|bracelets?|rings?|necklaces?|pendants?|ear\s*cuffs?|jewell?ery|bangles?|studs?)\b|ジュエリー",
    "clothing": r"\b(clothing|apparel|sweaters?|sweatpants?|sweatshirts?|shirts?|shirting|overshirts?|blouses?|button[- ](?:downs?|ups?|fronts?)|tunics?|tees?|jackets?|blazers?|parkas?|cardigans?|coats?|jeans?|denim|trousers?|pants?|skirts?|dress(?:es)?|shorts?|knitwear|hoodies?|hoody|pullovers?|polos?|vests?|swimsuits?|tops?|knits?|jerseys?|outerwear|jumpsuits?|bottoms?|leggings?|joggers?)\b|アウター|トップス|シャツ|パンツ",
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

    def read(self, path, limit=MAX_BYTES, redirects=0, *, check_photo=False):
        if not allowed(self.rules, path):
            raise ValueError("robots.txt disallows this endpoint")
        sleep(max(0, self.last_request + self.delay - monotonic()))
        self.last_request = monotonic()
        req = Request(self.root + path, method="HEAD" if check_photo else "GET",
                      headers={"User-Agent": AGENT + "/1.0", "Accept-Encoding": "identity"})
        try:
            result = self.opener.open(req, timeout=7 if check_photo else 22)
        except HTTPError as err:
            if err.code not in (301, 302, 303, 307, 308) or redirects >= 3:
                raise
            location = urlsplit(urljoin(req.full_url, err.headers.get("Location", "")))
            if location.scheme != "https" or location.netloc != urlsplit(self.root).netloc:
                raise ValueError("unexpected storefront redirect") from err
            return self.read(location.path + ("?" + location.query if location.query else ""), limit, redirects + 1,
                             check_photo=check_photo)
        with result:
            if check_photo:
                return result.status == 200 and result.headers.get_content_type() in {"image/jpeg","image/webp","image/avif","image/png"}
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
    if re.search(r"\bboot[- ]cut\b.*\bpants?\b", title, re.I):
        return "clothing"
    if re.search(r"\b(?:belts?|clasp|shoe trees?|accessory kits?|dog|pet|sunglasses|hair clips?|watch bands?|headbands?|water bottles?|towels?|gift sets?|backpacks?|shoe cleaner|shoelaces?|insoles?)\b", title, re.I):
        return None
    if EXCLUDE.search(str(item.get("product_type", ""))) or EXCLUDE.search(title):
        return None
    tags = item.get("tags") or []
    tags = tags.split(",") if isinstance(tags, str) else tags
    category_tags = " ".join(t for t in tags if re.match(r"^(category:|macro-category_|footwear$|lifestyle shoes$|running shoes$|long sleeve shirts$|outerwear$)", t, re.I))
    # Product type / collection is more reliable than incidental words in a title.
    product_type = str(item.get("product_type", ""))
    if re.search(r"\b(?:accessories|home goods|swatches|pets|gift cards?)\b", product_type, re.I) and not re.search(r"jewell?ery",product_type,re.I):
        return None
    for field in (product_type, category_tags, title):
        for category, pattern in PATTERNS.items():
            if re.search(pattern, field, re.I):
                return category
    return None


def safe_image(value, domain):
    parsed = urlsplit(value)
    if parsed.scheme == "https" and parsed.hostname in (domain, "cdn.shopify.com"):
        return value
    return ""


def identity(*parts):
    text = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return sha256(text.encode()).hexdigest()[:20]


def plain(text):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", str(text or ""))).split())


def tag_value(tags, prefix):
    return next((t[len(prefix):].strip() for t in tags if t.startswith(prefix)), "")


SPEC_LABELS = {
    "stones": "Вставка", "stone": "Вставка", "stones diameter": "Диаметр камня",
    "stone measurement": "Размер камня", "pendant measurements": "Размер подвески",
    "chain length": "Длина цепочки", "chain thickness": "Толщина цепочки", "weight": "Вес",
    "number of diamonds": "Количество бриллиантов", "total carat weight": "Общий вес в каратах",
    "diamonds dimension": "Размер бриллиантов", "height": "Высота", "width": "Ширина",
    "material": "Материал", "plating": "Покрытие",
}
TEXT_VALUES = {
    "white zirconia": "Белый фианит", "olive green zirconia": "Оливково-зелёный фианит",
    "textil": "Текстиль", "gummi": "Резина", "leder": "Кожа",
    "sterling-silver": "Серебро 925 пробы", "18k-white-gold": "Белое золото 18 карат",
}


def spec_value(value):
    value = plain(value).strip(": ")
    value = TEXT_VALUES.get(value.lower(), value)
    value = re.sub(r"^Adjustable clasp from ([\d.]+) to ([\d.]+)", r"\1–\2", value, flags=re.I)
    return re.sub(r"(?<=\d)\s*(mm|cm|g)\b", lambda m: " " + {"mm":"мм", "cm":"см", "g":"г"}[m[1]], value)


def shop_attributes(item, domain):
    tags = item.get("tags") or []
    body = item.get("body_html") or ""
    attributes = {}
    for prefix, label in (("Upper:", "Материал верха"), ("Outsole:", "Подошва"), ("Lining:", "Подкладка"),
                          ("composition_", "Материал"), ("made-in_", "Страна производства")):
        value = tag_value(tags, prefix)
        if value:
            attributes[label] = spec_value(value)
    if domain == "www.pdpaola.com":
        material = tag_value(tags, "filter-material-")
        if material.lower() == "sterling-silver-18k-gold-plating":
            attributes.update({"Материал": "Серебро 925 пробы", "Покрытие": "Золото 18 карат"})
        elif material:
            attributes["Материал"] = TEXT_VALUES.get(material.lower(), material.replace("-", " "))
        elif "18K-solid-white-gold" in tags:
            attributes["Материал"] = "Белое золото 18 карат"
        for li in re.findall(r"<li\b[^>]*>(.*?)</li>", body, re.I | re.S):
            label, _, value = plain(li).partition(":")
            if label.lower() in SPEC_LABELS and value.strip(": "):
                attributes[SPEC_LABELS[label.lower()]] = spec_value(value)
    if domain == "www.puravidabracelets.com":
        # “Finish: gold/silver” is a coating, not the base metal.
        metals = {str(t).lower() for t in tags if str(t).lower().startswith("metal:")}
        if "metal: plated brass" in metals:
            attributes["Материал"] = "Латунь"
        elif metals & {"metal: sterling silver", "metal: sterling silver 925"}:
            attributes["Материал"] = "Серебро 925 пробы"
        elif "metal: stainless steel" in metals:
            attributes["Материал"] = "Нержавеющая сталь"
    # Read dedicated specification lines, not incidental colours in prose.
    for li in re.findall(r"<li\b[^>]*>(.*?)</li>", body, re.I | re.S):
        text = plain(li)
        if len(text) > 130:
            continue
        lining = re.fullmatch(r"(.{2,90}?)\s+Lining", text, re.I)
        if lining:
            attributes["Подкладка"] = lining[1]
        if domain == "hufworldwide.com" and re.fullmatch(r"100%\s+(stainless steel|brass)", text, re.I):
            attributes["Материал"] = "Нержавеющая сталь" if "steel" in text.lower() else "Латунь"
    if domain == "hyeinseo.com":
        material = re.search(r"\bMaterial\s*:\s*([^<]+)", body, re.I)
        if material:
            attributes["Материал"] = plain(material[1])
    if domain == "www.johnelliott.com":
        # Composition is a distinct line, not the model's fit/size description.
        lines = [plain(s).strip(". ") for s in re.split(r"<br\s*/?>|</p>", body, flags=re.I)]
        for line in lines:
            if re.fullmatch(r"[\d.,\s%a-z/A-Z&()-]{3,170}", line) and re.match(r"^\d+(?:\.\d+)?%", line):
                attributes["Материал"] = line
        country = re.search(r"\bMade in ([A-Z][A-Za-z -]{1,50})\.", plain(body))
        if country:
            attributes["Страна производства"] = country[1]
    return attributes


def footwear_facts(item, attributes):
    """Use activity labels and declared insulation, never FW collection or colour."""
    tags = item.get("tags") or []
    tags = tags.split(",") if isinstance(tags, str) else tags
    labels = {re.sub(r"^(?:activity:|category:|sport:|sport_|usage:|type:)\s*", "", str(t).lower()) for t in tags}
    labels.add(str(item.get("product_type") or "").lower())
    facts = {}
    body = plain(item.get("body_html") or "")
    specific = {str(t).lower() for t in tags}
    for shape in ("slippers", "slides", "sandals", "clogs", "mules", "loafers", "boots", "flats", "sneakers"):
        singular = shape[:-1]
        if specific & {f"sneaker:{singular}", f"sneaker:{shape}", f"style:{singular}", f"category:{singular}", f"category:{shape}"}:
            facts["shoeShape"] = shape
            break
    if "shoeShape" not in facts and (re.search(r"\bsneakers?\b", body, re.I) or "allbirds::silhouette => runner" in specific):
        facts["shoeShape"] = "sneakers"
    if labels & {"running", "running shoes", "trail running", "performance running"} or re.search(r"\brunning shoes?\b", body, re.I) and not re.search(r"\b(?:retro|vintage|inspired|archive|198\d|199\d)\b", body, re.I):
        facts["shoeUsage"] = "running"
    elif labels & {"tennis", "pickleball", "training", "basketball", "performance"} or re.search(r"\b(?:training|basketball|tennis) shoes?\b", body, re.I) and not re.search(r"\b(?:inspired|retro|vintage)\b", body, re.I):
        facts["shoeUsage"] = "sport"
    title = str(item.get("title") or "")
    if not re.search(r"\b(?:boots?|booties)\b", title + " " + str(item.get("product_type") or ""), re.I):
        return facts
    lining = attributes.get("Подкладка", "")
    if re.search(r"\b(?:winter|snow|insulated)\s+boots?\b|\b(?:primaloft|thinsulate|uggplush)\b|\b\d+\s*(?:g|grams?)\s+(?:of\s+)?insulation\b|(?:wool|shearling|fleece|sheepskin).{0,30}\blining\b|(?:futter|gefüttert).{0,30}(?:wolle|lammfell)", title + " " + body, re.I) or re.search(
            r"\b(?:wool|shearling|sheepskin|fur|fleece|uggplush)\b|шерст|овчин|мех", lining, re.I):
        facts["bootSeason"] = "winter"
    elif re.search(r"\bunlined\b|без подкладки", body, re.I) or re.fullmatch(
            r"(?:textile|leather|synthetic|recycled|polyester|pu|текстиль|кожа|[,+/&\s])+", lining, re.I):
        facts["bootSeason"] = "demi"
    return facts


def model_info(store, product, brand):
    name = plain(product["title"])
    tags = product.get("tags") or []
    model_key = str(product["id"])
    color = ""
    if store.domain in ("www.everlane.com", "www.allbirds.com", "fahertybrand.com"):
        sep = " | " if store.domain == "www.everlane.com" else " - "
        if sep in name:
            name, color = name.rsplit(sep, 1)
            model_key = "/".join((name.casefold(), str(product.get("product_type", "")), audience_for(product)))
    elif store.domain in ("www.reebok.com", "www.dolcevita.com", "www.alexmill.com"):
        shades = next((o["values"] for o in product.get("options", []) if o["name"].lower() == "color"), [])
        if len(shades) == 1:
            color = shades[0]
            if name.casefold().endswith(" " + color.casefold()):
                name = name[:-len(color)-1].strip()
            model_key = "/".join((name.casefold(), str(product.get("product_type", "")), audience_for(product)))
    elif store.domain == "kswiss.com" and name.count(" | ") == 2:
        code, name, color = name.split(" | ")
        article = re.fullmatch(r"([A-Z0-9]+)-[A-Z0-9]+(?:-([A-Z]+))?", code, re.I)
        if article:
            model_key = "/".join((article[1], article[2] or "", name, *sorted(set(tags) & {"MENS", "WOMENS", "KIDS", "UNISEX"})))
    elif store.domain == "karhu.com" and " - " in name:
        name, color = name.rsplit(" - ", 1)
        model_key = "/".join((name.casefold(), str(product.get("product_type", "")), tag_value(tags, "product-family:")))
    elif store.domain == "undefeated.com" and " - " in name:
        name, color = name.rsplit(" - ", 1)
        model_key = name.casefold() + "/" + str(product.get("product_type", ""))
    elif store.domain == "www.johnelliott.com":
        color = next((o["values"][0] for o in product.get("options",[]) if o["name"].lower() == "color" and len(o["values"]) == 1), "")
        if color and name.casefold().endswith(" / " + color.casefold()):
            name = name[:-len(color)-3].strip()
            model_key = name.casefold() + "/" + str(product.get("product_type", ""))
    elif store.domain == "www.asphaltgold.com":
        connection = tag_value(tags, "Connection:")
        if connection:
            model_key = "/".join((connection, tag_value(tags, "Gender:"), str(product.get("product_type", ""))))
    return name, identity(store.domain, brand, model_key), color


def hyein_article(product):
    # Same manufacturer article and colour suffix on every size SKU, e.g. SS26-SK2K-0/1.
    parsed = [re.fullmatch(r"([A-Z]{2}\d{2}-[A-Z]+\d+)([A-Z]+)-[\d/]+", str(v.get("sku") or ""))
              for v in product.get("variants", [])]
    if parsed and all(parsed):
        articles = {(m[1], m[1] + m[2]) for m in parsed}
        if len(articles) == 1:
            return articles.pop()
    return "", ""


def audience_for(item):
    """Use explicit catalog labels. A missing department stays unclassified."""
    labels = {str(tag).strip().casefold() for tag in (item.get("tags") or [])}
    labels.add(str(item.get("product_type") or "").strip().casefold())
    labels = {re.sub(r"^((?:gender|department|division):\s*|filter-gender_|feed-gender-)", "", label).replace("’", "'") for label in labels}
    for field in (item.get("product_type"),item.get("title")):
        prefix = re.match(r"^(women(?:['’]?s)?|men(?:['’]?s)?|kids|girls|boys|unisex)\b", str(field), re.I)
        if prefix:
            labels.add(prefix[1].lower().replace("’", "'"))
    title = str(item.get("title") or "")
    if labels & {"kids", "children", "kids footwear", "kids-apparel", "youth", "boys", "girls", "キッズ"} or re.search(
            r"\b(kids|youth|children|toddler|infant)\b", title, re.I):
        return "kids"
    men = bool(labels & {"men", "mens", "men's", "male", "mens footwear", "mens-apparel", "メンズ"})
    women = bool(labels & {"women", "womens", "women's", "female", "womens footwear", "womens-apparel", "ウィメンズ", "レディース"})
    if (men and women) or labels & {"unisex", "ユニセックス"} or re.search(r"\bunisex\b", title, re.I):
        return "unisex"
    if men:
        return "men"
    if women:
        return "women"
    return ""


def extra_photos(item, domain, cover, various_looks, ids):
    """Only accept alternate views of the same colour and material."""
    seen = {cover.split("?")[0]}
    result = []
    for photo in item.get("images", []):
        if str(photo.get("product_id")) != str(item["id"]):
            continue
        linked = {str(v) for v in photo.get("variant_ids") or []}
        if various_looks and (not linked or not linked.issubset(ids)):
            continue
        url = safe_image(photo.get("src") or "", domain)
        key = url.split("?")[0]
        if not url or key in seen or re.search(r"swatch|[_-]sw[_.-]|size[-_ ]?(?:guide|chart)", key, re.I):
            continue
        seen.add(key)
        result.append(url)
        if len(result) == 3:
            break
    return result


def product_offers(store, item):
    if str(item.get("product_type", "")).casefold() == "pets" or re.search(r"\b(daypack|beanie|bucket hat|tote bag|keychain)\b", item["title"], re.I):
        return []
    if store.vendor_aliases and str(item.get("vendor") or "").strip().casefold() not in store.vendor_aliases:
        return []
    if store.domain == "wearebraindead.com" and not re.search(r"\bbrain dead\b", item["title"], re.I):
        return []
    if store.domain == "kswiss.com" and any(t > "DELIVERY_" + date.today().strftime("%Y%m%d")
                                           for t in item.get("tags", []) if re.fullmatch(r"DELIVERY_\d{8}", t)):
        return []
    if store.sale_tag and store.sale_tag not in {str(t).lower() for t in (item.get("tags") or [])}:
        return []
    category = category_for(item)
    if store.domain in ("www.puravidabracelets.com", "www.linjer.co") and category != "jewelry":
        return []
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
    options = {int(o["position"]): o for o in item.get("options", [])}
    size_positions = {i for i, opt in options.items() if re.search(r"size|サイズ|사이즈|talla|taille|größe", opt["name"], re.I)}
    if store.domain == "www.everlane.com" and {o["name"].lower() for o in options.values()} >= {"waist","length"}:
        size_positions.update(i for i,o in options.items() if o["name"].lower() in ("waist","length"))
    model_name, group_id, title_color = model_info(store, item, brand)
    gender = audience_for(item)
    if not gender and store.domain == "www.nicandzoe.com" and category == "clothing":
        gender = "women"
    base_attributes = shop_attributes(item, store.domain)
    article = ""
    if store.domain == "hyeinseo.com":
        family, article = hyein_article(item)
        if article:
            group_id = identity(store.domain, brand, model_name, family)
            base_attributes["Артикул"] = article
    option_labels = {"color":"Цвет", "colour":"Цвет", "カラー":"Цвет", "metal":"Материал",
                     "material":"Материал", "style":"Исполнение", "length":"Длина", "option":"Вариант", "width":"Ширина", "fit":"Посадка"}
    various_looks = any(i not in size_positions and len(o.get("values", [])) > 1 for i,o in options.items())
    looks = {tuple(v.get(f"option{i}") for i in (1, 2, 3) if i not in size_positions)
             for v in item.get("variants", [])}
    various_looks = various_looks or len(looks) > 1
    images_by_id = {}
    for img in images:
        if src := safe_image(img.get("src") or "", store.domain):
            for variant in img.get("variant_ids") or []:
                images_by_id.setdefault(variant, src)
    groups = {}
    for v in item.get("variants", []):
        try:
            price, original = (Decimal(str(v[k])) for k in ("price", "compare_at_price"))
        except (InvalidOperation, TypeError, KeyError):
            continue
        if not (price.is_finite() and original.is_finite() and 0 < price < original):
            continue
        sizes, choices = [], []
        attributes = dict(base_attributes)
        if title_color:
            attributes["Цвет"] = title_color
        for idx in (1, 2, 3):
            value = unescape(str(v.get(f"option{idx}") or "")).strip()
            if options.get(idx, {}).get("name", "").lower() == "color code":
                continue
            if not value or value.lower() in {"default title", "-", title.lower()}:
                continue
            (sizes if idx in size_positions else choices).append(value)
            if idx not in size_positions:
                name = options.get(idx, {}).get("name", "").lower()
                attributes[option_labels.get(name, "Вариант")] = value
                if store.domain == "www.efcollection.com" and re.fullmatch(r"\d+k (?:yellow|white|rose) gold", value, re.I):
                    attributes["Материал"] = value
        label = " / ".join(sizes) or "Один размер"
        if store.domain == "www.everlane.com" and len(sizes)==2:
            pair = {options[i]["name"].lower():str(v.get(f"option{i}")) for i in size_positions}
            if "waist" in pair and "length" in pair:
                label = "W" + pair["waist"] + "x" + pair["length"]
        key = (tuple(choices), price, original)
        vid = str(v["id"])
        alias = sha256((store.domain + ":" + str(item["id"]) + ":" + " / ".join(choices) + ":" + vid).encode()).hexdigest()[:20]
        if key not in groups:
            variant_label = " / ".join(choices) or title_color or article
            groups[key] = dict(title=model_name + (" · " + variant_label if variant_label else ""),
                               groupId=group_id, modelName=model_name, variantLabel=variant_label,
                               attributes=attributes, brand=brand, category=category, region=store.region, store=store.name,
                               image="", currency=store.currency, price=float(price), originalPrice=float(original),
                               sizes=[], variantUrls={}, legacyIds=[], allIds=[])
        group = groups[key]
        group["allIds"].append(vid)
        group["legacyIds"].append(alias)
        featured = (v.get("featured_image") or {}).get("src") or images_by_id.get(v["id"], "")
        if not group["image"]:
            group["image"] = safe_image(featured, store.domain)
        if v.get("available") is not True:
            continue
        if label not in group["variantUrls"]:
            group["sizes"].append(label)
            group["variantUrls"][label] = source_url + "?variant=" + str(v["id"])
    rows = []
    for (choices, _, _), group in groups.items():
        if not group["sizes"]:
            continue
        # A stable colour ID survives size stock changes. Split genuinely different price
        # tiers by their member variants, without making the amount part of their identity.
        all_ids = group.pop("allIds")
        tier = sorted(all_ids) if sum(other[0] == choices for other in groups) > 1 else []
        group["id"] = identity(store.domain, item["id"], choices, tier)
        if gender:
            group["gender"] = gender
        if item.get("product_type"):
            group["productType"] = plain(str(item["product_type"]))[:100]
        if store.domain == "www.stevemadden.com" and category == "shoes":
            known = {"boots","sneakers","heels","booties","flats","loafers","sandals","pumps","slides","slippers"}
            subtype = next((tag[13:] for tag in item.get("tags",[]) if tag.startswith("scm-category-")
                            and tag[13:] in known),None)
            if subtype:
                group["productType"] = subtype
        if category == "shoes":
            group.update(footwear_facts(item, group["attributes"]))
        if store.domain == "www.pdpaola.com" and item.get("handle") in {"blue-lily-single-earring", "peach-lily-single-earring-new"}:
            # Legacy variant feeds conflict with the current alloy version. Await SKU verification.
            group["materialUnverified"] = True
            group["attributes"].pop("Материал", None)
        group["sourceUrl"] = next(iter(group["variantUrls"].values()))
        group["imageScope"] = "variant" if group["image"] or not various_looks else "model"
        group["image"] = group["image"] or default_image
        if group["imageScope"] == "variant":
            extras = extra_photos(item, store.domain, group["image"], various_looks, set(all_ids))
            if extras:
                group["extraImages"] = extras
        rows.append(group)
    return rows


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
    for path in list(links.values())[:24]:
        try:
            page = client.read(path)
        except HTTPError as err:
            if err.code in (404, 410):
                continue
            if rows and err.code in (429, 503):
                break
            raise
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
                if not stock.get("size"):
                    continue
                amounts = [str(stock.get(key, "")).replace(",", "") for key in ("price", "originalPrice")]
                if not all(re.fullmatch(r"\$\d+(?:\.\d{1,2})?", value) for value in amounts):
                    continue
                price, original = map(lambda s: float(s[1:]), amounts)
                if not 0 < price < original:
                    continue
                label = " / ".join(str(v) for v in (stock["size"], stock.get("width")) if v)
                tier = prices.setdefault((price, original), {"members": [], "sizes": []})
                tier["members"].append(stock["stockId"])
                if int(stock.get("onHand") or 0) > 0:
                    tier["sizes"].append(label)
            attributes = {"Цвет": style["color"]}
            fields = {"Closures":"Застёжка", "Heel Style":"Форма каблука", "Upper Material":"Материал верха",
                      "Material":"Материал", "Toe Style":"Форма носка", "Heel Height":"Высота каблука"}
            for field in style.get("taxonomyAttributes", []):
                if field.get("name") in fields and field.get("value"):
                    attributes[fields[field["name"]]] = plain(field["value"])
            for (price, original), tier in prices.items():
                sizes = list(dict.fromkeys(tier["sizes"]))
                if not sizes:
                    continue
                legacy = "sixpm-" + str(style["styleId"])
                offer_id = identity(legacy, sorted(tier["members"])) if len(prices) > 1 else legacy
                rows.append(dict(id=offer_id, legacyIds=[legacy], title=title + " · " + style["color"],
                                 modelName=title, groupId="sixpm-model-" + str(detail["productId"]),
                                 variantLabel=style["color"], attributes=attributes, imageScope="variant",
                                 brand=brand, category=category, region=store.region, store=store.name,
                                 sourceUrl=source_url, image=f"https://m.media-amazon.com/images/I/{style['imageId']}._AC_SR768,1024_.jpg",
                                 currency="USD", price=price, originalPrice=original, sizes=sizes))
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
    attributes = {}
    fields = {"제품 소재":"Материал", "색상":"Цвет", "제조국":"Страна производства", "세탁방법 및 취급시 주의사항":"Уход"}
    for ref in fragments.get(item.get("itemDetailsList"), []):
        field = fragments.get(ref,{})
        label = fields.get(field.get("itemDetailsTitles"))
        value = plain(field.get("itemDetailsValue"))
        if label and value and "상세페이지" not in value and len(value) <= 200:
            attributes[label] = value
    color = attributes.get("Цвет", "")
    name = re.sub(r"^\[혜진 PICK\]\s*", "", plain(product["name"]))
    group_key = sku
    if color and name.casefold().endswith("_" + color.casefold()):
        name = name[:-len(color)-1].strip()
        group_key = name.casefold()
    return dict(id="29cm-" + sku, title=unescape(product["name"]), brand=store.own_brand, category=category,
                groupId=identity(store.domain, store.own_brand, group_key), modelName=name, variantLabel=color,
                attributes=attributes, legacyIds=[], imageScope="variant",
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


def read_collection(client, store, report):
    pages = 10 if not store.channel else MAX_PAGES
    paths = ["/products.json"]
    if store.sale_collection:
        paths.insert(0, "/collections/"+quote(store.sale_collection, safe="-")+"/products.json")
    items, visited = {}, set()
    for endpoint in paths:
        for page in range(1, pages + 1):
            path = endpoint + f"?limit={PAGE_SIZE}" + (f"&page={page}" if page > 1 else "")
            try:
                products = json.loads(client.read(path))["products"]
                if not isinstance(products, list):
                    raise ValueError("invalid products feed")
            except (OSError, ValueError, KeyError) as err:
                # Keep only variants verified in this run. Never use stale stock on failure.
                if isinstance(err, HTTPError) and err.code in (403, 429):
                    if not items:
                        raise
                    report["partial"] = True
                    return items
                if not items and endpoint == "/products.json":
                    raise
                report["partial"] = True
                break
            report["pages"] = report.get("pages", 0) + 1
            added = 0
            for product in products:
                if product["id"] in visited:
                    continue
                visited.add(product["id"])
                added += 1
                for offer in product_offers(store, product):
                    items[offer["id"]] = offer
            if len(products) < PAGE_SIZE or (page > 1 and not added):
                break
    return items


def choose_models(ranked, limit):
    # Cover each department, product type and brand before taking deeper cuts.
    slots = {}
    tiers = {}
    for offer in ranked:
        key = offer["groupId"]
        if key in tiers:
            continue
        group = (offer["brand"].casefold(), offer["category"], offer.get("gender"), offer.get("productType"))
        tiers[key] = slots.get(group, 0)
        slots[group] = tiers[key] + 1
    if len(tiers) <= limit:
        return set(tiers)
    top = list(tiers)[:limit//2]
    rest = sorted(list(tiers)[len(top):], key=tiers.get)
    return set(top + rest[:limit-len(top)])


def collect_store(store):
    report = dict(store=store.name, region=store.region, count=0, ok=False)
    try:
        client = ShopClient(store)
        custom = {"m-ey.net":collect_uniqlo, "naamu.net":collect_uniqlo,
                  "www.6pm.com": sixpm_offers, "www.29cm.co.kr": barnnet_offers, "www.nike.com": collect_nike,
                  "brandavenue.rakuten.co.jp": collect_adidas, "adidas.kz": collect_adidas_kz,
                  "adidascombatsports.com": collect_adidas, "adidaswrestling.com": collect_adidas}
        if store.domain in custom:
            rows = custom[store.domain](client, store)
            report.update(ok=True, count=len(rows))
            return rows, report
        metadata = json.loads(client.read("/meta.json", 1_000_000))
        if (metadata.get("domain"), metadata.get("country"), metadata.get("currency")) != (store.domain, store.country, store.currency):
            raise ValueError("store market or currency has changed")
        items = read_collection(client, store, report)
        # Budget models, not colours: every discounted variant of a selected model survives.
        ranked = sorted(items.values(), key=lambda offer: (offer["price"] / offer["originalPrice"], -len(offer["sizes"])))
        picked = choose_models(ranked, 500 if store.channel else 600)
        if not store.channel:
            for brand in ("nike", "adidas"):
                matching = (r["groupId"] for r in ranked if r["brand"].strip().casefold() == brand)
                picked.update(list(dict.fromkeys(matching))[:180])
        values = [offer for offer in ranked if offer["groupId"] in picked]
        # Shared banners and fit charts sometimes appear in every product's photo list.
        owners = {}
        for row in values:
            for photo in [row["image"], *row.get("extraImages", [])]:
                owners.setdefault(photo.split("?")[0], set()).add(row["id"])
        for row in values:
            photos = [url for url in row.pop("extraImages", []) if len(owners[url.split("?")[0]]) == 1]
            if photos:
                row["extraImages"] = photos
        report.update(ok=True, count=len(values))
        return values, report
    except (OSError, ValueError, TypeError, KeyError, UnicodeError) as err:
        report["error"] = str(err)[:180]
        return [], report


def collect():
    offers, reports = [], []
    with ThreadPoolExecutor(max_workers=5) as pool:
        for store, (rows, status) in zip(STORES, pool.map(collect_store, STORES)):
            if store.channel:
                for row in rows:
                    row["sourceType"] = store.channel
            offers.extend(rows)
            reports.append(status)
    return offers, reports


if __name__ == "__main__":
    offers, reports = collect()
    cache = Path(__file__).resolve().parents[1] / ".cache" / "offers.json"
    cache.parent.mkdir(exist_ok=True)
    cache.write_text(json.dumps(dict(offers=offers, reports=reports), ensure_ascii=False), encoding="utf-8")
    print(json.dumps(reports, ensure_ascii=True, indent=2))
