"""Public regional price histories. Product links always point at UNIQLO.

The Japanese list publishes the lowest price across variants, not SKU stock.
Those rows accept a request for a size and colour only, never a stock claim.
"""
import base64
from datetime import datetime, timedelta, timezone
import gzip
import io
import json
import re
from urllib.error import HTTPError

LOCAL = timezone(timedelta(hours=9))
JP = "m-ey.net"
KR = "naamu.net"
JP_NAMES = (
    ("フランネルボクシーシャツ", "Свободная фланелевая рубашка"),
    ("フランネルシャツ", "Фланелевая рубашка"), ("ブロードシャツ", "Рубашка из поплина"),
    ("オックスフォードシャツ", "Рубашка оксфорд"), ("ブラウス", "Блузка"), ("ポロシャツ", "Поло"),
    ("カシミヤ", "Кашемировый джемпер"), ("メリノクルーネックカーディガン", "Кардиган из шерсти мериноса"),
    ("メリノクルーネックセーター", "Джемпер из шерсти мериноса"), ("スフレヤーンリラックスカーディガン", "Свободный кардиган Soufflé Yarn"),
    ("スフレヤーンクルーネックセーター", "Джемпер Soufflé Yarn"), ("タートルネックセーター", "Водолазка"),
    ("ポロセーター", "Джемпер с воротником поло"), ("セーター", "Джемпер"), ("カーディガン", "Кардиган"),
    ("フリースジョガーパンツ", "Флисовые джоггеры"), ("スウェットパンツ", "Спортивные брюки"),
    ("スウェットシャツ", "Свитшот"), ("スウェットフルジップパーカ", "Худи на молнии"),
    ("フリースジャケット", "Флисовая куртка"), ("フリースフルジップパーカ", "Флисовая толстовка на молнии"),
    ("フリースコンビネーションジャケット", "Куртка из комбинированного флиса"),
    ("ダウン", "Пуховик"), ("ジャケット", "Куртка"), ("ブルゾン", "Куртка"), ("パーカ", "Парка"),
    ("バギーバレルレッグジーンズ", "Джинсы-баллоны"), ("ジーンズ", "Джинсы"), ("レギンス", "Легинсы"),
    ("ショートパンツ", "Шорты"), ("ワイドイージーパンツ", "Широкие брюки на резинке"), ("パンツ", "Брюки"),
    ("プリーツスカート", "Плиссированная юбка"), ("コーデュロイミニスカート", "Вельветовая мини-юбка"),
    ("スカート", "Юбка"), ("ワンピース", "Платье"), ("シャツ", "Рубашка"),
)
KR_NAMES = (
    ("셔츠재킷", "Куртка-рубашка"), ("PUFFTECH재킷", "Утеплённая куртка PUFFTECH"),
    ("윈드블럭후리스재킷", "Ветрозащитная флисовая куртка"), ("후리스풀집재킷", "Флисовая куртка на молнии"),
    ("후리스풀집파카", "Флисовая толстовка на молнии"), ("코듀로이베스트", "Вельветовый жилет"),
    ("데님셔츠", "Джинсовая рубашка"), ("코튼셔츠", "Хлопковая рубашка"), ("플란넬박시셔츠", "Свободная фланелевая рубашка"),
    ("리넨블렌드블라우스", "Блузка из смесового льна"), ("스웨트셔츠", "Свитшот"),
    ("헨리넥T", "Лонгслив хенли"), ("폴로셔츠", "Поло"), ("셔츠", "Рубашка"),
    ("스트레이트진", "Прямые джинсы"), ("와이드팬츠", "Широкие брюки"), ("앵클팬츠", "Брюки до щиколотки"),
    ("스웨트팬츠", "Спортивные брюки"), ("팬츠", "Брюки"), ("스웨터", "Джемпер"), ("가디건", "Кардиган"),
    ("재킷", "Куртка"), ("파카", "Парка"), ("레깅스", "Легинсы"), ("스커트", "Юбка"),
    ("크루넥T", "Футболка с круглым вырезом"), ("블라우스", "Блузка"), ("브라탑", "Топ со встроенным бра"),
)


def product_name(raw, market):
    if raw.startswith("GU") or re.search("ビーニー|グローブ|キャップ|マフラー|バッグ|ミトン|ソックス|帽子|장갑|글러브|비니", raw):
        return ""
    if market == JP and re.search("Tシャツ|ネックT|リブT", raw):
        name = "Футболка"
    else:
        name = next((value for word, value in (JP_NAMES if market == JP else KR_NAMES) if word in raw), "")
    if not name:
        return ""
    for pattern, value in [("ヒートテック|히트텍","HEATTECH"),("エアリズム|AIRism","AIRism"),("PEANUTS","Peanuts"),
                           ("^3D","3D"),("ストライプ|스트라이프","в полоску"),("チェック|체크","в клетку"),
                           ("丈長め","удлинённая модель"),("丈短め","укороченная модель"),("スリーブレス|슬리브리스","без рукавов")]:
        if re.search(pattern, raw):
            name += " " + value
    return name


def base(store, pid, name, audience, price, regular, image, checked):
    from stores import identity
    market = "jp/ja" if store.domain == JP else "kr/ko"
    return dict(brand="UNIQLO", category="clothing", store=store.name, region=store.region, gender=audience,
                groupId=identity("uniqlo", market, pid), modelName=name, title=name,
                sourceUrl=f"https://www.uniqlo.com/{market}/products/{pid}/00",
                price=price, originalPrice=regular, currency=store.currency, image=image, imageScope="model",
                attributes={"Артикул":pid[1:7]}, legacyIds=[], variantLabel="", priceChecked=checked,
                confirmStock=True, sizes=[])


def japan_rows(page, store, now):
    from stores import identity
    match = re.search(r'const b64="([a-zA-Z0-9+/=]+)"', page)
    if not match:
        raise ValueError("Missing Japan price history")
    with gzip.GzipFile(fileobj=io.BytesIO(base64.b64decode(match[1], validate=True))) as source:
        raw = source.read(6_000_001)
    if len(raw) > 6_000_000:
        raise ValueError("Japan data too large")
    today = now.astimezone(LOCAL).date()
    rows = []
    for pid, p in json.loads(raw).items():
        if not re.fullmatch(r"E[0-9]{6}-000", pid) or not p.get("h") or not p.get("o"):
            continue
        history = p["h"]
        date, price, _ = history[-1]
        if not (today-timedelta(days=1)).isoformat() <= date <= today.isoformat():
            continue
        flags = p.get("f", [])
        if "値下げ" not in flags or "まとめ買い" in flags:
            continue
        # The third field is a maximum across variants. Never use it as an old price.
        prior = next((v for day,v,_ in reversed(history[:-1]) if v != price and
                      (today-timedelta(days=31)).isoformat() <= day < date), 0)
        if not 0 < price < prior:
            continue
        name = product_name(p["n"], JP)
        gender = set(p["g"])
        audience = ("kids" if gender & {"キッズ","ベビー"} else "unisex" if {"ウィメンズ","メンズ"} <= gender
                    else "women" if "ウィメンズ" in gender else "men" if "メンズ" in gender else "")
        if not name or not audience:
            continue
        sku = pid[1:7]
        color = next((k for k in p["o"] if re.fullmatch(r"\d{2}", str(k))), None)
        if not color:
            continue
        img = f"https://image.uniqlo.com/UQ/ST3/jp/imagesgoods/{sku}/item/jpgoods_{color}_{sku}_3x4.jpg?width=750"
        row = base(store,pid,name,audience,price,prior,img,date)
        row.update(id=identity(store.domain,pid), requestSize=True, priceFrom=True,
                   photoCodes=[code for code in p["o"] if re.fullmatch(r"\d{2}", str(code))][:3])
        rows.append(row)
    return rows


def korea_ids(page):
    body = page.split("<body",1)[-1].split("</body>",1)[0].split("<script>self.__next_f.push",1)[0]
    parts = re.split(r'href="/uniqlo/(E\d{6}-\d{3})/"', body)
    ids = []
    for pid, block in zip(parts[1::2], parts[2::2]):
        text = " ".join(re.sub(r"<[^>]+>", " ", block).lstrip(">").split())
        discount = re.search(r"(?<!\d)(\d{2})\s*%", text)
        if discount and 21 <= int(discount[1]) < 100 and product_name(text[:48], KR) and "품절" not in text:
            ids.append(pid)
    return list(dict.fromkeys(ids))[:50]


def korea_rows(page, pid, store, now):
    from stores import identity
    body = page.replace('\\"','"')
    start = re.search(r'"product":(?=\{"id":\d+,"productId":")', body)
    if not start:
        return []
    p = json.JSONDecoder().raw_decode(body[start.end():])[0]
    if p.get("productId") != pid or p.get("url") != f"https://www.uniqlo.com/kr/ko/products/{pid}" or p.get("soldOut") is not False:
        return []
    name = product_name(p["name"], KR)
    price, regular = p["currentPrice"], p["originalPrice"]
    if not name or p["payPrice"] != price or not 0 < price < regular:
        return []
    thumb = p.get("thumbnail","")
    if not re.fullmatch(r"/img/[0-9a-f]+/[^/?#\\]+\.webp", thumb):
        return []
    local = now.astimezone(LOCAL)
    def age(key):
        return local - datetime.fromisoformat(p[key]).replace(tzinfo=LOCAL)
    if not timedelta(0) <= age("checkedAt") <= timedelta(hours=36):
        return []
    audience = {"W":"women","M":"men","MW":"unisex","WM":"unisex","K":"kids","B":"kids"}.get(p.get("genders"),"")
    if p.get("genders") in ("M,W","W,M"):
        audience="unisex"
    if p["name"].startswith(("KIDS","GIRLS","BOYS","BT","BN")) or any(
            re.search("세|개월",opt.get("name","")) for opt in p["options"]):
        audience="kids"
    item = base(store,pid,name,audience,price,regular,"https://naamu.net"+thumb,p["checkedAt"])
    if not timedelta(0) <= age("stockCheckedAt") <= timedelta(hours=72):
        return [dict(item,id=identity(store.domain,pid),requestSize=True,priceFrom=True)]
    axes = {a["name"]: a["values"] for a in p["axes"]}
    rows = {}
    for option in p["options"]:
        if option.get("isAvailable") is not True or not (option.get("stockQty") or 0) > 0 or option.get("addPrice") != 0:
            continue
        shade, _, size = option["name"].partition(" / ")
        if shade not in axes.get("색상",[]) or size not in axes.get("사이즈",[]):
            continue
        if shade not in rows:
            rows[shade] = dict(item, id=identity(store.domain,pid,shade), sizes=[], variantLabel=shade,
                               attributes={**item["attributes"],"Цвет":shade}, title=name+" · "+shade)
        if size not in rows[shade]["sizes"]:
            rows[shade]["sizes"].append(size)
    return list(rows.values())


def verified_japan(rows, images):
    from pricing import quote
    verified = []
    for row in rows:
        codes = row.pop("photoCodes")
        if not quote(row["price"],row["originalPrice"],1):
            continue
        sku = row["attributes"]["Артикул"]
        paths = [f"/UQ/ST3/{market}/imagesgoods/{sku}/item/{prefix}goods_{code}_{sku}_3x4.jpg?width=750"
                 for code in codes for market,prefix in (("jp","jp"), ("AsianCommon",""))]
        for path in paths:
            try:
                if images.read(path,check_photo=True):
                    row["image"] = images.root + path
                    verified.append(row)
                    break
            except HTTPError as error:
                if error.code in (403,429,503):
                    return verified
            except (OSError, ValueError):
                break
    return verified


def collect_uniqlo(client,store):
    now = datetime.now(timezone.utc)
    if store.domain == JP:
        from stores import Store, ShopClient
        rows = japan_rows(client.read("/uniqlo-price-watch/"),store,now)
        return verified_japan(rows,ShopClient(Store("UNIQLO","image.uniqlo.com","Япония","JP","JPY")))
    if store.domain != KR:
        raise ValueError("Unsupported UNIQLO market")
    rows = []
    for pid in korea_ids(client.read("/uniqlo/?more=1")):
        try:
            rows.extend(korea_rows(client.read("/uniqlo/"+pid+"/"),pid,store,now))
        except HTTPError as exc:
            if exc.code in (403,429,503):
                if rows:
                    break
                raise
        except (OSError,TypeError,ValueError,KeyError):
            continue
    return rows
