"""Reporting queries (P2)."""


def revenue_by_status(conn) -> dict:
    """{status: revenue_cents} computed from order items (quantity x unit price), one query."""
    rows = conn.execute(
        "SELECT o.status, SUM(i.quantity * i.unit_price_cents) AS revenue "
        "FROM orders o JOIN order_items i ON i.order_id = o.id GROUP BY o.status ORDER BY o.status")
    return {r["status"]: r["revenue"] for r in rows}


def top_products(conn, limit: int = 5) -> list:
    rows = conn.execute(
        "SELECT product_id, SUM(quantity) AS units FROM order_items GROUP BY product_id "
        "ORDER BY units DESC, product_id LIMIT ?", (limit,))
    return [(r["product_id"], r["units"]) for r in rows]
