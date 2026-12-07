# Pricing requirements

- R1: Orders with a subtotal of 10000 cents or more get a 10% discount (rounded down to the cent).
- R2: Orders below 10000 cents get no discount.
- R3: Quantity must be between 1 and 99; otherwise the order is rejected with ValueError.

# Web UI requirements

- U1: After placing an order, the page shows "Order #<id> confirmed. Total: $<dollars>.<cents>" with the discounted total in US dollars (e.g. 13500 cents -> "$135.00").

# Reporting requirements

- P1: `reports.order_totals` must run a constant number of SQL queries regardless of the number of orders.
