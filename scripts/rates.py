"""Fetch KZT per unit of the source currency from public bank data."""

import argparse
import json
import math
import ssl
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree


KASPI_GUIDE = "https://guide.kaspi.kz/client/ru/transfers/services/own_accounts/q1954"
KASPI_API = "https://guide.kaspi.kz/client/api/v2/intgr/currency/rate/aggregate"
ECB_FEED = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
KZ_TIME = timezone(timedelta(hours=5))


def positive(value):
    rate = float(value)
    if isinstance(value, bool) or not math.isfinite(rate) or rate <= 0:
        raise ValueError("Invalid FX rate")
    return rate


def download(request):
    with urlopen(request, timeout=20) as response:
        body = response.read(65537)
        if len(body) > 65536:
            raise ValueError("Unexpected size of FX data")
        return body, response.headers.get("Date")


def kaspi_rates():
    # The guide uses type 32 for account conversion and type 2 for cash.
    payload = {"use_type": "32", "currency_codes": ["USD", "EUR"], "rate_types": ["BUY", "SALE"]}
    request = Request(KASPI_API, data=json.dumps(payload).encode(), headers={
        "Content-Type": "application/json", "Accept": "application/json",
        "gLanguage": "ru", "gSystem": "kkz",
    })
    data, server_date = download(request)
    if not server_date:
        raise ValueError("Kaspi did not provide a response date")
    observed = parsedate_to_datetime(server_date)
    now = datetime.now(timezone.utc)
    if not -timedelta(minutes=10) <= now - observed <= timedelta(hours=24):
        raise ValueError("Kaspi response date is stale or in the future")
    response = json.loads(data)
    if response.get("status") != "OK" or not isinstance(response.get("body"), list):
        raise ValueError("Unexpected Kaspi response format")
    rates = {}
    for quote in response["body"]:
        code = quote["currency"]
        if code in {"USD", "EUR"}:
            if code in rates or positive(quote["sale"]) < positive(quote["buy"]):
                raise ValueError("Conflicting Kaspi exchange quotes")
            rates[code] = {
                "rate": positive(quote["sale"]),
                "asOf": observed.astimezone(KZ_TIME).date().isoformat(),
                "observedAt": observed.isoformat(timespec="seconds"),
                "source": KASPI_GUIDE,
                "label": "Kaspi · безналичный курс продажи",
                "kind": "kaspi",
            }
    if not rates:
        raise ValueError("Kaspi returned no supported currency")
    return rates


def cross_rates(usd, data, today):
    root = ElementTree.fromstring(data)
    day = root.find(".//{*}Cube[@time]")
    if day is None:
        raise ValueError("Missing ECB reference date")
    reference_date = date.fromisoformat(day.attrib["time"])
    if not 0 <= (today - reference_date).days <= 5:
        raise ValueError("ECB reference date is stale or in the future")
    quotes = {node.attrib["currency"]: positive(node.attrib["rate"]) for node in day}
    rates = {}
    for code in ("JPY", "KRW", "GBP"):
        if code in quotes:
            rate = usd["rate"] * quotes["USD"] / quotes[code]
            rates[code] = {
                "rate": round(rate, 8),
                "asOf": min(usd["asOf"], reference_date.isoformat()),
                "observedAt": usd["observedAt"],
                "source": KASPI_GUIDE, "referenceSource": ECB_FEED,
                "referenceDate": reference_date.isoformat(), "kaspiDate": usd["asOf"],
                "kind": "cross",
                "label": f"Расчет через USD · Kaspi ({usd['asOf']}) и ЕЦБ ({reference_date})",
            }
    return rates


def get_rates():
    rates = kaspi_rates()
    if "USD" in rates:
        try:
            try:
                data, _ = download(Request(ECB_FEED, headers={"Accept": "application/xml"}))
            except URLError as error:
                # Windows' native TLS stack can complete certificate chains that
                # OpenSSL cannot resolve on some local Python installations.
                if sys.platform != "win32" or not isinstance(error.reason, ssl.SSLCertVerificationError):
                    raise
                data = subprocess.check_output([
                    "curl.exe", "--fail", "--silent", "--show-error", "--proto", "=https",
                    "--max-filesize", "65536", "--max-time", "20", ECB_FEED,
                ], timeout=22)
            rates.update(cross_rates(rates["USD"], data, datetime.now(KZ_TIME).date()))
        except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError, ElementTree.ParseError) as error:
            print(f"ECB unavailable; using direct Kaspi quotes only: {error}", file=sys.stderr)
    return rates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    rates = get_rates()
    output.parent.mkdir(exist_ok=True, parents=True)
    temp = output.with_suffix(".tmp")
    temp.write_text(json.dumps(rates, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(output)
    print("Currencies:", ", ".join(rates))


if __name__ == "__main__":
    main()
