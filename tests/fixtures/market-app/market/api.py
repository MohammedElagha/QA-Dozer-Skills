"""HTTP-style handlers: parse input, check the session, call a service, format output."""
from market import auth, catalog, orders, reports
from market.orders import OutOfStock


def _ok(body, status=200):
    return {"status": status, "body": body}


def _err(status, message):
    return {"status": status, "body": {"error": message}}


def get_listing(conn, session, payload: dict) -> dict:
    return _ok({"products": catalog.product_listing(conn)})


def post_order(conn, session, payload: dict) -> dict:
    if session is None:
        return _err(401, "login required")
    try:
        order = orders.place_order(conn, session, payload.get("items") or [], payload.get("now", "2026-01-01T00:00:00Z"))
    except ValueError as exc:
        return _err(400, str(exc))
    except OutOfStock:
        return _err(409, "out of stock")
    return _ok(order, 201)


def get_my_orders(conn, session, payload: dict) -> dict:
    if session is None:
        return _err(401, "login required")
    return _ok({"orders": orders.history(conn, session.user_id)})


def get_admin_revenue(conn, session, payload: dict) -> dict:
    try:
        auth.require_role(session, "admin")
    except auth.Forbidden:
        return _err(403, "admin only")
    return _ok({"revenue": reports.revenue_by_status(conn)})
