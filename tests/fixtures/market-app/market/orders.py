"""Order placement."""
from market import audit, cart, inventory, pricing, repo


class OutOfStock(Exception):
    pass


def place_order(conn, session, items: list, now: str) -> dict:
    lines = cart.build_lines(conn, items)
    for product, qty in lines:
        if not inventory.available(conn, product["id"], qty):
            raise OutOfStock(product["id"])
    totals = pricing.order_total([(p["price_cents"], q) for p, q in lines])
    oid = repo.insert_order(conn, session.user_id, "NEW", totals["total_cents"],
                            [(p["id"], q, p["price_cents"]) for p, q in lines], now)
    audit.record("order_placed", order_id=oid, user_id=session.user_id, total_cents=totals["total_cents"])
    return {"id": oid, **totals}


def history(conn, user_id: int) -> list:
    return repo.orders_for_user(conn, user_id)
