"""SQLite schema and seed data (synthetic)."""
import sqlite3

SCHEMA = """
CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'customer');
CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT NOT NULL, price_cents INTEGER NOT NULL, weight_g INTEGER NOT NULL);
CREATE TABLE stock (product_id INTEGER PRIMARY KEY, quantity INTEGER NOT NULL);
CREATE TABLE orders (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, status TEXT NOT NULL,
                     total_cents INTEGER NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE order_items (order_id INTEGER NOT NULL, product_id INTEGER NOT NULL, quantity INTEGER NOT NULL,
                          unit_price_cents INTEGER NOT NULL);
"""


def connect(path: str = ":memory:") -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def seed(conn: sqlite3.Connection, products: int = 5, users: int = 3) -> None:
    for i in range(1, users + 1):
        conn.execute("INSERT INTO users (id, email, role) VALUES (?, ?, ?)",
                     (i, f"user{i}@example.invalid", "admin" if i == 1 else "customer"))
    for i in range(1, products + 1):
        conn.execute("INSERT INTO products (id, name, price_cents, weight_g) VALUES (?, ?, ?, ?)",
                     (i, f"Product {i}", 1000 * i, 400 * i))
        conn.execute("INSERT INTO stock (product_id, quantity) VALUES (?, ?)", (i, 0 if i % 4 == 0 else 100))
    conn.commit()
