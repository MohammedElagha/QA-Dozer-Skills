# Pricing requirements

- R1: Orders with a subtotal of 10000 cents or more get a 10% discount (rounded down to the cent).
- R2: Orders below 10000 cents get no discount.
- R3: Quantity must be between 1 and 99; otherwise the order is rejected with ValueError.
