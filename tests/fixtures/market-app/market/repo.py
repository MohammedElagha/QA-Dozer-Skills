"""Data access. All SQL for the domain modules lives here and uses parameters."""
import sqlite3


def get_product(conn: sqlite3.Connection, product_id: int):
    row = conn.execute("SELECT id, name, price_cents, weight_g FROM products WHERE id = ?", (product_id,)).fetchone()
    return dict(row) if row else None


def list_products(conn: sqlite3.Connection) -> list:
    return [dict(r) for r in conn.execute("SELECT id, name, price_cents, weight_g FROM products ORDER BY id")]


def stock_for(conn: sqlite3.Connection, product_id: int) -> int:
    row = conn.execute("SELECT quantity FROM stock WHERE product_id = ?", (product_id,)).fetchone()
    return row["quantity"] if row else 0


def stock_levels(conn: sqlite3.Connection) -> dict:
    return {r["product_id"]: r["quantity"] for r in conn.execute("SELECT product_id, quantity FROM stock")}


def get_user(conn: sqlite3.Connection, user_id: int):
    row = conn.execute("SELECT id, email, role FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def insert_order(conn: sqlite3.Connection, user_id: int, status: str, total_cents: int, items: list,
                 created_at: str) -> int:
    cur = conn.execute("INSERT INTO orders (user_id, status, total_cents, created_at) VALUES (?, ?, ?, ?)",
                       (user_id, status, total_cents, created_at))
    oid = cur.lastrowid
    conn.executemany("INSERT INTO order_items (order_id, product_id, quantity, unit_price_cents) VALUES (?, ?, ?, ?)",
                     [(oid, pid, qty, price) for pid, qty, price in items])
    conn.commit()
    return oid


def orders_for_user(conn: sqlite3.Connection, user_id: int) -> list:
    return [dict(r) for r in conn.execute(
        "SELECT id, status, total_cents, created_at FROM orders WHERE user_id = ? ORDER BY id DESC", (user_id,))]
