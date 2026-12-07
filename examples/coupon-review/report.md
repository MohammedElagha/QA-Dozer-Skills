<!-- qadozer-report run=qdz-example-coupon revision=2 -->
# QADozer Report - qdz-example-coupon

**Verdict: FAIL** (scope-specific; fail threshold: MEDIUM)  
Objective: Verify the new coupon support added to order checkout (POST /orders) in the latest uncommitted change.  
Scope: CHANGE - `src/orders/checkout.py`, `src/orders/coupons.py`, `POST /orders`
Environment: local
Generated: 2026-12-07T17:50:13Z (revision 2)

## Summary
- FUN-002 MEDIUM CONFIRMED: Expired coupon returns HTTP 500 instead of 422
- SEC-001 MEDIUM POLICY_VIOLATION: Customer email and coupon code logged at INFO
- test T4 failed (CODE_DEFECT)
- functional readiness FAILED for POST /orders (A2)
- Findings: 2 MEDIUM, 1 LOW. Tests: 1 failed, 3 passed.

## Changes since last report
- FUN-001 remediation_status: VALIDATED -> CLOSED
- FUN-001 verification_status: unset -> PASSED

## Executed
| Assignment | Skill | Depth | State | Notes |
|---|---|---|---|---|
| A1 | architecture | QUICK | DONE | Placement and layering match gift_cards.py. One minor inconsistency: coupon errors raise ValueError instead of the module's DomainError. |
| A2 | functional | FOCUSED | DONE | Reused tests/test_checkout.py and added 4 temporary tests. AC1 passes; AC2 fails on client retry (coupon applied to two orders); AC3 returns 500 instead of 422. |
| A3 | security | QUICK | DONE | Static differential review. Authorization unchanged and enforced (require_user). Coupon code and email written to the INFO log, violating the logging policy. |
| A4 | performance | SKIP | SKIPPED | one extra indexed lookup per order; no loops or new queries in hot paths |
| A5 | e2e | QUICK | BLOCKED | functional gate from A2 not satisfied (POST /orders: FAILED) |
| R1 | responder | - | DONE | FIX_SELECTED: fixed FUN-001 (selected). SEC-001, FUN-002 and ARC-001 left as suggestions because they were not selected. |

## Findings
| ID | Severity | Confidence | Status | Title | Location | Remediation |
|---|---|---|---|---|---|---|
| FUN-001 | HIGH | HIGH | CONFIRMED | Coupon redeemed twice when POST /orders is retried | `src/orders/checkout.py:58-66 (create_order)` | CLOSED |
| FUN-002 | MEDIUM | HIGH | CONFIRMED | Expired coupon returns HTTP 500 instead of 422 | `src/orders/coupons.py:18-24 (validate_coupon)` | VALIDATED |
| SEC-001 | MEDIUM | HIGH | POLICY_VIOLATION | Customer email and coupon code logged at INFO | `src/orders/checkout.py:52 (apply_coupon)` | VALIDATED |
| ARC-001 | LOW | HIGH | CONFIRMED | Coupon validation raises ValueError instead of DomainError | `src/orders/coupons.py:18-24 (validate_coupon)` | VALIDATED |

## Tests
1 failed, 3 passed.
Evidence: 4 agent-reported (mechanical = recorded by `qdz exec`; present = artifact exists; agent-reported = not located).
- `T4` FAILED [CODE_DEFECT]: expired coupon returns 422 and creates no order - expected: 422, no order row; actual: 500, no order row

## Recommendations
- `FUN-002`: Raise a DomainError subclass.
- `SEC-001`: Log order id and coupon id only.
- `ARC-001`: Raise InvalidCoupon(DomainError) like InvalidGiftCard.

## Blockers, skipped and unverified
- Skipped [A3] dependency audit: no dependency or lockfile changes
- Possible duplicates (not merged, needs judgment): FUN-002 / ARC-001

_Verdict covers only the scope above. It is not a statement that the whole application is secure or defect-free._
