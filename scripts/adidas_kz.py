"""Read displayed KZT markdowns and size stock from adidas Kazakhstan's sale pages."""

import json
import re
from urllib.parse import urlsplit


def make_offer(store, item, schema):
    from stores import identity

    article = item["article"]
    quote = schema.get("offers", {})
    url = item["url"]["absolute"]
    image = schema.get("image", "")
    category = {"Одежда": "clothing", "Обувь": "shoes"}.get(next(iter(item["productPath"]), None))
    if not category or not re.fullmatch(r"[A-Z0-9]{5,12}", article):
        return None
    if (schema.get("brand") != "adidas" or quote.get("sku") != article or
            quote.get("priceCurrency") != "KZT" or quote.get("availability") != "https://schema.org/InStock" or
            item["isAvailable"] is not True or url != schema.get("url") or
            not url.startswith("https://adidas.kz/") or not urlsplit(url).path.endswith("-"+article.lower()) or
            not image.startswith("https://proxy-media.adidas.kz/images/")):
        return None
    price = item["price"]
    current, original = price.get("sale"), price.get("first")
    if (price.get("currency") != "₸" or type(current) != int or type(original) != int or
            not 0 < current < original or current != quote.get("price")):
        return None
    # The two prices describe one colour article. Sizes belong to that same article.
    stock = {str(s["title"]): str(s["id"]) for s in item["sizes"]
             if s.get("title") and s.get("id") and s.get("isAvailable") is True and
             isinstance(s.get("balance"), int) and s["balance"] > 0}
    if not stock:
        return None
    model = item.get("baseInfo", {}).get("modelNumber") or article
    name = item["displayName"]
    color = item.get("color") or item.get("defaultColor") or ""
    attributes = {"Артикул": article}
    if color:
        attributes["Цвет"] = color
    if item.get("division"):
        attributes["Линейка"] = item["division"]
    return dict(id="adidas-kz-"+article.lower(), groupId=identity(store.domain, model, name, item["sizeChart"]),
                modelName=name, title=name+" · "+color if color else name, variantLabel=color,
                attributes=attributes, brand="adidas", category=category, region=store.region, store=store.name,
                sourceUrl=url, image=image, imageScope="variant", price=current, originalPrice=original,
                currency="KZT", sizes=list(stock), sizeSkus=stock, legacyIds=[])


def page_offers(page, store, path="/sale-ru"):
    schemas = [json.loads(t) for t in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)]
    listing = next((s for s in schemas if s.get("@type") == "ItemList"), None)
    nuxt = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not listing or listing.get("url") != "https://adidas.kz"+path or not nuxt:
        raise ValueError("adidas.kz sale page format has changed")
    schemas_by_sku = {p["offers"]["sku"]: p for row in listing["itemListElement"]
                      if (p := row["item"]).get("@type") == "Product" and p.get("offers", {}).get("sku")}
    values = json.loads(nuxt[1])

    def resolve(index):
        if not isinstance(index, int) or index < 0:
            return None
        value = values[index]
        if isinstance(value, list):
            return [resolve(i) for i in value]
        if isinstance(value, dict):
            return {k: resolve(i) for k, i in value.items()}
        return value

    keys = ("article", "isAvailable", "url", "price", "productPath", "sizes", "baseInfo", "division",
            "displayName", "color", "defaultColor", "sizeChart")
    rows = []
    for record in values:
        if not isinstance(record, dict) or not {"article", "sizes", "price", "productPath"}.issubset(record):
            continue
        sku = resolve(record["article"])
        if sku in schemas_by_sku:
            item = {key: resolve(record[key]) for key in keys if key in record}
            offer = make_offer(store, item, schemas_by_sku[sku])
            if offer:
                rows.append(offer)
    return rows


def collect_adidas_kz(client, store):
    # Pagination can redirect away from the Russian sale. These three canonical
    # sale listings supply distinct styles and visible size availability.
    rows = {}
    for path, category in [("/sale-ru", None), ("/obuv/sale-ru", "shoes"), ("/odezhda/sale-ru", "clothing")]:
        for row in page_offers(client.read(path), store, path):
            if category is None or row["category"] == category:
                rows[row["id"]] = row
    return list(rows.values())
