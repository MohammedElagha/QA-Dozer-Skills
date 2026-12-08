# Market requirements

## Pricing
- R1: Line totals are unit price x quantity. Bulk tiers per line: 10-49 units get 5% off, 50 or more units get 10% off (rounded down to the cent).
- R2: Tax is 8% of the discounted subtotal, rounded down to the cent. Order total = discounted subtotal + tax.
- R3: Quantity is a whole number from 1 to 99. Anything else (0, 100, "2.5", "abc", booleans) is rejected with ValueError.

## Coupons
- C1: Coupon codes are case-insensitive. An unknown code is rejected with ValueError (HTTP 400).
- C2: A coupon applies to the discounted subtotal, before tax; tax is computed on the amount after the coupon.
- C3: A coupon never makes the order total negative. One coupon per order.

## Orders and history
- H1: Customers see only their own orders; admins may pass any `user_id`.
- H2: Order history pages are 1-based (`page=1` is the newest `size` orders), newest first, optionally filtered by status.

## Shipping
- S1: Shipping is charged per started kilogram: domestic 500 cents/kg, international 1500 cents/kg.
- S2: Order shipping uses the total weight of all units in the order.

## Performance
- P1: The storefront listing (`catalog.product_listing`) runs a constant number of SQL queries regardless of the number of products.
- P2: `reports.revenue_by_status` runs a single SQL query.
