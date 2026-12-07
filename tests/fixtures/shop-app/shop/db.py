"""SQLite storage for reporting (synthetic data only)."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, customer TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS order_items (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id),
                                        sku TEXT NOT NULL, quantity INTEGER NOT NULL, unit_price_cents INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_items_order ON order_items(order_id);
"""


def connect(path: str = ":memory:") -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    return conn


def seed(conn: sqlite3.Connection, n_orders: int = 200, items_per_order: int = 3) -> None:
    for i in range(1, n_orders + 1):
        conn.execute("INSERT INTO orders (id, customer) VALUES (?, ?)", (i, f"customer{i}@example.invalid"))
        for j in range(items_per_order):
            conn.execute("INSERT INTO order_items (order_id, sku, quantity, unit_price_cents) VALUES (?, ?, ?, ?)",
                         (i, f"SKU-{j}", j + 1, 250 * (j + 1)))
    conn.commit()
