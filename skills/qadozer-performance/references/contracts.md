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
    reports/            # rendered reports (automatic and on demand)
    artifacts/, tmp/    # raw outputs (exec logs are 0600), temporary tests, result drafts
    executions.jsonl    # commands recorded by `qdz exec`: exit code, log path, sha256
    baseline.json       # git HEAD + uncommitted files at run start (for `qdz changes`)
    rollback/           # private pre-fix snapshots (0600 files, 0700 dir); never commit
```

Run directories are created `0700` and ignored by git (`runs/`). Write result drafts to `runs/<id>/tmp/`, never into the project tree.

Each assignment writes **only its own result file**, so parallel skills never conflict. Always write through `qdz.py put-result`. It validates the file, writes it atomically, records an event, and prints a quick summary plus the next runnable assignments.

| Step | Command |
|---|---|
| Route (no run) | `qdz.py route [--base ref]` writes nothing. It prints a FAST, STANDARD or FULL suggestion from the change (size, sensitive paths and constructs), the related test files and the matching knowledge entries |
| Start a run | `qdz.py new-run --objective "..."`, which prints `run_id`. Add `--scope-from-diff [--skills functional,security] [--remediation MODE --select IDS]` to also store a deterministic minimal QEP (scope = the changed files, runtime skills gated on functional readiness, only the stated authorization) |
| Store the plan | `qdz.py put-qep qep.json --run <id>` |
| Result skeleton | `qdz.py template result --skill <skill> --run <id> --assignment <id>` prints a minimal valid result (one JSON line plus the enums) to fill in |
| Store a result | `qdz.py put-result result.json --run <id>` (add `--allow-unplanned` for revalidation results not in the QEP; responder results never need it) |
| What can run now | `qdz.py schedule --run <id> [--json]` gives one line per assignment with states `READY`, `READY_PARTIAL` (allowed targets only), `WAITING`, `BLOCKED`, `DONE`, `SKIPPED` |
| Consolidate | `qdz.py consolidate --run <id> [--merge FUN-002,ARC-001]` |
| Report | `qdz.py report --run <id> --mode QUICK\|STANDARD\|DETAILED\|MACHINE_READABLE [--out docs/reports/x.md --write-mode CREATE\|UPDATE\|OVERWRITE\|APPEND\|VERSIONED]` |
| Remediation queue | `qdz.py queue --run <id> [--mode ...] [--select ids]` |
| Revalidation | `qdz.py delta --run <id> [--changed files...]` (defaults to the git diff). It lists the assignments, findings and tests to recheck, plus `revalidation{strategy: TARGETED\|FULL_SUITE\|BROADER\|NO_TESTS, reason, related_tests}`, the cheapest sufficient strategy given the related tests and the recorded full-suite duration |
| Run a test/check with recorded evidence | `qdz.py exec --run <id> -- <command> [args]` → prints `exec_id`, real exit code and log path |
| Pre-fix copy (responder) | `qdz.py snapshot --run <id> <files>`; undo with `qdz.py rollback --run <id> [--finding ID] --yes` |
| Workspace check | `qdz.py changes --run <id>`: files changed since the run started that no result declared, or that broke the remediation contract |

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
Optional: `depth`, `scope_reviewed{refs, expanded[{ref,reason}]}`, `checks[]`, `tests[]` (add `exit_code` when known; `expected_exit_code` only for an intentional negative test), `findings[]`, `measurements[]`, `evidence[]`, `readiness[]`, `blockers[]`, `skipped[]`, `scope_expansion_requests[]`, `knowledge_candidates[]`, `limitations[]`, `files_written[{path, purpose: TEST|FIXTURE|ARTIFACT|REPORT|KNOWLEDGE|APPLICATION_FIX, kept}]` (every workspace file you created or changed), and `remediation{}` (responder only).

Standalone run without a registry: use the same fields inline in your answer, or create a run if a report is wanted. The `run_id` may be any slug, and `assignment_id` defaults to the skill name.

**Anti-fabrication rules enforced by the validator:**
- `PASSED`, `FAILED` or `ERROR` tests need a `command` or `evidence`.
- Measurements need evidence.
- `CONFIRMED` and `POLICY_VIOLATION` findings need evidence.
- `CLOSED` needs `verification_status: PASSED`.
- `BLOCKED` needs blockers.
- No secret-looking values may appear anywhere.

**Checks `put-result` runs against the run (a result that fails them is rejected, exit 1):**
- **Scope.** Every path must be project-relative and resolve inside the workspace (no `..`, absolute paths or symlink escapes). With a non-`PROJECT` QEP: `IN_SCOPE` findings must sit in `scope.in` (or the assignment's targets); `DEPENDENCY`/`IMPACTED` findings in the declared dependencies, `context_refs`, or a recorded `scope_reviewed.expanded` entry with a reason; `scope_reviewed.refs` likewise. `OUT_OF_SCOPE` findings may point anywhere inside the workspace.
- **Writes.** Only the responder may declare `APPLICATION_FIX`; `REUSE_ONLY` forbids new tests.
- **Evidence.** Referenced local artifacts must exist and cited lines must exist; an `exec_id` must match a `qdz exec` record whose log is unchanged, and a test's `exit_code` must agree with it. A `PASSED` test whose latest cited execution exited non-zero is rejected unless the test declares that exit as `expected_exit_code` (an intentional negative test). `qdz exec` redacts secret-looking arguments (`--password=`, `--token <v>`, URL credentials, known token formats) before writing the record and log header.
- **Remediation.** See §4a.

These checks validate what a result *claims* and what changed on disk. They are not a sandbox, and passing them does not prove an agent behaved truthfully.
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

## 4a. Remediation authorization

- The authorized contract is `config.remediation` merged with `qep.remediation` (`mode`, `selected`, `approved`, `allowed_paths`, `protected_paths`, limits). Only the developer widens it.
- `queue --mode/--select` and a responder result's `remediation.mode` may **narrow** it (e.g. FULL → SUGGEST) but never widen it; widening is rejected.
- Each fix is re-checked at `put-result`: its findings must be `FIX` in the queue (approval items need their id in `remediation.approved`); **every** file in `fixes[].files` must be inside the scope contract and `allowed_paths`, outside `protected_paths` unless approved; attempts and cycles must be within limits; files with uncommitted developer edits at run start need a `qdz snapshot` first.
- `qdz changes` then compares the workspace with `baseline.json` and flags undeclared edits, reverted developer changes, protected paths and tracked runtime artifacts.

## 5. Evidence

`{id, type, ref, summary?, exec_id?, sha256?, collected_at?, environment?, code_version?, redacted?}`, where `type` is one of `file`, `diff`, `test_output`, `command`, `benchmark`, `plan`, `screenshot`, `browser_trace`, `network_trace`, `log_excerpt`, `monitoring`, `knowledge`, `report`, `other`.

- **Prefer `qdz exec`** for every test, check or measurement command: it runs the command, stores the redacted output privately and records the real exit code. Cite the printed `exec_id`. A command string in `tests[].command` alone is only a claim.
- Provenance is assigned at consolidation, never by the agent: `MECHANICAL` (exec record, hash matches), `PRESENT` (artifact exists, agent-reported), `MISSING`, `INVALID`, `TAMPERED`, `UNCHECKED` (URLs, knowledge ids). Reports show it per test. A run whose passes are all agent-reported can be at best `PASS_WITH_WARNINGS`. Set `evidence.policy: STRICT` in config to reject passes whose evidence can't be located.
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
   - a failed test classed `CODE_DEFECT`, `BUSINESS_LOGIC_VIOLATION` or `REGRESSION`, or a failed test with **no** `failure_class` (treated as a defect until it is classified)
   - functional readiness `FAILED`
   - architecture `BLOCKING_VIOLATION`
2. **`BLOCKED`**: nothing executed and something was blocked. **`NOT_TESTED`**: nothing executed.
3. **`PARTIAL`**: one of the following:
   - a RUN assignment did not complete
   - a test is `BLOCKED`, `NOT_RUN` or `ERROR`
   - a test `FAILED` as `TEST_DEFECT`, `ENVIRONMENT_FAILURE`, `DEPENDENCY_FAILURE`, `REQUIREMENT_AMBIGUITY` or `FLAKY_TEST` (unresolved, so verification is incomplete)
   - readiness is `PARTIALLY_PASSED` or `BLOCKED`
4. **`PASS_WITH_WARNINGS`**: open findings remain (suspected, hardening, low severity, pre-existing), a test failed as `PRE_EXISTING_FAILURE`, there is an architecture inconsistency, an oracle ambiguity exists, or a passed test has only agent-reported evidence.
5. **`PASS`**: none of the above.

## 7a. Automatic reports

`put-result` always prints a one-line summary. It also renders a reporter report into `runs/<id>/reports/` when a trigger fires (`reporting.auto_reports` in config or QEP):

| Trigger | Default | Fires when |
|---|---|---|
| `skill` | off | any result is stored |
| `batch` | on | every assignment of the current runnable wave has a result |
| `review` | on | no assignment is READY or WAITING any more; also exports to `reporting.export_path` if set |
| `remediation` | on | a responder result is stored |

Each trigger fires once, and coinciding triggers produce **one** report. No agent call is needed; invoke `qadozer-reporter` only for judgment (merges, explanations) or a custom export.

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
