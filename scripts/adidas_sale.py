"""adidas Japan's Rakuten Fashion shop and two official US sport licensees."""

import json
import re
from urllib.error import HTTPError


# Official operator disclosures:
# https://adidascombatsports.com/pages/help
# https://adidaswrestling.com/pages/contact
STOREFRONTS = {
    "adidascombatsports.com": {
        "vendor": "adidas",
        "types": {
            "Boxing > Boxing Apparel", "Boxing > Boxing Shoes",
            "Taekwondo > Taekwondo Apparel", "Taekwondo > Apparel",
            "Taekwondo > Taekwondo Shoes",
        },
    },
    "adidaswrestling.com": {
        "vendor": "adidaswrestling",
        "types": {"Wrestling Shoes", "Shirts", "Shorts & Pants", "Clothing", "Wrestling Singlets"},
    },
}


def collect_adidas(client, store):
    from stores import product_offers

    if store.domain == "brandavenue.rakuten.co.jp":
        return collect_rakuten(client, store)
    config = STOREFRONTS[store.domain]
    metadata = json.loads(client.read("/meta.json", 1_000_000))
    if (metadata.get("domain"), metadata.get("country"), metadata.get("currency")) != (store.domain, "US", "USD"):
        raise ValueError("Unexpected adidas storefront market")
    offers = {}
    for page in range(1, 6):
        path = "/products.json?limit=250" + (f"&page={page}" if page > 1 else "")
        try:
            products = json.loads(client.read(path))["products"]
        except (OSError, ValueError, KeyError):
            if offers:
                break
            raise
        if not isinstance(products, list):
            raise ValueError("Invalid adidas product feed")
        for product in products:
            if product.get("vendor") != config["vendor"] or product.get("product_type") not in config["types"]:
                continue
            if re.search(r"\b(custom|personalized|sauna|hydrosuit)\b", product["title"], re.I):
                continue
            if not any(option["name"].lower() == "size" for option in product["options"]):
                continue
            for row in product_offers(store, product):
                if row["category"] in {"shoes", "clothing"}:
                    offers[row["id"]] = row
        if len(products) < 250:
            break
    return list(offers.values())


def rakuten_rows(page, item_id, store):
    from stores import identity, plain

    marker = "window.__INITIAL_STATE__ = "
    if marker not in page:
        raise ValueError("Rakuten product state unavailable")
    state = json.JSONDecoder().raw_decode(page.split(marker, 1)[1])[0]
    product = state["itemDetail"]["data"]["product"]
    shop = state["brandInfo"]["data"]
    if (shop.get("brand_cd"), shop.get("brand_url"), shop.get("direct_delivery_flg")) != ("5868", "adidas", "1"):
        return []
    if (product.get("brand_cd"), product.get("brand_name"), product.get("model_cd")) != ("5868", "adidas", item_id):
        return []
    # Rakuten's shop-adidas catalogue is listed among adidas Japan's direct
    # sales channels. Brand and direct-delivery status are checked on every PDP.
    categories = {"シューズ・靴": "shoes", "トップス": "clothing", "パンツ": "clothing",
                  "ジャケット・アウター": "clothing", "スカート": "clothing", "ワンピース・ドレス": "clothing"}
    category = categories.get(product["category_l_name"])
    if not category or product.get("selling_diff_flg") != "0":
        return []
    schemas = [json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)]
    schema = next((s for s in schemas if s.get("@type") == "Product" and s.get("brand", {}).get("name") == "adidas"), {})
    quoted = {o["sku"]: o for o in schema.get("offers", [])}
    gross, list_gross = (int(product[k]) for k in ("selling_price_no_format", "fixed_price_no_format"))
    if not 0 < gross < list_gross:
        return []
    description = plain(product.get("product_exp"))
    name = re.sub(r"^【公式】\s*アディダス\s+adidas\s*(?:返品可|返品不可)?\s*", "", product["product_name"]).strip()
    if " / " in name and re.fullmatch(r"[a-zA-Z0-9 .&'()/+:-]+", name.rsplit(" / ", 1)[1]):
        name = name.rsplit(" / ", 1)[1]
    article = re.search(r"商品番号[：:]\s*([A-Z0-9]{5,12})\b", description)
    model = re.search(r"モデル[：:]\s*([A-Z]{1,4}[0-9]{2,6})(?![0-9])", description)
    url = f"https://{store.domain}/item/{item_id}/"
    rows = {}
    for v in product["product_sku"]:
        color = v["product_color_name"]
        size = v["product_size_name"]
        sku = v["product_color_cd"]
        offer = quoted.get(item_id + sku, {})
        if (offer.get("priceCurrency") != "JPY" or offer.get("availability") != "https://schema.org/InStock"
                or offer.get("itemCondition") not in {"http://schema.org/NewCondition", "https://schema.org/NewCondition"}
                or v.get("inventory_exist_flg") != "1" or v.get("preorder_flg") != "0" or v.get("reserve_flg") != "0"
                or v.get("sale_status") != "1" or not v.get("inventory_info", {}).get("stock", 0) > 0):
            continue
        # Variant-level net prices must match both public tax-inclusive prices.
        net, list_net = int(v["selling_price"]), int(v["fixed_price"])
        if not 0 < net < list_net or int(offer["price"]) != gross or abs(gross * list_net / net - list_gross) > 1:
            continue
        image = offer.get("image", "")
        if not image.startswith("https://tshop.r10s.jp/stylife/cabinet/item/") or not size or not color:
            continue
        if color not in rows:
            attr = {"Цвет": color}
            if article:
                attr["Артикул"] = article[1]
            rows[color] = dict(id=identity(store.domain, item_id, color),
                               groupId=identity(store.domain, model[1] if model else item_id, name),
                               title=name+" · "+color, modelName=name, variantLabel=color, attributes=attr,
                               store=store.name, region=store.region, brand="adidas", category=category,
                               image=image, imageScope="variant", sourceUrl=url, sizes=[], variantUrls={},
                               currency="JPY", price=gross, originalPrice=list_gross, legacyIds=[])
        if size not in rows[color]["variantUrls"]:
            rows[color]["sizes"].append(size)
            rows[color]["variantUrls"][size] = url+"?product_color_cd="+sku
    return list(rows.values())


def collect_rakuten(client, store):
    listing = client.read("/ba/shop-adidas/?sale=2")
    links = re.findall(r'href="https://brandavenue\.rakuten\.co\.jp/item/([A-Z]{2}\d{4})/\?product_color_cd=\d+[^"]*brn_search_list"', listing)
    if not links:
        raise ValueError("No items on adidas Japan's Rakuten Fashion sale page")
    offers = []
    for item_id in list(dict.fromkeys(links))[:36]:
        try:
            page = client.read("/item/"+item_id+"/")
        except HTTPError as error:
            if error.code in {404, 410}:
                continue
            if offers and error.code in {403, 429, 503}:
                break
            raise
        except (OSError, ValueError):
            if offers:
                break
            raise
        offers.extend(rakuten_rows(page, item_id, store))
    return offers
