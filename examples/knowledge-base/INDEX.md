# QADozer knowledge index

Illustrative example of a target project's `.qadozer/` knowledge base. Format: `id | type | status | paths | tags | doc | summary`.

- K-001 | POLICY | ACTIVE | paths: * | tags: logging, pii | knowledge/SECURITY.md#k-001 | Never log customer emails or coupon codes
- K-002 | CODING_PATTERN | ACTIVE | paths: src/orders/** | tags: errors, api | knowledge/CODING-PATTERNS.md#k-002 | Domain validation errors subclass DomainError and map to 422
- K-003 | GOTCHA | ACTIVE | paths: src/orders/checkout.py | tags: idempotency, retry, coupon | knowledge/GOTCHAS.md#k-003 | Side effects before the idempotency lookup repeat on client retry
- K-004 | WATCHPOINT | ACTIVE | paths: src/orders/**, src/billing/** | tags: money, transaction | knowledge/WATCHPOINTS.md#k-004 | Money-moving changes need rollback and retry cases
