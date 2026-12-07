# Remediation playbook

## Mode matrix

| Mode | Applies code changes? | Which findings |
|---|---|---|
| REVIEW_ONLY | no | none - report only |
| SUGGEST_FIXES | no | concrete patches as suggestions |
| FIX_SELECTED | yes | only the IDs the developer named |
| SAFE_AUTO_FIX | yes | CONFIRMED/POLICY_VIOLATION, in scope, `fix_risk: LOW`, not protected, no approval category |
| FULL_REMEDIATION | yes | all CONFIRMED/POLICY_VIOLATION in scope that don't need approval |

HARDENING findings are fixed only when they are explicitly selected.

## Fix-risk rubric (assess before editing)

| fix_risk | Characteristics |
|---|---|
| LOW | local change, one function/file, no contract/schema change, covered by a test you can run |
| MEDIUM | several files in one module, behavior change behind existing contract, transaction/ordering changes |
| HIGH | data migration, auth/crypto/tenancy logic, public API change, dependency change, cross-module refactor, irreversible effects |

## Common minimal-fix patterns (adapt to project conventions)
- **Idempotency:** look up the idempotency key before any side effects, and do the side effects inside the same transaction. Rely on a unique constraint as the final guard if the project uses them.
- **Missing authorization:** use the project's existing policy, guard or middleware mechanism at the same layer as its siblings. Don't invent a new mechanism.
- **Sensitive logging:** log identifiers instead of values, and keep the log line (operators need it).
- **N+1:** use the ORM's eager loading or batching as the project already does elsewhere, and assert the query count in a test.
- **Wrong error mapping:** raise the project's domain error type.
- **Injection:** use parameter binding through the existing data layer. Allow-list identifiers that can't be bound.

## Verification ladder

| Finding type | Minimal verification |
|---|---|
| Functional | the failing test now passes, plus the closest existing suite |
| Security | the reproduction is now denied or neutralized, plus a check that legitimate access still works |
| Performance | the same benchmark or query count, before vs after, same machine |
| Architecture | re-check placement or pattern against the reference implementation |
| E2E | rerun the affected journey step |

## Rollback information
Record the files touched, the pre-fix diff path, and one sentence on how to revert (`git apply -R <diff>`, or the reverse edits). This information is what lets a fix be undone. Don't use git commands that discard work.

## When to stop
- Two attempts failed without new evidence. Report it as UNRESOLVED with the hypotheses ruled out.
- The fix needs changes outside the allowed paths or the scope. Make an approval request.
- The "fix" is really a new feature or a redesign. Hand it back as a recommendation.
