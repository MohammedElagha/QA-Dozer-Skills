"""Pricing rules (see docs/requirements.md)."""

DISCOUNT_THRESHOLD_CENTS = 10_000
DISCOUNT_PERCENT = 10


def subtotal(unit_price_cents: int, quantity: int) -> int:
    if not 1 <= quantity <= 99:
        raise ValueError("quantity must be between 1 and 99")
    return unit_price_cents * quantity


def discount(subtotal_cents: int) -> int:
    if subtotal_cents >= DISCOUNT_THRESHOLD_CENTS:
        return subtotal_cents * DISCOUNT_PERCENT // 100
    return 0


def total(unit_price_cents: int, quantity: int) -> int:
    s = subtotal(unit_price_cents, quantity)
    return s - discount(s)
