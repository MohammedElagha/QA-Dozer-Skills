from shop.orders import create_order


def post_order(payload: dict) -> dict:
    order = create_order(payload["email"], int(payload["unit_price_cents"]), int(payload["quantity"]))
    return {"status": 201, "body": {"id": order["id"], "total_cents": order["total_cents"]}}
