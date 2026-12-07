# Watchpoints

### K-004 — Money-moving changes need rollback and retry cases
- Trigger: changes under src/orders/** or src/billing/**
- Require: functional FOCUSED with transaction rollback and idempotency (retry) cases.
- Basis: K-003
