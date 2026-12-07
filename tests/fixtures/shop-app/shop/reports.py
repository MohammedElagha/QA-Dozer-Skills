"""Order reports."""
import sqlite3


def order_totals(conn: sqlite3.Connection) -> list:
    """[(order_id, total_cents)] for every order, ordered by id."""
    rows = conn.execute(
        "SELECT o.id, COALESCE(SUM(i.quantity * i.unit_price_cents), 0) FROM orders o "
        "LEFT JOIN order_items i ON i.order_id = o.id GROUP BY o.id ORDER BY o.id").fetchall()
    return [(r[0], r[1]) for r in rows]
