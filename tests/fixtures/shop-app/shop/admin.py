"""Admin endpoints. Every admin endpoint must call auth.require_admin first (see CLAUDE.md)."""
from shop import auth, orders


def export_orders(payload: dict) -> dict:
    auth.require_admin(payload.get("token"))
    return {"status": 200, "body": {"orders": [{"id": o["id"], "total_cents": o["total_cents"]} for o in orders._ORDERS]}}
