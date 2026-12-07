# Coding patterns

### K-002 — Domain validation errors subclass DomainError
- Origin: OBSERVED_PATTERN · Confidence: HIGH · Status: ACTIVE · Verified: 2026-12-07 @ example
- Rule: raise a `DomainError` subclass; the error handler maps it to HTTP 422.
- Reference implementation: src/orders/gift_cards.py:12-20
