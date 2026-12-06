"""Build one complete validated snapshot; failures never overwrite the live file."""
import argparse
import json
import math
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from pricing import quote


def https(value):
    try:
        url = urlsplit(value)
        return url.scheme == "https" and bool(url.hostname) and not url.username and not url.password
    except (ValueError, TypeError):
        return False


def build(offers, reports, rates, now):
    products = {}
    references = {}
    valid_rates = {}
    for currency, record in rates.items():
        try:
            kz_date = now.astimezone(timezone(timedelta(hours=5))).date()
            age = (kz_date - date.fromisoformat(record["asOf"][:10])).days
            max_age = 7 if record.get("kind") == "cross" else 2
            rate = float(record["rate"])
            if 0 <= age <= max_age and math.isfinite(rate) and rate > 0 and https(record["source"]):
                valid_rates[currency] = record
        except (TypeError, ValueError, KeyError):
            continue
    if any(row.get("currency") == "KZT" for row in offers):
        valid_rates["KZT"] = {"rate": 1, "kind": "native", "asOf": now.date().isoformat(),
                              "label": "Цена магазина в тенге", "source": "https://adidas.kz/sale-ru"}
    if not valid_rates:
        raise ValueError("No recent verified Kaspi exchange rate")
    for row in offers:
        if row["currency"] not in valid_rates or not https(row["sourceUrl"]) or not https(row["image"]):
            continue
        request_only = (row.get("requestSize") is True and row.get("confirmStock") is True and
                        row.get("sourceType") == "priceHistory" and row.get("brand") == "UNIQLO" and
                        urlsplit(row["sourceUrl"]).hostname == "www.uniqlo.com")
        if row["category"] not in {"clothing", "jewelry", "shoes"} or (not row["sizes"] and not request_only):
            continue
        if row.get("referenceOnly"):
            references[row["id"]] = {key: row[key] for key in (
                "id", "brand", "category", "store", "title", "sourceUrl", "price", "originalPrice", "currency", "sizes")}
            continue
        price = quote(row["price"], row["originalPrice"], valid_rates[row["currency"]]["rate"])
        if price:
            products[row["id"]] = {**row, **price}
    if not any(item.get("ok") for item in reports):
        raise ValueError("All stores failed")
    if not products and any(not item.get("ok") for item in reports):
        raise ValueError("Partial source failure and no qualifying offers")
    ordered = sorted(products.values(), key=lambda row: (-row["saving"], row["priceKzt"], row["id"]))
    return {"version": 1, "updatedAt": now.isoformat(), "rates": valid_rates,
            "sources": [{k: r[k] for k in ("store","region","count","ok","partial","pages") if k in r} for r in reports],
            "products": ordered, "brandReferences": list(references.values())}


def write_json(path, snapshot):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    os.replace(tmp, path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, help="Use the same-run downloaded offers and rates")
    parser.add_argument("--out", type=Path, default=Path("catalog.json"))
    args = parser.parse_args()
    if args.cache:
        raw = json.loads((args.cache / "offers.json").read_text(encoding="utf-8-sig"))
        rates = json.loads((args.cache / "rates.json").read_text(encoding="utf-8-sig"))
        offers, reports = raw["offers"], raw["reports"]
    else:
        from rates import get_rates
        from stores import collect
        rates = get_rates()
        offers, reports = collect()
    snapshot = build(offers, reports, rates, datetime.now(timezone.utc))
    write_json(args.out, snapshot)
    print(f"Published snapshot: {len(snapshot['products'])} offers, {len(snapshot['rates'])} currencies")
    for r in reports:
        print(r["store"], r.get("count", 0), "ok" if r["ok"] else r.get("error", "unavailable"), file=sys.stderr)
