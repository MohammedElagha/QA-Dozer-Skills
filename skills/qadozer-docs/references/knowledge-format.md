# Knowledge format

## Layout (create files lazily, only when they get their first entry)

```
.qadozer/
  INDEX.md                      # one line per entry; the only file read routinely
  config.json                   # optional configuration
  knowledge/
    ARCHITECTURE.md  CODING-PATTERNS.md  DEVELOPER-PREFERENCES.md
    GOTCHAS.md  RECURRING-ISSUES.md  WATCHPOINTS.md
    TESTING.md  SECURITY.md  PERFORMANCE.md  VERIFIED-FIXES.md
  history/
    ACTIVITY.md                 # short run summaries (compacted)
    FINDINGS.md                 # important unresolved findings only
  runs/                         # transient run registry (gitignored)
```

Commit `INDEX.md`, `knowledge/` and `history/`, since they're useful to the team. `runs/` stays ignored.

## INDEX.md line format (parsed by `qdz.py kb`)

```
- K-007 | GOTCHA | ACTIVE | paths: src/orders/checkout.py, src/orders/** | tags: idempotency, retry | knowledge/GOTCHAS.md#k-007 | Side effects before idempotency lookup repeat on retry
```

| Field | Values |
|---|---|
| Type | `ARCHITECTURE` `CODING_PATTERN` `DEVELOPER_PREFERENCE` `GOTCHA` `RECURRING_ISSUE` `WATCHPOINT` `TESTING` `SECURITY` `PERFORMANCE` `VERIFIED_FIX` `POLICY` |
| Status | `ACTIVE` `NEEDS_VALIDATION` `OUTDATED` `SUPERSEDED` `CONFLICTED` |
| paths | comma-separated globs; `*` only for global POLICY/DEVELOPER_PREFERENCE |
| tags | comma-separated lowercase domain words |
| doc | relative path + anchor; the document must contain the id |
| summary | ≤ 120 chars |

Keep INDEX.md under `knowledge.max_index_lines` (default 150).

## Entry templates (in the knowledge documents)

### Gotcha
```markdown
### K-007 — Side effects before idempotency lookup repeat on retry
- Origin: OBSERVED_PATTERN · Confidence: HIGH · Status: ACTIVE · Verified: 2026-12-07 @ a1b2c3d
- Symptom: coupon redeemed twice when POST /orders is retried.
- Root cause (verified): redeem_coupon() ran before the idempotency lookup, outside the transaction.
- Conditions: client retries with same Idempotency-Key; any side effect placed before the lookup.
- Resolution: side effects inside save_order transaction after lookup (see K-008).
- Watch: any new side effect in create_order.
- Evidence: run qdz-20261207-1002-ab12 FUN-001; tests/test_checkout.py::test_retry_single_use
- Applies to: src/orders/checkout.py
```

### Architecture / pattern / preference
```markdown
### K-003 — Domain errors map to 422
- Origin: EXPLICIT_POLICY (CLAUDE.md) | OBSERVED_PATTERN | INFERRED_PREFERENCE
- Rule: validation errors subclass DomainError; handler maps to 422.
- Reference implementation: src/orders/gift_cards.py:12-20
- Status: ACTIVE · Verified: <date> @ <commit>
```

### Recurring issue
```markdown
### K-012 — Missing tenant filter in new report queries
- Occurrences (distinct, confirmed): 3 — runs qdz-…-01 SEC-002, qdz-…-07 SEC-001, qdz-…-11 SEC-004
- Impact: HIGH (cross-tenant data exposure)
- Test focus: every new query under src/reports/** gets a tenant-isolation check.
```

### Watchpoint
```markdown
### K-014 — Subscription changes need transactional verification
- Trigger: changes under src/billing/subscriptions/**
- Require: functional FOCUSED with rollback + idempotency cases.
- Basis: K-012, incident note docs/incidents/2026-10.md
```

### Performance baseline
```markdown
### K-020 — GET /orders?page=1 baseline
- p95 182 ms, 1.2k RPS @ 20 VUs, 3 queries/request · env: local docker, 4 vCPU, seed 10k orders · commit a1b2c3d · tool k6 0.5x
- Comparable only under the same env and dataset.
```

## history/ACTIVITY.md (one line per run; compact the oldest when over `knowledge.history_keep`)
```
- 2026-12-07 qdz-20261207-1002-ab12 | coupon checkout (CHANGE) | arch,func,sec,resp | FAIL→PASS_WITH_WARNINGS | report docs/reports/coupon.md | open: SEC-001
```

## Freshness
- When an entry's `paths` change substantially, VALIDATE that entry only, and set `NEEDS_VALIDATION` until it's checked.
- Contradicting evidence: mark the entry `CONFLICTED`, note both sources, and ask the developer if it's a policy.
- Replacement: mark the old entry `SUPERSEDED` with "→ K-0xx". Remove superseded entries from INDEX.md during CONSOLIDATE (the documents keep them).
