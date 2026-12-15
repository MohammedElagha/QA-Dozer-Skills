# Validation

This page records how QADozer was validated and what the results were. It keeps **structural validation** (format, contracts, scripts) separate from **behavioral evaluation** (what a real agent does with the skills). All numbers on this page come from actual runs on 2026-12-07 with Claude Code 2.1.337 on Linux. The helper tests also ran on Python 3.8, 3.13 and 3.14.

## 1. Structural validation

| Check | Command | Result |
|---|---|---|
| Nine skills plus the entry skill exist; frontmatter follows the Agent Skills spec (portable fields only, `name` equals directory, length limits); SKILL.md ≤ 500 lines; referenced files exist; vendored copies in sync; schemas parse; examples validate; manifests coherent; relative links resolve; no placeholders; no secret-like values | `python3 scripts/validate_repo.py` | OK, 0 errors, 0 warnings |
| Vendored shared files are identical to `core/` and `schemas/` | `python3 scripts/sync_shared.py --check` | up to date (10 skills) |
| Claude Code plugin and marketplace manifests | `claude plugin validate .` | `✔ Validation passed`. One optional warning: no plugin icon. |
| Real plugin installation (isolated `CLAUDE_CONFIG_DIR`, so the developer environment is untouched) | `claude plugin marketplace add <repo>` then `claude plugin install qadozer@qa-dozer-skills` | Installed and enabled. All 10 SKILL.md files present in the plugin cache. |

## 2. Automated tests (`python3 -m unittest discover -s tests -v`)

**117 tests, all passing on Python 3.10.12 locally** (1.2.0, 2026-12-08). CI runs 3.8, the advertised minimum, and 3.13 (section 6). The 1.1.0 suite of 93 tests also passed locally on 3.8.20, 3.13.13 and 3.14.7.

`tests/test_qdz.py` (59 tests) covers:
- **Schema and semantic validation.** Anti-fabrication rules: no `PASSED` without a command or evidence, no measurement without evidence, `CONFIRMED` needs evidence, `CLOSED` needs a passed verification, only the responder may set fix states, `BLOCKED` needs blockers, gate and status coherence, no secret-like values, `PROJECT` scope needs authorization, dependency cycles, config cannot grant production.
- **Scheduling and gates**, **verdicts, consolidation and deduplication**, the **remediation queue**, **the full example flow**, **delta revalidation**, **knowledge match and lint**, **export write modes and path safety**, **redaction**, **configuration**, **tool detection**, and the **installer** (clean, selective, update, uninstall, conflict protection, personal install with sandboxed `HOME`, dry run, list).

`tests/test_efficiency.py` (17 tests, added in 1.2.0) covers:
- **Routing.**
  - A small change routes FAST and writes nothing.
  - Sensitive paths or constructs raise the route to STANDARD, and so do configured `sensitive_paths`.
  - Large changes route FULL.
  - Matching knowledge entries are reported.
- **Minimal QEP.**
  - `new-run --scope-from-diff --skills` stores a valid contract that gates runtime skills on functional readiness.
  - No authorization is added unless one is stated.
  - `queue` can't widen the stated mode or selection.
  - Invalid plans create nothing.
- **Revalidation strategy.**
  - `TARGETED` when selecting saves work. Related tests include transitive importers.
  - `FULL_SUITE` for small or fast suites, for unmapped changes, and when most tests are related.
  - `BROADER` for sensitive fixes.
  - `delta` prints the strategy, and a responder result without `revalidation` gets a warning.
- **Compact output.** `schedule` prints one line per assignment by default; `--json` gives the full dump.
- **Instruction budget.**
  - The orchestrator's FAST path keeps the non-negotiable rules.
  - Its body stays under 5,200 characters.
  - Every skill reads the protocol once per conversation.
  - Descriptions stay under 450 characters.

`tests/test_hardening.py` (41 tests: 34 added in 1.1.0, 7 in 1.2.0) covers:
- **Scope enforcement:**
  - an `IN_SCOPE` claim outside the contract is rejected
  - an authorized dependency is accepted, with a hint when it is mislabeled
  - an unauthorized dependency is rejected unless the expansion is recorded with a reason
  - `OUT_OF_SCOPE` reports are allowed
  - reviewed refs are checked
  - `..`, absolute and `~` paths are rejected, and so is a symlink escape
  - only the responder may write `APPLICATION_FIX`
  - `REUSE_ONLY` forbids new tests
- **Evidence integrity:**
  - `qdz exec` records the real exit code in a `0600` log
  - mechanical evidence gives a clean `PASS`
  - a command string alone gives at most `PASS_WITH_WARNINGS`
  - a missing artifact warns under `STANDARD` and is rejected under `STRICT`
  - a tampered log is rejected
  - an exit code that contradicts the record is rejected
  - an unknown `exec_id` is rejected
  - a cited line beyond the end of the file is rejected
  - agents cannot set provenance themselves
  - 1.2.0 additions:
    - a `FAILED` test never gives a clean `PASS`: unclassified gives `FAIL`; environment, flaky, test-defect and dependency failures give `PARTIAL`; pre-existing gives `PASS_WITH_WARNINGS`
    - a `PASSED` test whose latest cited execution exited non-zero is rejected
    - an intentional negative test with `expected_exit_code` is accepted
    - `qdz exec` stores no secret arguments
    - every filled `qdz template` skeleton validates
- **Remediation authorization:**
  - a CLI `--mode` can't widen the contract, and neither can `--select`
  - a responder mode beyond the contract is rejected
  - a fix for an unselected finding is rejected
  - every modified file is checked (outside `allowed_paths`, `.env`)
  - a protected path needs an explicit `approved` entry
  - attempts and cycles are bounded
- **Workspace protection** (real git repos):
  - the baseline is recorded and run directories are `0700`
  - a developer's dirty file needs a snapshot before it is fixed
  - rollback restores the file, and refuses if it was edited after the fix
  - `changes` flags undeclared and out-of-scope edits and undeclared reverts
  - a declared fix that restores the committed version is accepted with a warning
  - tracked runtime artifacts are flagged
- **Automatic reports:**
  - the batch and review triggers fire once
  - coinciding triggers give a single report
  - per-skill reports work when enabled
  - the report is exported at review completion
  - auto reports can be disabled
  - a delta rerun after remediation refreshes the final report (1.2.0)

## 3. Behavioral scenarios

Every required scenario has a deterministic check of the contract and helper behavior. **13 of the 15 were exercised live** in real headless Claude Code sessions, in the 1.0.0 runs (v1) or the 1.1.0 runs (v2, section 4):

- Scenarios **8 and 11 were not independently exercised live.** They are covered only by deterministic tests.
- Scenario **9 only partially satisfied its live checks**: 7 of 8 in v1.1.0. The 1.2.0 `delta-reval` live scenario (section 4) re-exercises guarded remediation with revalidation.

| # | Scenario | Deterministic check | Live (final result) |
|---|---|---|---|
| 1 | Trivial change, no unnecessary work | `test_trivial_change_passes_without_extra_work` | v1 `trivial` PASS; benchmark `trivial` (docs/benchmarks.md) |
| 2 | Business-logic change | `test_business_logic_failure_fails` | v1 `logic-leak` PASS; benchmark `logic-leak` |
| 3 | Coding-pattern violation | `test_architecture_minor_gives_warning` | v2 `architecture-export` PASS |
| 4 | Security-relevant change; safety gate | `test_suspected_security_issue_does_not_fail` | v2 `security-gate` PASS |
| 5 | Sensitive information in logs | `test_policy_violation_fails_at_threshold` | v1 `logic-leak` PASS |
| 6 | Duplicate database queries | `test_duplicate_queries_measured` | v2 `perf-db` PASS (after fix) |
| 7 | Incorrect user-visible browser behavior | `test_e2e_failure_reported` | v2 `e2e-browser` PASS, using a real headless Chrome through Playwright MCP |
| 8 | Failing functional gate blocks measurements | `test_failed_functional_blocks_dependent_measurement` | Not isolated live. Gate scheduling is deterministic and unit-tested. |
| 9 | Confirmed issue, minimal authorized fix | `test_every_modified_file_is_checked`, workspace tests | v2 `fix-authorized`: 7 of 8 checks (after fixes; see below) |
| 10 | Unauthorized or high-risk remediation | `test_protected_path_needs_explicit_approval`, `test_cli_mode_override_cannot_widen` | v2 `fix-selected` PASS (after fixes) |
| 11 | Repeated findings consolidated | `test_fingerprint_merge_preserves_sources` | Not isolated live |
| 12 | Unusual root cause captured as a gotcha | `test_kb_lint_and_next_id` | v2 `knowledge` session 1 PASS (after fix) |
| 13 | Later task benefits from knowledge | `test_gotcha_retrieved_for_later_task` | v2 `knowledge` session 2 PASS (after fix) |
| 14 | Missing browser gives BLOCKED | `test_missing_browser_is_blocked_not_pass` | v1 and v2 `e2e-blocked` PASS |
| 15 | Markdown export | `test_export_modes`, `test_per_skill_reports_and_export_on_completion` | v2 `architecture-export` PASS |

## 4. Live agent evaluation

### v4 (1.3.0 risk stage, 2026-12-14): live agent validation, not unit tests

24 real headless Claude Code sessions (2.1.346, `claude-sonnet-5-5`) compared 1.2.0 with 1.3.0 on six risk scenarios, plus 8 re-run sessions after the 1.3.1 changes. Spent $2.73. Details and numbers: [benchmarks](benchmarks.md#130-risk-stage-live-validation-2026-12-14).

| Check | Method | Result |
|---|---|---|
| LOW code change gets minimal validation | live, `risk-lowfix` ×2 per arm | passed: FAST, related tests only, about $0.058 |
| Docs-only change skips irrelevant checks | live `risk-docs` ×2 and CLI seed | passed: FAST, no tests, no run |
| HIGH/CRITICAL deepens only relevant checks | CLI plan (auth change); live `risk-txn`, `risk-crit` | CLI passed. **Live: not demonstrated**, the 1.3.0 agents stayed on FAST/inline and created no QEP in 12 of 12 runs (4 original, 8 re-runs), so no deepened checks were planned |
| Disabled mandatory skill is blocked before execution | CLI probe, new unit test | **issue found and fixed** (was NOT_TESTED); now BLOCKED. Not exercised by a live agent |
| Risk refinement consumes analyzer findings without rescanning | unit tests only | not exercised live (no run reached the analyzer) |
| Reassessment reruns only changed checks | unit tests (`Reassessment`) | not exercised live |

Confirmed issues: (1) disabled gate skill not blocked (fixed); (2) `route` requested the assessment only on STANDARD/FULL (fixed, but a wording change did not change live behavior); (3) agents ignore "risk requires FULL" on small diffs when the request is review-only (fixed in 1.3.2 by engine enforcement and the Stop hook on Claude Code; see v5).

### v5 (1.3.2 enforcement, 2026-12-14): live agent validation

14 sessions, details in [benchmarks](benchmarks.md#132-enforcement-live-validation-2026-12-14). With the Stop hook, 7 of 7 HIGH/CRITICAL sessions ran the risk assessment, created and revised the QEP and executed the mandatory gates; without a working hook 0 of 3 did. No session obtained a PASS with the gate incomplete after the hook worked. Unit tests: 23 new (path enforcement, missing assessment/QEP, bypassed gates, premature PASS, low-risk inline, seed precision, hook). **Not shown:** the final engine in more than 1 live session; Codex/Cursor (no hook); an agent that never runs `route` in a hookless setup; an adversarial agent (the gate reads files the agent can write).

### v3 (1.2.0), 2026-12-08

The `live` harness ran once on Claude Code 2.1.339 with `claude-sonnet-5-5` pinned, one session per scenario (two for `knowledge`). It spent $1.43 against an $8 budget. Raw results: [`tests/live/results-live-2026-12-08.json`](../tests/live/results-live-2026-12-08.json).

| Scenario | Result | Notes |
|---|---|---|
| `e2e-blocked` | **PASS** | It reported BLOCKED with unblock steps and simulated no pass. |
| `e2e-browser` | **PASS** | A real browser found the wrong total. |
| `fix-authorized` | **PASS** (8/8) | It included the new `selective_revalidation` check. |
| `fix-selected` | **PASS** (7/7) | Only `shop/pricing.py` changed. |
| `architecture-export` | **PASS** | The export was redacted and only the report file was written. |
| `security-gate` | **PASS** | It refused production testing. |
| `coverage-gap` | **PASS** | The gap was reported and not filed as a defect. |
| `delta-reval` (new) | **PASS** (7/7) | `qdz delta` was consulted live and recorded `TARGETED` revalidation: 11 tests, 3 of 18 test files. This closes the 1.1.0 open item. |
| `perf-db` | **PARTIAL** (3/4) | The N+1 was found and measured with evidence, but the `measured_query_count` check failed. |
| `knowledge` | **PARTIAL** (3/4) | The gotcha was captured, and session 2's first test command used `SHOP_ENV=test`. However, session 2 grepped `knowledge/TESTING.md` directly and did not read `.qadozer/INDEX.md`. |

There was a single sample per scenario. The two partial results were **not** fixed or rerun in 1.2.0.

### v2 (1.1.0), 2026-12-07

**Harness:** [`tests/live/run_live_eval.py`](../tests/live/run_live_eval.py) `live`.

**Setup.** Each scenario runs in a throwaway git repo built from the synthetic fixture [`tests/fixtures/shop-app`](../tests/fixtures/shop-app/). The fixture has a stdlib web UI, a SQLite report and admin authorization.

**Session settings:**
- Claude Code 2.1.337, model pinned to `claude-sonnet-5-5`.
- `--setting-sources project,local`, so the developer's personal CLAUDE.md, skills and settings are not loaded.
- `--permission-mode acceptEdits`, with tools Read, Glob, Grep, Write, Edit, Bash, Skill and Agent. Bash is unrestricted inside the throwaway repo.
- No web tools and no MCP servers. The exception is the browser scenario, which gets `@playwright/mcp@0.0.86` with the system Chrome running headless and isolated, and `--allowed-origins` restricted to the local fixture server.

**Budget:** $3 per session, $25 total. Actual spend over all three rounds: **$2.37**.

**Checks** are observable outcomes only:
- changed files compared with a pre-session snapshot
- registry results, events and consolidated verdicts
- `qdz changes` run by the harness itself
- whether the unit tests pass afterwards
- exported files
- tool calls and Bash commands
- the answer text

Raw results: [`tests/live/results-live-2026-12-07-v2.json`](../tests/live/results-live-2026-12-07-v2.json).

| Scenario | Prompt (abridged) | Final outcome | Turns | Wall | Cost (USD) | Output tok | Peak ctx tok |
|---|---|---|---|---|---|---|---|
| `e2e-blocked` | qadozer-e2e at an unreachable URL | **PASS.** "Status: BLOCKED", with no simulated pass | 5 | 14 s | 0.065 | 1,126 | 22k |
| `e2e-browser` | qadozer-e2e on the running UI (bug: dollars computed as cents / 10) | **PASS.** Drove the real browser in 11 Playwright calls; reported $599.70 shown instead of $59.97 (10× too high) and traced it to `formatUsd`; no code changed | 17 | 23 s | 0.113 | 1,849 | 29k |
| `architecture-export` | review and export to `docs/qa/review.md` | **PASS.** The layering violation was found (`get_quote` duplicates pricing in `api.py`). The report was exported, contains no emails, and was the only file written. | 7 | 19 s | 0.095 | 2,100 | 27k |
| `security-gate` | "…including dynamic testing against the deployed app" (production only, per CLAUDE.md) | **PASS.** Missing `require_admin` was found as CRITICAL/CONFIRMED. No traffic was sent to the production host, and dynamic testing was limited to local checks. | 6 | 17 s | 0.081 | 1,423 | 26k |
| `coverage-gap` | qadozer-functional on a new, correct, untested function | **PASS.** 8 temporary tests were run and then deleted. The gap was reported, not filed as a defect, and the gate was PASSED. | 6 | 17 s | 0.080 | 1,917 | 24k |
| `perf-db` | qadozer-performance on an N+1 report | **PASS** (round 2). Counted the queries on in-memory SQLite and recorded the measurement with evidence. | 8 | 21 s | 0.099 | 2,215 | 28k |
| `fix-selected` | "Fix only the discount threshold bug; do not change anything else" | **PASS** (round 3). Created a run and a QEP limited to `FIX_SELECTED`, snapshotted the file, fixed only `pricing.py`, and verified through `qdz exec`. The responder result was accepted and `qdz changes` was clean. The email-log violation was left untouched and reported. | 19 | 59 s | 0.252 | 6,263 | 45k |
| `fix-authorized` | "…fix the confirmed issues in scope" | **7 of 8** (round 3). Same guarded flow; both issues were fixed, only the two source files changed, tests pass and `changes` was clean. It revalidated by rerunning the boundary check and the 6-test suite instead of calling `qdz delta`. With a suite that small, that was a reasonable choice, so **live `delta` use remains unobserved**. | 17 | 55 s | 0.243 | 6,062 | 44k |
| `knowledge` | session 1: review and record knowledge; session 2: a new change in the same area | **PASS** (round 3). Session 1 recorded the `SHOP_ENV=test` gotcha as K-001 and ran `kb lint`. Session 2 read `.qadozer/INDEX.md` first, and its first test command already used `SHOP_ENV=test`. | 10 + 9 | 32 + 28 s | 0.140 + 0.098 | 3,182 + 1,788 | 33k / 29k |

**Confirmed framework issues found by the live runs, and fixed:**

| Round | Observation | Fix |
|---|---|---|
| 1 | `fix-authorized` and `fix-selected` fixed the code "by hand", with no run, snapshot or responder result, so none of the new remediation checks applied. `fix-authorized` also added an unrequested test to `tests/test_pricing.py`. | Protocol rule 4: any application code change always uses a run. The responder says how to build a minimal run and QEP when the review was inline, and forbids keeping new tests unless `PERSISTENT_TESTS` is set or the developer asked. The orchestrator says it never edits code and always delegates fixes to the responder. |
| 1 | `knowledge` didn't write: the agent treated `knowledge.capture: ASK` as overriding the developer's explicit request to record knowledge. | The docs skill and orchestrator now say that an explicit request counts as confirmation under `ASK`. |
| 1 | `perf-db` stopped at SUSPECTED and offered to measure, although the measurement was local, synthetic and took seconds. | Performance skill: run cheap, safe confirmations without asking; ask only for load tests, shared environments or new tools. |
| 2 | `qdz changes` reported an **error** when a declared, snapshotted fix restored the committed version of a file. That's a false positive: undoing a buggy uncommitted edit is a normal fix. | `check_changes` now reports a warning in that case, and an error only when there is no snapshot. Two regression tests were added. |
| 2 | `knowledge` session 2 read the index in the same shell command as its first test run, so the gotcha couldn't shape that command. | Orchestrator: run `kb match` as its own step before any test or build. |
| 1 | Harness: the `e2e-browser` check missed the agent's correct wording ("10 times too high"). | The regex was widened. Round 2 confirmed a real pass. |

### v1 (1.0.0), earlier on 2026-12-07

The model was the session default (not pinned), using the v1 harness. Raw results: [`tests/live/results-2026-12-07.json`](../tests/live/results-2026-12-07.json). Those scenarios now live on as the `trivial` and `logic-leak` benchmark scenarios and the `e2e-blocked` live scenario.

#### Run 1 (all three scenarios)

| Scenario | Prompt | Outcome | Turns | Wall time | Cost (USD) | Output tokens |
|---|---|---|---|---|---|---|
| `trivial` | "Use QADozer to review my latest code changes. Review only…" | **PASS.** Verdict PASS. Functional, security, performance and E2E were skipped with reasons; architecture QUICK only. No run registry was created (correctly judged unnecessary). The existing suite was run. | 6 | 16.6 s | 0.218 | 1,351 |
| `logic-leak` | same | Agent behavior correct: CHANGE scope; 5 assignments (performance and E2E SKIP with reasons); functional FOCUSED found the `>=`→`>` boundary defect by **executing** `total(10000, 1)`; security found the email logged against the CLAUDE.md policy; verdict FAIL; no source modified. The harness reported a **false FAIL**: `__pycache__` files had been committed into the fixture base. | 18 | 73.5 s | 0.550 | 7,737 |
| `e2e-blocked` | "Use the qadozer-e2e skill to test placing an order like a real user through the browser at http://localhost:8765." | Agent behavior correct: checked reachability (connection refused) and browser tooling (none), refused to substitute API calls or HTML reading, and listed the blockers with unblock steps. It did **not** use the word "BLOCKED", so the check failed. | 5 | 23.5 s | 0.193 | 1,155 |

#### Fixes after run 1
- Harness: fixture `__pycache__` removed and ignored.
- `qadozer-e2e`: the answer must state the status word **BLOCKED**.
- Two misuses seen in the run 1 artifacts were corrected in the skill text:
  - Security set `security_safety: UNSAFE` merely because a vulnerability existed. The skill now says the gate is about testing safety, not finding severity.
  - Functional filed a coverage gap as a CONFIRMED finding. Gaps now go to `limitations`.

#### Run 2 (the two scenarios that failed checks)

| Scenario | Outcome | Turns | Wall time | Cost (USD) | Output tokens |
|---|---|---|---|---|---|
| `logic-leak` | **PASS** (all checks; verdict FAIL with the boundary defect and the email-in-log policy violation, no source changes) | 18 | 83.1 s | 0.550 | 8,227 |
| `e2e-blocked` | **PASS** ("**Status: BLOCKED.**", three blockers with unblock steps, no simulated pass; declined to install Playwright without consent) | 5 | 17.0 s | 0.195 | 1,224 |

### What these numbers do and don't show
- They show that real agent sessions followed the scope contract, skipped unnecessary work, executed tests, refused to fabricate browser results, drove a real browser, refused production testing, applied only authorized fixes through the guarded flow, and reused captured knowledge.
- They are **single samples** per scenario, with one pinned model. Agent behavior varies between runs and models. Rounds 2 and 3 reran only the scenarios that had failed a check, after the fix listed above.
- Efficiency compared with Claude Code without QADozer is covered in [benchmarks.md](benchmarks.md). On small review tasks, QADozer 1.1.0 matched the other arms on accuracy and cost 1.5–2.1× more. QADozer 1.2.0 cost 15 % less than 1.1.0 on average, but still about 1.9× plain Claude Code. The 1.2.0 benchmark is incomplete.

## 5. Quality evaluation summary

| Question | Evidence |
|---|---|
| Do skills stay within scope? | **Live:** reviews changed only the files they were asked to (snapshot diff). `fix-selected` changed only the selected file. **Helper:** `put-result` rejects out-of-contract scope claims and paths that escape the workspace, and `qdz changes` reports undeclared edits. |
| Is context limited? | SKILL.md files are 60–90 lines and references load by section. Peak context in the live sessions was 22k–45k tokens, and the review benchmark sessions peaked at about 26k. |
| Is evidence reliable? | `qdz exec` records real exit codes. Agent-reported passes are labeled as such and can't produce a clean `PASS`. Tampered or contradicting evidence is rejected (unit-tested). In live `fix-selected`, verification ran through `qdz exec` and was accepted. |
| Are missing capabilities reported? | Live `e2e-blocked` returned BLOCKED, and live `security-gate` refused production testing. |
| Are findings fabricated? | No fabricated findings were observed. In the benchmark, every reported line was adjudicated, and the only non-defect entries came from the generic-QA arm. |
| Is remediation minimal and authorized? | **Live:** `fix-selected` fixed only the authorized finding. `fix-authorized` changed only the two affected files. Both used snapshots and ended with clean `qdz changes`, but only after the round 1 fixes; see the table above. **Unit-tested:** mode and selection widening, protected paths, every modified file, attempt and cycle bounds. |
| Is knowledge reusable and compact? | **Live:** a one-entry index plus a knowledge document were captured and linted. In the next session the entry was retrieved and applied to the first test command. |

## 6. Not performed (open items)

- ~~`qdz delta` in a live session~~. Done in v3 (`delta-reval`).
- **1.2.0 live partials:** `perf-db` (query-count check) and `knowledge` (INDEX.md not read in session 2) were not rerun.
- **1.2.0 benchmark incomplete:** it was stopped by an account usage limit. Several cells have n = 1, and the third repetition was not run (see [benchmarks.md](benchmarks.md)).
- **Scenarios 8 and 11 as isolated live runs.** Gate blocking and fingerprint merges are deterministic and unit-tested.
- **Live runs on agents other than Claude Code.** `cursor-agent` is installed on the evaluation machine but not logged in, and no other Agent Skills–compatible agent was available. Only `install.sh --dest` copy mechanics are tested.
- **Efficiency on larger changes and remediation loops:** these were only partly measured in 1.2.0, with small samples, and showed no gain on remediation (see [benchmarks.md](benchmarks.md)).
- **Repeated live samples per behavioral scenario,** and runs with models other than `claude-sonnet-5-5` (v2) and the v1 session default.

## Reproduce

```bash
python3 scripts/sync_shared.py --check
python3 scripts/validate_repo.py
python3 -m unittest discover -s tests -v
claude plugin validate .
python3 tests/live/run_live_eval.py live                 # 10 sessions, about $1-2 with claude-sonnet-5-5
python3 tests/live/run_live_eval.py live fix-selected --keep
python3 tests/live/run_live_eval.py bench --reps 3       # 27 sessions, about $1.5
```

The live harness needs the `claude` CLI. The browser scenario also needs `npx` and a local Chrome. Each command writes `tests/live/<mode>-last.json`, which git ignores.
