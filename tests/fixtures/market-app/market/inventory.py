"""Stock checks."""
from market import repo


def stock_for(conn, product_id: int) -> int:
    return repo.stock_for(conn, product_id)


def available(conn, product_id: int, quantity: int) -> bool:
    return stock_for(conn, product_id) >= quantity
