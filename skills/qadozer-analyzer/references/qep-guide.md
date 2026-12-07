# QEP guide: depth, routing, risk

Load only the section you need.

## A. Depth selection (per skill, independent of scope)

| Depth | Use when | Typical cost |
|---|---|---|
| SKIP | Change cannot affect this skill's concern. State why. | 0 |
| QUICK | Low risk, small diff, existing tests cover it, pattern check only | 1-8 tool calls |
| FOCUSED | Business rules, contracts, auth paths, queries, or user-visible flow changed | 8-30 tool calls |
| DEEP | Money, auth/tenancy, concurrency, data migration, incident follow-up, or contradictory evidence | bounded by budget; record why |

Escalate an assignment's depth only on evidence, such as a failing test, a suspicious trace, or a matching watchpoint. Write the reason in `reason`.

## B. Routing heuristics

| Change signal | architecture | functional | security | performance | e2e |
|---|---|---|---|---|---|
| Copy/text/CSS only | QUICK or SKIP | SKIP (NOT_REQUIRED) | SKIP | SKIP | SKIP, or QUICK visual if layout risk |
| New file / new module | QUICK | per logic | per surface | SKIP unless hot path | per UI |
| Business rule / calculation | QUICK | FOCUSED | QUICK if data exposure | SKIP | QUICK if UI |
| Endpoint / auth / permissions | QUICK | FOCUSED | FOCUSED (static) + DYNAMIC if verifiable safely | SKIP | per UI |
| Query / ORM / loop over data | QUICK | FOCUSED | QUICK (injection, tenant filter) | QUICK static → BENCHMARK if suspicious | SKIP |
| Logging / error handling | QUICK | QUICK | QUICK (sensitive data in logs) | SKIP | SKIP |
| Dependency / lockfile / CI / container | SKIP | QUICK (build/tests) | FOCUSED supply chain | SKIP | SKIP |
| UI flow / form | QUICK | per backend | QUICK (XSS/CSRF if inputs) | client perf only if heavy | FOCUSED |
| Concurrency / jobs / queues | QUICK | FOCUSED (idempotency, retries) | QUICK | QUICK | SKIP |
| AI agent / prompt / tools | QUICK | FOCUSED | FOCUSED + AI references | token cost QUICK | per UI |

The table is a starting point, not a rule. The specific change can always override it.

## C. Standard dependency patterns

```
A1 architecture  (no deps)        ─┐
A2 functional    (no deps)         ├─ wave 1 (parallel-safe if they don't share mutable data)
A3 security STATIC (no deps)       │
A4 performance STATIC (no deps)   ─┘
A5 e2e            depends_on A2 gate functional (targets)
A6 security DYNAMIC depends_on A3 gate security_safety (+ A2 functional if behavior needed)
A7 performance BENCHMARK/LOAD depends_on A2 gate functional; parallel_safe false
```

- Architecture `BLOCKING_VIOLATION` only blocks assignments whose results it would invalidate. Add an architecture gate only to those assignments.
- E2E and runtime performance measurement against the same app instance must not run at the same time. Set `parallel_safe: false`.

## D. Risk signals

Raise the risk level when any of these hold:
- money, credits or quotas
- PII, credentials or health data
- tenant isolation
- auth, session or permission changes
- transactions, locking, retries or idempotency
- external integrations or webhooks
- hot or high-traffic paths
- irreversible or bulk operations
- data migrations
- a watchpoint or recurring-issue match from `kb match`
- a component with a history of incidents

Lower the risk level when:
- the change is isolated, covered by existing tests, behind a feature flag, or limited to internal tooling
- it is a docs or copy change

## E. Testing readiness checklist

Record a **reference only** for each item:
- test frameworks and commands
- whether the app starts locally (`testing.base_url` or a documented command)
- browser tooling, which is an agent capability: check your tool list
- test accounts, as env var names only
- required services (db, cache, queue) and whether they're reachable
- existing baselines

Anything missing goes in `environment.blockers`, and the affected assignment is planned as BLOCKED-prone, never silently dropped.

## F. Minimal QEP skeleton

```json
{
  "schema_version": "1.0", "run_id": "<from new-run>", "objective": "...",
  "scope": { "type": "CHANGE", "in": [{"ref": "path/file.ext", "kind": "file"}], "out": [] },
  "acceptance_criteria": [{"id": "AC1", "text": "...", "source": "..."}],
  "oracle": {"sources": ["..."], "ambiguities": []},
  "assignments": [
    {"id": "A1", "skill": "qadozer-functional", "action": "RUN", "depth": "QUICK", "reason": "...",
     "targets": ["..."], "scope_refs": ["..."], "stop_when": ["AC1 executed"]}
  ],
  "remediation": {"mode": "REVIEW_ONLY"}
}
```
