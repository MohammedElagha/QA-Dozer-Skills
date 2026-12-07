# Gotchas

### K-003 — Side effects before the idempotency lookup repeat on client retry
- Origin: OBSERVED_PATTERN · Confidence: HIGH · Status: ACTIVE · Verified: 2026-12-07 @ example
- Symptom: a single-use coupon was redeemed twice when POST /orders was retried.
- Root cause (verified): `redeem_coupon()` ran before the idempotency lookup and outside `save_order`'s transaction.
- Conditions: client retries with the same Idempotency-Key; any side effect placed before the lookup.
- Resolution: perform side effects inside the `save_order` transaction after the lookup.
- Watch: any new side effect added to `create_order`.
- Evidence: example run qdz-example-coupon FUN-001 (fix verified by T3)
