"""Storefront catalog."""
from market import repo


def product_listing(conn) -> list:
    """Products with an in-stock flag for the storefront (P1: constant number of queries)."""
    stock = repo.stock_levels(conn)
    return [dict(p, in_stock=stock.get(p["id"], 0) > 0) for p in repo.list_products(conn)]
