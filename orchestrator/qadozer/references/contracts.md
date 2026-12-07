<!-- GENERATED from core/contracts.md by scripts/sync_shared.py - edit the source, not this copy. -->
# QADozer Shared Contracts (v1.0)

The JSON Schemas are in `scripts/schemas/` (`qep`, `result`, `config`, and `common` definitions). Validate with `qdz.py validate <qep|result|config> FILE`. Read this file when producing or consuming a contract. You do not need it for every step.

## 1. Run registry (only when more than one skill runs or a report is requested)

```
<knowledge_dir, default .qadozer>/
  .gitignore            # "runs/" (created by new-run; run state is transient)
  config.json           # optional project configuration
  INDEX.md, knowledge/, history/   # engineering memory (qadozer-docs)
  runs/<run_id>/
    qep.json            # current QEP (older revisions: qep.r<N>.json)
    results/<assignment_id>.json   # one file per assignment; reruns move the old file to results/history/
    events.jsonl        # append-only lifecycle events
    consolidated.json   # reporter input/output (previous: consolidated.prev.json)
    reports/            # rendered reports
    artifacts/, tmp/    # raw outputs, temporary tests (by convention)
```

Each assignment writes **only its own result file**, so parallel skills never conflict. Always write through `qdz.py put-result`. It validates the file, writes it atomically, records an event, and prints a quick summary plus the next runnable assignments.

| Step | Command |
|---|---|
| Start a run | `qdz.py new-run --objective "..."`, which prints `run_id` |
| Store the plan | `qdz.py put-qep qep.json --run <id>` |
| Store a result | `qdz.py put-result result.json --run <id>` (add `--allow-unplanned` for revalidation or responder results not in the QEP) |
| What can run now | `qdz.py schedule --run <id>` gives states `READY`, `READY_PARTIAL` (allowed targets only), `WAITING`, `BLOCKED`, `DONE`, `SKIPPED` |
| Consolidate | `qdz.py consolidate --run <id> [--merge FUN-002,ARC-001]` |
| Report | `qdz.py report --run <id> --mode QUICK\|STANDARD\|DETAILED\|MACHINE_READABLE [--out docs/reports/x.md --write-mode CREATE\|UPDATE\|OVERWRITE\|APPEND\|VERSIONED]` |
| Remediation queue | `qdz.py queue --run <id> [--mode ...] [--select ids]` |
| Revalidation | `qdz.py delta --run <id> [--changed files...]` (defaults to the git diff) |

## 2. QEP (QADozer Execution Plan), written by the analyzer

Required: `schema_version` ("1.0"), `run_id`, `objective`, `scope{type,in[]}`, `assignments[]`.

Each assignment has `{id, skill, action: RUN|SKIP, reason, depth, mode?, targets[], scope_refs[], context_refs[], focus[], evidence_required[], depends_on[{assignment, gate?, targets?}], parallel_safe, budget{}, safety[], stop_when[]}`.

- `depends_on` without a `gate` means "wait until it is done". With a `gate`, the scheduler checks the dependency's `readiness[]` for the given targets:
  - `functional` passes on `PASSED` or `NOT_REQUIRED`.
  - `architecture` passes on anything except `BLOCKING_VIOLATION`.
  - `security_safety` passes only on `SAFE`.
- A dependency on an assignment that was `SKIP`ped counts as satisfied.
- `PROJECT` scope requires `scope.authorized_by`, which quotes the explicit developer request.
- References are strings, not copied content: `path`, `path:10-40`, `path#symbol`, `METHOD /route`, a glob, or a journey name.

## 3. Unified skill result, written by every skill

Required: `schema_version`, `run_id`, `skill`, `assignment_id`, `status`, `summary` (at most 1200 chars).
Optional: `depth`, `scope_reviewed{refs, expanded[{ref,reason}]}`, `checks[]`, `tests[]`, `findings[]`, `measurements[]`, `evidence[]`, `readiness[]`, `blockers[]`, `skipped[]`, `scope_expansion_requests[]`, `knowledge_candidates[]`, `limitations[]`, and `remediation{}` (responder only).

Standalone run without a registry: use the same fields inline in your answer, or create a run if a report is wanted. The `run_id` may be any slug, and `assignment_id` defaults to the skill name.

**Anti-fabrication rules enforced by the validator:**
- `PASSED`, `FAILED` or `ERROR` tests need a `command` or `evidence`.
- Measurements need evidence.
- `CONFIRMED` and `POLICY_VIOLATION` findings need evidence.
- `CLOSED` needs `verification_status: PASSED`.
- `BLOCKED` needs blockers.
- No secret-looking values may appear anywhere.

## 4. Finding

```json
{ "id": "SEC-001", "source_skills": ["qadozer-security"], "category": "sensitive-data-logging",
  "title": "...", "severity": "MEDIUM", "confidence": "HIGH", "status": "POLICY_VIOLATION",
  "scope_relation": "IN_SCOPE", "location": {"file": "src/a.py", "lines": "52", "symbol": "fn"},
  "expected": "...", "actual": "...", "impact": "...", "evidence": ["E1"],
  "root_cause": {"summary": "...", "verified": true}, "recommendation": "...",
  "verification_method": "...", "fix_risk": "LOW", "fingerprint": "category|file|symbol|slug",
  "cwe": "CWE-532", "policy": "docs/SECURITY.md#logging", "pre_existing": false, "related": [] }
```

- **ID prefixes** by source: `ARC`, `FUN`, `SEC`, `PRF`, `E2E`, `RSP`. IDs stay stable within a run. A rerun that reports the same issue reuses its ID.
- **Severity** (`CRITICAL` `HIGH` `MEDIUM` `LOW` `INFO`) reflects the actual impact in this project. A defense-in-depth gap without demonstrated impact is `HARDENING`, not a vulnerability.
- **Confidence** (`HIGH` `MEDIUM` `LOW`) reflects how strong the evidence is.
- **Status**:
  - `CONFIRMED`: reproduced, or a complete source-to-sink trace exists.
  - `SUSPECTED`: plausible, with one or more unresolved facts. Name them.
  - `POLICY_VIOLATION`: breaks an explicit project policy.
  - `HARDENING`: optional improvement.
  - `FALSE_POSITIVE`: disproved.
  - `NOT_VERIFIED`: could not be checked.
- **Remediation lifecycle**: `DETECTED` → `VALIDATED` → `AUTHORIZED` → `FIX_APPLIED` → `VERIFYING` → `CLOSED`. Side states are `DEFERRED`, `DISMISSED`, `BLOCKED`, `FIX_FAILED` and `UNRESOLVED`. Only the responder sets `FIX_APPLIED`, `VERIFYING`, `CLOSED` and `FIX_FAILED`, and consolidation derives them from its `fixes[].verification`.
- **Fingerprints**: set `fingerprint` only when you can name the equivalence key. Equal fingerprints are merged at consolidation, keeping every original ID (`merged_from`), source skill, evidence item and distinct impact. Same-location findings without a fingerprint are listed as `possible_duplicates` for the reporter to judge. They are never auto-merged.

## 5. Evidence

`{id, type, ref, summary?, collected_at?, environment?, code_version?, redacted?}`, where `type` is one of `file`, `diff`, `test_output`, `command`, `benchmark`, `plan`, `screenshot`, `browser_trace`, `network_trace`, `log_excerpt`, `monitoring`, `knowledge`, `report`, `other`.

- Put large outputs in `runs/<id>/artifacts/` and reference them. Put a one-line `summary` in the result (e.g. "12 passed in 0.41s").
- Redact before storing anything: `qdz.py redact file > artifacts/x.txt`.
- Never truncate evidence in a way that changes its meaning.

## 6. Readiness gates

| Gate | Producer | Statuses |
|---|---|---|
| `functional` | functional | `PASSED` `PARTIALLY_PASSED` `FAILED` `BLOCKED` `NOT_REQUIRED` |
| `architecture` | architecture | `COMPATIBLE` `MINOR_INCONSISTENCY` `SIGNIFICANT_VIOLATION` `BLOCKING_VIOLATION` `NOT_VERIFIED` |
| `security_safety` | security | `SAFE` `UNSAFE` |

Report readiness per `target` (operation, endpoint or journey) where it matters. A dependent assignment then runs for the targets that passed (`READY_PARTIAL`) and stays blocked only for the ones that failed.

## 7. Verdict (computed by `consolidate`)

1. **`FAIL`**: any of the following:
   - an open in-scope, non-pre-existing `CONFIRMED` or `POLICY_VIOLATION` finding with severity at or above `fail_on_severity` (default `MEDIUM`)
   - a failed test classed `CODE_DEFECT`, `BUSINESS_LOGIC_VIOLATION` or `REGRESSION`
   - functional readiness `FAILED`
   - architecture `BLOCKING_VIOLATION`
2. **`BLOCKED`**: nothing executed and something was blocked. **`NOT_TESTED`**: nothing executed.
3. **`PARTIAL`**: one of the following:
   - a RUN assignment did not complete
   - a test is `BLOCKED`, `NOT_RUN` or `ERROR`
   - readiness is `PARTIALLY_PASSED` or `BLOCKED`
4. **`PASS_WITH_WARNINGS`**: open findings remain (suspected, hardening, low severity, pre-existing), there is an architecture inconsistency, or an oracle ambiguity exists.
5. **`PASS`**: none of the above.

## 8. Hand-off packet (orchestrator → skill or subagent)

```
QADozer hand-off | run: <run_id> | assignment: <id> | skill: <skill> | depth: <depth>
Objective: <one line>
Scope (contract): <refs>; out of scope: <refs>
Targets/focus: <...>
Policies: <EXPLICIT_POLICY lines only, or refs>
Context refs: <file:line, symbols, knowledge ids, prior evidence ids>
Permissions/safety: <test persistence, network, browser, production=false ...>
Budget/stop when: <...>
Return: write result via `qdz.py put-result` (or inline result JSON) - no full transcripts.
```
