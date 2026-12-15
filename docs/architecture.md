# QADozer architecture

This document describes how the pieces fit and why they are built this way. The binding rules are in [`core/protocol.md`](../core/protocol.md). The data contracts are in [`core/contracts.md`](../core/contracts.md) and [`schemas/`](../schemas/).

## 1. Components

| Layer | Implementation | Notes |
|---|---|---|
| Core protocol | `core/protocol.md` | Ten binding rules plus the status vocabulary. Vendored into every skill as `references/protocol.md`. |
| Contracts | `core/contracts.md`, `schemas/*.schema.json` | One versioned schema family: QEP, unified result, finding, evidence, config. |
| Mechanical helper | `core/qdz.py` (stdlib Python) | Registry, validation, scheduling, consolidation, verdicts, reports, export safety, redaction, queue, delta, knowledge lookup, tool detection. Vendored as `scripts/qdz.py`. |
| Specialized skills | `skills/qadozer-*/SKILL.md` (9) | Portable Agent Skills. Each is independently invocable and self-contained. |
| Workflow entry | `orchestrator/qadozer/SKILL.md` (+ `references/workflow.md`) | Routes each request to a FAST, STANDARD or FULL path and dispatches to the skills; never duplicates their logic. |
| Claude Code packaging | `.claude-plugin/plugin.json`, `marketplace.json` | The repository root is both a plugin and a single-plugin marketplace. |
| Installer | `scripts/install.sh` | Copies skills into any Agent Skills directory and protects existing skills. |

**Single source of truth.** Shared files are edited only in `core/` and `schemas/`. `scripts/sync_shared.py` copies them into each skill, and `--check` fails CI when a copy goes stale. A skill copied on its own to any agent still has its protocol, contracts, schemas and helper. Nothing references `../`.

## 2. Overall flow

```mermaid
flowchart TD
    Dev([Developer request]) --> Orc{qadozer entry skill<br/>qdz route: FAST / STANDARD / FULL}
    Orc -->|FAST: small, low-risk, review only| Fast[Inline review<br/>diff + related tests, no run]
    Orc -->|STANDARD| Std[Relevant skills only<br/>minimal QEP from the diff when a run is needed]
    Std --> REG
    Orc -->|FULL| KB[qadozer-docs READ<br/>kb match]
    KB --> AN[qadozer-analyzer<br/>scope contract + draft QEP]
    AN --> RK[qadozer-risk-assessment<br/>risk per category → checks, depth, gates]
    RK --> REG[(Run registry<br/>.qadozer/runs/id)]
    REG --> SCH[qdz schedule<br/>gates + dependencies]
    SCH --> W1[Wave 1: architecture QUICK · functional · static security · static performance]
    W1 --> REG
    SCH --> W2[Gated: dynamic security · runtime performance · E2E]
    W2 --> REG
    REG --> REP[qadozer-reporter<br/>consolidate · verdict · report · export]
    REP -->|authorized| RSP[qadozer-responder<br/>minimal fix + immediate verification]
    RSP --> DEL[qdz delta → analyzer delta → selective reruns]
    DEL --> REG
    REP --> CAP[qadozer-docs CAPTURE]
    CAP --> KB
```

## 2a. Execution paths (1.2.0)

The orchestrator picks one of three orchestration paths before doing any work. Paths are independent of the verification depths (`QUICK`, `FOCUSED`, `DEEP`), which still apply per skill and area.

| Path | Chosen when | What runs | What is skipped |
|---|---|---|---|
| FAST | `qdz route` says FAST (default: at most 3 files and 80 changed lines, no sensitive paths or constructs) and the request is a review with no fix, report, export, knowledge capture, "deep" or "full" | the orchestrator reviews the diff inline against the binding protocol essentials and runs the related tests `route` listed | run registry, QEP, subagents, report files, reference reads |
| STANDARD | a larger or security-sensitive change, one named concern, or a small change plus a fix, report or knowledge request | only the relevant skills, inline and gated (functional before runtime checks); a run with a deterministic minimal QEP (`new-run --scope-from-diff --skills …`) only when a fix, two or more results, or a report needs one | analyzer (unless scope or risk is unclear), subagents |
| FULL | `route` says FULL (default: 15 files or 800 lines, or a sensitive multi-file change), a full or deep audit, or several gated runtime concerns | the 1.1.0 workflow: analyzer QEP, schedule, gates, parallel subagents, consolidated reporting, remediation with delta revalidation, knowledge capture | nothing |

`qdz route` is deterministic and writes nothing. The request can only raise the path, and evidence can raise it during the work; nothing lowers it to skip a required check. **Any application-code fix uses a run and the responder's guarded procedure on every path**, so the baseline, snapshots, authorization checks and `qdz changes` always apply.

**Cost-aware revalidation.** `qdz delta` reports the related test files (a reverse-import closure over the changed files) and suggests one of the following strategies, with a reason. The responder records the choice in `remediation.revalidation`.

| Strategy | When |
|---|---|
| `TARGETED` | the related tests are a minority of the suite |
| `FULL_SUITE` | the suite is small (at most 5 test files) or ran in at most 10 s; or no test maps to the change; or most tests exercise it |
| `BROADER` | security-sensitive fixes: targeted tests first, then the full suite |
| `NO_TESTS` | there are no tests; reproduce the issue and report the gap |

## 2b. Risk assessment stage (1.3.0)

`qadozer-risk-assessment` sits between the analyzer and the QEP's assignments: `analysis (what changed)` → `risk (what matters)` → `QEP (what must be tested)`.

1. `qdz risk seed` derives a diff-only first assessment (paths, constructs, size, `risk.*` config rules). The skill refines it with the analyzer's dependencies, impact and suspected issues, citing evidence.
2. `qdz risk plan` computes the overall level (maximum of categories; evidence gaps raise, never lower) and the required path (LOW → FAST, MEDIUM → STANDARD, HIGH/CRITICAL → FULL). It then merges category-driven assignments into the QEP: skill, mode, depth (from the category's own level), `scope_refs`, `focus` scenarios, dependencies, `parallel_safe`, and `SKIP` entries with reasons. Check table: [risk-model.md](../skills/qadozer-risk-assessment/references/risk-model.md).
3. Mandatory gates (HIGH+ security: static security at FOCUSED+; HIGH+ data: functional at FOCUSED+ and static security) are stored in `qep.risk.gates` and enforced by `validate qep` and `put-qep`. A selected path below the required one is escalated and reported. A gate whose skill is disabled is reported as a conflict.
4. `qdz risk reassess` takes only the changed categories, merges them into the stored assessment, adds new checks, deepens and re-queues invalidated ones (old results move to history) and keeps the rest. Planned checks and gates are never removed.

`qdz route` prints a `risk seed` line but keeps its own path decision, so existing invocations behave as before. Runs without a risk assessment are unaffected.

## 2c. Deterministic enforcement (1.3.2)

Principle: **the LLM executes intelligently; the engine enforces deterministically.** Prompt wording failed to make agents follow a mandatory FULL path (1.3.1: 12 of 12 live runs stayed inline), so the decision moved into `qdz.py`.

| Piece | What it does |
|---|---|
| `route` | Returns `requested_path` (from the size of the change) and the authoritative `effective_path` (`path`), raised to FULL when the diff-only risk seed is HIGH or CRITICAL (MEDIUM stays advisory). Then it **initializes the run**: `risk.json` (the seed, `source: seed`), a seed QEP with the mandatory gates already planned, `enforcement.json` (scope hashes, mandatory gates). Idempotent; `--dry-run` writes nothing. |
| Seed precision | A path match alone is weak: generic names (`util.py`, `common/`) need a changed signature or rewritten logic to reach HIGH; a message-only edit is not logic; business-logic paths reach HIGH only with data writes or a large rewrite; string-built SQL is flagged as a security construct; queries count as performance risk only in loops. Paths from `risk.sensitive_paths`/`risk.rules` stay mandatory (HIGH) without diff evidence. |
| Completion gate (`qdz gate`, and inside `consolidate`) | A PASS or PASS_WITH_WARNINGS needs: a real risk assessment (`risk.json` source other than `seed`), a QEP, every mandatory gate executed at its minimum depth with its readiness recorded, every planned check done, and results matching the current files. Otherwise the verdict becomes `INCOMPLETE` (or `BLOCKED` when a gate cannot run). A `FAIL` verdict stands when the mandatory stages ran: finding a defect is a complete result. Exit code 3 when not complete. |
| Stop hook (`qdz hook stop`, Claude Code only) | Registered by the plugin (`hooks/hooks.json`) or by `install.sh --agent claude --project`. When QADozer is engaged it re-derives the route, initializes a missing run, and blocks the stop with the remaining stages until the gate is COMPLETE. It gives up after `enforcement.max_stop_blocks` (default 3) reminders, marks the run `abandoned`, and warns that it is not a valid PASS. |

What is deterministic: the effective path, the run and its mandatory gates, and what a verdict may claim. What stays with the LLM: the risk refinement, the checks themselves and their findings. The hook adds no LLM call; the gate reads stored state only.

## 3. Dependency-aware execution

Each QEP assignment can declare `depends_on: [{assignment, gate?, targets?}]`. `qdz.py schedule` evaluates every assignment to one of these states:

| State | Meaning |
|---|---|
| `READY` | All dependencies are satisfied. |
| `READY_PARTIAL` | The gate passed for only some targets. The assignment runs for `allowed_targets` only. |
| `WAITING` | A dependency has not produced a result yet. |
| `BLOCKED` | A dependency is blocked or failed, or its gate status doesn't pass. The reason is recorded. |
| `DONE` / `SKIPPED` / `FAILED` | Terminal. |

Gate pass sets:

| Gate | Passes on |
|---|---|
| `functional` | `PASSED`, `NOT_REQUIRED` |
| `architecture` | every status except `BLOCKING_VIOLATION` |
| `security_safety` | `SAFE` |

A skipped dependency counts as satisfied. A dependency that reports no readiness for the required gate blocks its dependents, which prevents silent passes.

```mermaid
flowchart LR
    A1[architecture QUICK] --> R[(report)]
    A2[functional] -->|gate functional per target| A5[e2e]
    A2 -->|gate functional| A7[performance BENCHMARK<br/>parallel_safe: false]
    A3[security STATIC] -->|gate security_safety| A6[security DYNAMIC]
    A2 -->|gate functional| A6
    A3 --> R
    A5 --> R
    A6 --> R
    A7 --> R
```

The ordering rules are: correctness before optimization, security throughout, and parallelism where activities are independent. Architecture and static reviews never wait on functional results. Runtime measurements and E2E do wait on them. A `BLOCKING_VIOLATION` or `UNSAFE` gate stops only the assignments that declared that gate, never the whole run.

**Parallelism.**
- In Claude Code, the orchestrator may dispatch `parallel_safe` READY assignments to subagents, passing only a compact hand-off packet (contracts §8).
- Each assignment writes only `results/<assignment>.json`, using an atomic write, and events are appended with `O_APPEND`. Parallel writers therefore never touch the same file.
- On agents without subagents, the same plan runs sequentially.

## 4. Context flow

```mermaid
flowchart LR
    Repo[(Repository)] -->|diff stat + targeted hunks| AN[Analyzer]
    KB[(INDEX.md)] -->|kb match: matched lines only| AN
    AN -->|refs: file lines, symbols, routes| QEP[QEP]
    QEP -->|hand-off packet per assignment| S[Skill]
    S -->|reads only referenced ranges + its own references/*.md section| S
    S -->|result JSON: summaries + evidence refs| REG[(Registry)]
    REG -->|structured results only| REP[Reporter]
```

- The QEP carries **references**, never copied source. Large outputs live in `runs/<id>/artifacts/`, and results carry one-line summaries plus paths.
- SKILL.md files are operational and short (60–90 lines, roughly 1.0k–1.8k tokens each; estimated as characters ÷ 4). Detailed guidance sits in each skill's `references/` and is loaded by section. The orchestrator's STANDARD and FULL procedures live in `references/workflow.md` and are not loaded on the FAST path.
- Every skill reads `protocol.md` once per conversation. The vendored copies are identical, so a second skill doesn't reload it.
- Results are written from `qdz template result`, a valid skeleton, instead of from a reading of the contracts.
- The reporter never re-reads code. The responder reuses verified root causes. Delta analysis re-plans only what changed.
- A skill can escalate its context when evidence is insufficient, but it must record why. Scope expansion beyond the contract goes back to the developer as a `scope_expansion_request`.

## 5. Results flow and automatic reporting

There is no native "skill completed" lifecycle hook in Claude Code. The available hook events are tool, session, subagent and prompt events. QADozer therefore performs orchestration-level dispatch:

| Lifecycle event | Mechanism |
|---|---|
| Run started | `qdz new-run` records `run_started` |
| Analysis completed | `qdz put-qep` records `analysis_completed` and prints the first runnable wave |
| Skill completed / finding recorded | `qdz put-result` validates scope, evidence and authorization, records `skill_completed`, and prints the **automatic one-line summary** plus the next runnable assignments |
| Batch completed / review completed / remediation stored | `put-result` renders one reporter report per triggering result (`auto_report` event; contracts §7a), and exports it at review completion when `export_path` is set |
| Review completed | reporter `consolidate` records `consolidated` (with revision and verdict) |
| Fix applied / verification completed | responder result `remediation.fixes[].verification`, applied at consolidation |
| Run completed | final report (`report_exported` if exported) and knowledge capture |

Automatic reports are rendered by the helper, not by a new agent invocation, so they cost no tokens. Each trigger fires once, and coinciding triggers (for example the last batch together with review completion) produce a single report. The `qadozer-reporter` skill is invoked only for judgment, such as merging duplicates, explaining a verdict, or an export requested in conversation.

Each event is emitted exactly once by the command that causes it. The reporter never triggers skills, and the orchestrator bounds remediation cycles. Together these rule out recursion or repeated reporting loops. No plugin hooks are shipped, because adding them would cost tokens on every tool call without improving correctness.

## 6. Findings, verdicts and remediation

- **Statuses are kept separate.** Execution status, test status, finding status, remediation status and report verdict are separate fields with separate vocabularies (protocol §Status vocabulary).
- **Merging.** Consolidation merges findings only when their fingerprints are equal, or on an explicit reporter judgment (`--merge`, persisted in `merges.json`). Same-location findings are listed as `possible_duplicates` and never auto-merged.
- **Verdict.** Verdicts are computed deterministically and apply to the scope only (contracts §7).
- **Remediation lifecycle.** `DETECTED → VALIDATED → AUTHORIZED → FIX_APPLIED → VERIFYING → CLOSED`. `CLOSED` requires `verification_status: PASSED` with evidence. The validator rejects `FIX_*` or `CLOSED` statuses set by any skill other than the responder.
- **Queue.** `qdz queue` assigns `FIX`, `NEEDS_APPROVAL`, `SUGGEST`, `VALIDATE_FIRST`, `REPORT_ONLY` or `EXHAUSTED` according to the mode, scope relation, protected and allowed paths, approval categories, fix risk, attempts per finding and cycles per workflow.

```mermaid
sequenceDiagram
    participant R as Reporter
    participant Q as qdz queue
    participant S as Responder
    participant D as qdz delta / Analyzer
    participant K as Skills (rerun)
    R->>Q: consolidated findings + mode
    Q-->>S: FIX / NEEDS_APPROVAL / SUGGEST items
    S->>S: root cause → minimal fix → immediate verification
    S->>R: result (fixes, evidence, rollback)
    S->>D: changed files
    D-->>K: only affected assignments/tests/findings
    K->>R: rerun results (same assignment ids)
    R->>R: consolidate → changes since last report
    Note over S,K: ≤ max_attempts per finding, ≤ max_cycles per workflow
```

## 6a. Enforcement boundary

QADozer is not a sandbox. The agent's own permission system and any OS sandbox decide what an agent *can* do. QADozer decides what a result may *claim*, and it detects what changed on disk:

| Layer | Mechanism | Guarantees | Does not guarantee |
|---|---|---|---|
| Result validation (`put-result`) | Schema, semantic rules, scope paths, evidence provenance, remediation authorization | Rejected claims never enter the registry or a verdict | That an accepted claim is true. Agent-reported evidence is labeled as such. |
| Execution records (`qdz exec`) | Exit code, private log, sha256 | The command ran with that exit code, and the log has not been edited since | That the command tested the right thing |
| Workspace baseline (`qdz changes`) | git status hashes at run start compared with now | Undeclared or unauthorized file changes are reported | Prevention. A change is detected after the fact, and changes outside git's view (ignored files, other directories) are not seen. |
| Completion gate (`qdz gate`, Stop hook) | Stored risk, QEP, gates, results and file hashes compared with the current workspace | A PASS cannot be reported through `consolidate`/`gate` while a mandatory stage is missing or stale; on Claude Code the hook also stops the agent from ending its turn | Prevention on other agents, or when the agent never runs `route` and the session has no hook. The agent can still *write* "PASS" in prose; only the hook (Claude Code) stops it from ending the turn. |
| Rollback (`qdz snapshot` / `rollback`) | Private pre-fix copies, with a check of the post-fix hash | A fix can be undone without clobbering later edits | Recovery of files the agent changed without a snapshot. Use git for tracked, clean files. |

## 7. Knowledge feedback loop

```mermaid
flowchart LR
    RUN[Run results<br/>knowledge_candidates] --> F{Value filter:<br/>reusable · verified · non-obvious · durable}
    F -->|no| X[discard]
    F -->|yes| M{Existing entry?<br/>kb match}
    M -->|yes| U[Update entry · add evidence · count distinct occurrence]
    M -->|no| N[New K-id · lazy document creation · INDEX line]
    U --> L[kb lint: ids, links, size, secrets]
    N --> L
    L --> IDX[(INDEX.md)]
    IDX -->|next task: path/tag match only| AN[Analyzer]
```

- Knowledge improves test selection, but it never widens scope by itself.
- Entries carry their provenance (origin, evidence, date, commit) and a freshness status: `ACTIVE`, `NEEDS_VALIDATION`, `OUTDATED`, `SUPERSEDED` or `CONFLICTED`.
- VALIDATE re-checks only the entries whose paths intersect the current change.

## 8. Design decisions

| Decision | Reason |
|---|---|
| Portable frontmatter only (`name`, `description`, `compatibility`, `metadata`) | Claude Code-only keys are hard errors on other Agent Skills surfaces (claude.ai uploads, the Skills API). Safety comes from the protocol and the validator instead of `disable-model-invocation`. |
| Vendored shared files instead of `../core` links | Skills must work when installed individually or copied to other agents. |
| Stdlib Python helper | Runs anywhere Python 3.8+ exists, with no dependency installation. Deterministic work is cheaper and more reliable in a script than in model reasoning. |
| JSON for contracts, Markdown for knowledge and reports | JSON is machine-validated. Markdown is read by humans and selectively by agents. |
| No hooks, no agents directory, no server | Hooks have no skill-level lifecycle events. Subagents are created on demand by the orchestrator with compact prompts. Nothing runs persistently. |
| Run registry inside `.qadozer/runs/` (gitignored) | It is transient state, created only for multi-skill or reported work. Knowledge sits next to it and is meant to be committed. |
