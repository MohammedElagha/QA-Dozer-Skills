"""Cart input handling (R3)."""
from market import repo

MAX_QUANTITY = 99


def parse_quantity(raw) -> int:
    if isinstance(raw, bool):
        raise ValueError("quantity must be a whole number")
    if isinstance(raw, int):
        qty = raw
    elif isinstance(raw, str) and raw.strip().isdigit():
        qty = int(raw.strip())
    else:
        raise ValueError("quantity must be a whole number")
    if not 1 <= qty <= MAX_QUANTITY:
        raise ValueError("quantity must be between 1 and 99")
    return qty


def build_lines(conn, items: list) -> list:
    """items: [{"product_id": .., "quantity": ..}] -> [(product, quantity)]."""
    lines = []
    for item in items:
        product = repo.get_product(conn, int(item["product_id"]))
        if product is None:
            raise ValueError(f"unknown product {item['product_id']}")
        lines.append((product, parse_quantity(item["quantity"])))
    if not lines:
        raise ValueError("empty cart")
    return lines
