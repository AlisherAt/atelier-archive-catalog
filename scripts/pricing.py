"""Customer price in whole KZT, including the merchant's configured 4% charge."""
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

TAX = Decimal("0.04")
MIN_SAVING = Decimal("0.08")


def quote(sale, regular, rate):
    sale, regular, rate = (Decimal(str(x)) for x in (sale, regular, rate))
    if not all(x.is_finite() and x > 0 for x in (sale, regular, rate)) or sale >= regular:
        return None
    base = sale * rate
    reference = int((regular * rate).to_integral_value(rounding=ROUND_FLOOR))
    if not reference:
        return None
    store_discount = 1 - sale / regular
    margin = 15 if base >= 150000 or store_discount < Decimal("0.35") else 18
    if base < 60000 and store_discount >= Decimal("0.50"):
        margin = 20
    for markup in (margin, 12):
        total = int((base * (1 + Decimal(markup) / 100) * (1 + TAX)).to_integral_value(rounding=ROUND_CEILING))
        saving = 1 - Decimal(total) / reference
        if saving >= MIN_SAVING:
            return {"priceKzt": total, "referenceKzt": reference, "saving": int(saving * 100),
                    "markup": markup, "tax": int(TAX * 100)}
    return None
