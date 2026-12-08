"""Pricing rules (R1, R2)."""
from market import money

TAX_PERCENT = 8


def tier_discount_percent(quantity: int) -> int:
    if quantity >= 50:
        return 10
    if quantity >= 10:
        return 5
    return 0


def line_total(unit_price_cents: int, quantity: int) -> int:
    gross = unit_price_cents * quantity
    return gross - money.percent_of(gross, tier_discount_percent(quantity))


def order_total(lines: list) -> dict:
    """lines: [(unit_price_cents, quantity)] -> subtotal, tax and total in cents."""
    subtotal = sum(line_total(price, qty) for price, qty in lines)
    tax = money.percent_of(subtotal, TAX_PERCENT)
    return {"subtotal_cents": subtotal, "tax_cents": tax, "total_cents": subtotal + tax}
