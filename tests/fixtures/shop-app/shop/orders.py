import logging

from shop import pricing

log = logging.getLogger("shop.orders")
_ORDERS = []


def create_order(customer_email: str, unit_price_cents: int, quantity: int) -> dict:
    amount = pricing.total(unit_price_cents, quantity)
    order = {"id": len(_ORDERS) + 1, "customer": customer_email, "total_cents": amount}
    _ORDERS.append(order)
    log.info("order %s created total=%s", order["id"], amount)
    return order
