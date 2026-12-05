"""Nike Japan's public SNKRS storefront. Prices and size-level SHIP inventory
are read from the same merchandise record on the same regional storefront.
"""
import json
import math
import re
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit

ROOT = "https://www.nike.com"
LIVE = "/jp/launch?s=in-stock"
# Past launches can remain orderable at markdown after leaving the latest releases wall.
# All stock, prices and buyability are always read afresh, including archived styles.
ARCHIVE = (
    "air-jordan-4-rare-air-tour-yellow",
    "air-jordan-6-black-and-white",
)


def page_state(html):
    metadata = re.search(r'<script\b[^>]*\bid="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not metadata:
        raise ValueError("Nike SNKRS did not return its public storefront data")
    state = json.loads(metadata[1])["props"]["pageProps"]["initialState"]
    return json.loads(state) if isinstance(state, str) else state


def jp_label(sku):
    # Product status ACTIVE alone describes an offered size, including sold-out sizes.
    if sku.get("available") is not True or sku.get("method") != "SHIP" or sku.get("level") not in {"HIGH", "MEDIUM", "LOW"}:
        return ""
    for spec in sku.get("country_specifications") or []:
        if spec.get("country") == "JP" and spec.get("localized_size"):
            return " ".join(filter(None, [spec.get("localized_size_prefix"), spec["localized_size"]]))
    return ""


def item_row(item, store, url, now):
    from stores import identity, plain
    if (item.get("merchGroup") != "JP" or item.get("currency") != "JPY" or
            item.get("isActive") is not True or item.get("merchStatus") != "ACTIVE" or
            item.get("exclusiveAccess") is not False or item.get("discounted") is not True):
        return None
    for key, is_end in (("commerceStartDate", False), ("commerceEndDate", True)):
        stamp = item.get(key)
        if stamp:
            date = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if (is_end and date <= now) or (not is_end and now < date):
                return None
    sale, regular = item.get("currentPrice"), item.get("fullPrice")
    if not all(type(v) in (float, int) and math.isfinite(v) for v in (sale, regular)) or not 0 < sale < regular:
        return None
    style = item.get("styleColor", "")
    image = item.get("imageSrc") or ""
    category = {"FOOTWEAR": "shoes", "APPAREL": "clothing"}.get(item.get("productType"))
    if not category or not re.fullmatch("[A-Z0-9]+-[A-Z0-9]+", style) or urlsplit(image)[:2] != ("https", "static.nike.com"):
        return None
    sizes = list(dict.fromkeys(label for sku in item.get("skus") or [] if (label := jp_label(sku))))
    if not sizes:
        return None
    name = plain(item.get("title"))
    subtitle = plain(item.get("subtitle"))
    if not name:
        return None
    # Separate children's/adult ranges even when Nike uses the same consumer display title.
    group = identity(store.domain, "JP", style.split("-")[0], subtitle)
    attributes = {"Артикул": style}
    countries = item.get("manufacturingCountryOfOrigin") or []
    if countries:
        attributes["Страна производства"] = ", ".join(countries)
    if subtitle:
        attributes["Тип изделия"] = subtitle
    return dict(id=identity(store.domain, "JP", style), groupId=group, modelName=name, title=name,
                variantLabel=style, attributes=attributes, imageScope="variant", legacyIds=[],
                brand="Nike", category=category, region=store.region, store=store.name, referenceOnly=True,
                sourceUrl=url, currency="JPY", price=sale, originalPrice=regular, image=image, sizes=sizes)


def page_offers(html, store, now):
    data = page_state(html)["product"]
    products = data["products"]["data"]["items"]
    threads = data["threads"]["data"]["items"]
    rows = {}
    for thread in threads.values():
        if thread.get("isRestricted") is not False or thread.get("active") != "ACTIVE":
            continue
        slug = (thread.get("seo") or {}).get("slug", "")
        if not slug or "/" in slug or slug.startswith("."):
            continue
        url = ROOT + "/jp/launch/t/" + quote(slug, safe="-")
        for product_id in thread.get("productIds", []):
            item = products.get(product_id)
            if item and (row := item_row(item, store, url, now)):
                rows[row["id"]] = row
    return list(rows.values())


def collect_nike(client, store):
    if (client.root, store.domain, store.country, store.currency) != (ROOT, "www.nike.com", "JP", "JPY"):
        raise ValueError("This Nike adapter is verified for Japan only")
    now = datetime.now(timezone.utc)
    pages = [LIVE] + ["/jp/launch/t/" + slug for slug in ARCHIVE]
    offers = {}
    for path in pages:
        try:
            rows = page_offers(client.read(path), store, now)
        except HTTPError as err:
            if path != LIVE and err.code in (404, 410):
                continue
            raise
        for row in rows:
            offers[row["id"]] = row
    return list(offers.values())
