# Test design and failure classification

## Choosing cases (fewest that discriminate)

| Technique | Use for | Minimal set |
|---|---|---|
| Equivalence partitioning | Input domains | one valid per class, one invalid per class |
| Boundary values | Ranges, limits, rounding, pagination | min, max, just outside each; zero; empty |
| Decision table | Several interacting conditions | one case per distinct rule outcome (collapse don't-cares) |
| State transition | Status fields, workflows | each allowed transition + one forbidden transition per state touched |
| Negative / error | Validation, permissions, missing data | each documented error contract |
| Idempotency | Retries, webhooks, payments, jobs | same request twice → one effect |
| Concurrency | Counters, single-use resources, inventory | two parallel requests → invariant holds |
| Transaction rollback | Multi-write operations | inject failure at step N → no partial state |
| Contract | API/schema consumers | response shape, status codes, required fields |
| Property-based | Pure functions with algebraic rules (totals, parsing, serialization round-trip) | only when a property is clear and the library exists |
| Regression | Previously broken behavior (knowledge `RECURRING_ISSUE`) | the original reproduction |

Choose the **lowest level** that can observe the behavior: unit, then integration, then contract, then E2E. E2E belongs to `qadozer-e2e`.

## Invariants (derive from the project's actual requirements)
- No partial state after a failed transaction.
- A duplicate request creates no duplicate effect.
- Totals follow the documented rounding and currency rules.
- Transitions follow the approved state machine.
- Single-use or limited resources never exceed their limit.

These are examples. Do not assert an invariant that the project doesn't define. If one seems implied but undocumented, record it as an ambiguity.

## Side-effect checklist (pick the relevant ones)
DB rows (created, updated, deleted), events published, jobs enqueued, notifications (captured, never sent for real), cache keys, external calls (mocked at the boundary, with their call arguments asserted), files written, audit logs.

## Test quality gates
- Every test asserts the behavior from the oracle, not incidental output.
- The test **fails without the fix**, or would detect the targeted defect. Where it's cheap, show this by asserting against the specific defect condition.
- Mocks only at true external boundaries. No mocking of the code under test.
- Isolated: own data, cleaned up, no ordering dependence.
- No real secrets. Accounts come from env var names or fixtures.

## Failure classification

| Class | Signal |
|---|---|
| CODE_DEFECT | Code violates a clear contract; reproducible |
| BUSINESS_LOGIC_VIOLATION | Code runs but breaks an acceptance criterion or business rule |
| REGRESSION | Previously passing behavior now fails due to the change |
| TEST_DEFECT | The test is wrong (bad assertion, bad fixture); fix the test, not the code |
| ENVIRONMENT_FAILURE | Service down, port busy, missing env var. The result is BLOCKED, not FAILED |
| DEPENDENCY_FAILURE | Third-party/library/service misbehavior outside scope |
| REQUIREMENT_AMBIGUITY | Expected behavior undefined; ask, don't guess |
| PRE_EXISTING_FAILURE | Fails independent of the change (evidence: untouched code path, or fails on base) |
| FLAKY_TEST | Non-deterministic across ≤2 reruns with no code change |

Only `CODE_DEFECT`, `BUSINESS_LOGIC_VIOLATION` and `REGRESSION` fail the verdict directly.

## Runner hints (detect, don't assume)

| Stack | Typical narrow command |
|---|---|
| pytest | `pytest path::test -q` / `-k expr` |
| PHPUnit / Pest (Laravel) | `vendor/bin/phpunit --filter Name` / `php artisan test --filter Name` |
| Jest / Vitest | `npx jest path -t "name"` / `npx vitest run path -t "name"` |
| Go | `go test ./pkg/... -run TestName -count=1` |
| JUnit (Maven/Gradle) | `mvn -q -Dtest=Class#method test` / `gradle test --tests Class.method` |
| .NET | `dotnet test --filter FullyQualifiedName~Name` |
| RSpec | `bundle exec rspec spec/x_spec.rb:42` |
