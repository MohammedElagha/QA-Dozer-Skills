# Changelog

All notable changes to this project are documented here. The project uses [Semantic Versioning](https://semver.org/).

## [1.3.4] - 2026-12-15

Stable release candidate (no live benchmarks rerun): a non-safety category (performance, concurrency, regression, infrastructure, cross-module, change scope) that the assessor raises to MEDIUM+ with no evidence, trigger or file reference no longer schedules checks; safety categories and project rule floors are exempt. Eval harness: `risk-txn` now expects the security STATIC check its data-HIGH gate mandates; `risk-crit` expects HIGH (reversible, scoped read-path flaws; CRITICAL stays for irreversible or system-wide impact, as in `references/risk-model.md`).

## [1.3.3] - 2026-12-15

Efficiency patch. No enforcement was weakened: mandatory gates, risk escalation, revision validation and the completion gate are unchanged.

### Fixed
- Seed `performance` risk no longer fires on `[x for x in conn.execute(...)]`: a comprehension that only iterates one query's result runs it once. A query counts only inside a `for`/`while` body or a comprehension's element expression (or `sleep`/`while True`). This was why `qadozer-performance` was scheduled in the security-focused `risk-crit` scenario; the seed there is now security HIGH, data/api MEDIUM and the plan is architecture, functional and security only.
- Stop hook: when a mandatory skill is disabled in config (gate BLOCKED with plan conflicts), the hook reports it once instead of cycling through reminders the agent cannot satisfy; the run is marked abandoned and `qdz gate` still reports BLOCKED.

## [1.3.2] - 2026-12-15

Enforcement patch. Prompt wording could not make agents follow a mandatory FULL path (1.3.1: 12 of 12 live runs stayed inline), so the engine now decides. Principle: the LLM executes, the engine enforces.

### Added
- `qdz route` returns `requested_path` and an authoritative `effective_path` (`path`); HIGH/CRITICAL seeds make FULL mandatory (`enforced: true`) and `route` initializes the run (seed `risk.json`, seed QEP with mandatory gates, `enforcement.json`). `--dry-run` writes nothing. MEDIUM stays advisory.
- `qdz gate`: completion gate (exit 3 unless COMPLETE). `consolidate` applies the same checks: no PASS without a real risk assessment, a QEP, mandatory gates executed at depth with readiness recorded, all planned checks done, and results matching the current files; otherwise verdict `INCOMPLETE` (or `BLOCKED`). A FAIL verdict stands when the mandatory stages ran.
- Claude Code Stop hook (`qdz hook stop`, `hooks/hooks.json`, `install.sh` registers it for `--agent claude --project`; `--hook`/`--no-hook`). Blocks the final answer while the gate is incomplete, up to `enforcement.max_stop_blocks` (3). No hook is claimed for Codex or Cursor.
- 23 tests (`tests/test_enforcement.py`): mandatory path, missing assessment, missing QEP, bypassed gates, premature PASS, low-risk inline, seed precision, hook behavior.

### Changed
- Risk seed precision: a path match alone no longer means HIGH. Generic names (`util.py`) need a changed signature or rewritten logic; message-only edits are not logic; business-logic paths need data writes or a large rewrite; string-built SQL is flagged; queries count as performance risk only in loops. Configured `risk.sensitive_paths` stay mandatory.
- Evaluation harness: `risk-remed` allows test-file edits under `tests/` (they were counted as unauthorized); new metrics for gate state, hook blocks, assessment performed and claimed verdict; arm `qadozer-1.3.1`.

### Verification and limitations
- 168 automated tests pass. Live results: [validation](docs/validation.md), [benchmarks](docs/benchmarks.md). The final engine was live-tested in only 1 session before the account usage limit stopped the run; the other 12 sessions ran earlier states of this change (listed in the docs).
- Enforcement is real only where the Stop hook runs (Claude Code). Elsewhere an agent that never runs `route`/`gate` is not stopped, and it can still write "PASS" in prose.

## [1.3.1] - 2026-12-14

Patch release from a focused live validation of the 1.3.0 risk stage (results in [docs/benchmarks.md](docs/benchmarks.md#130-risk-stage-live-validation-2026-12-14) and [docs/validation.md](docs/validation.md)). No new features.

### Fixed
- **A mandatory gate whose skill is disabled was only reported, not blocked.** `risk plan` listed a conflict, but the schedule still showed the gate's assignment as `READY` and `consolidate` gave `NOT_TESTED`. Now `compute_schedule` marks that assignment `BLOCKED` before anything runs, and `compute_verdict` returns `BLOCKED` with the reason (a failing finding still wins with `FAIL`). Test: `test_disabled_gate_skill_blocks_before_execution`.
- **`route` asked for risk assessment only on STANDARD or FULL paths.** A HIGH risk seed on a FAST-sized diff printed "risk requires FULL" without "run qadozer-risk-assessment". HIGH and CRITICAL seeds now request it on any path (MEDIUM still only on STANDARD or FULL, so small changes stay cheap).

### Changed
- The entry skill's path table now says a "risk requires" line is mandatory. See the limitation below: in live runs this only partly changed agent behavior.
- Evaluation harness: arm `qadozer-1.2.0`, six `risk-*` scenarios, and metrics for risk level, skills run, gates met, QEP revisions and repeated reads.

### Verification and known limitation
- 144 automated tests pass. Live results are in the docs and are **not** unit tests.
- **Not fixed:** with a HIGH or CRITICAL seed on a small diff, headless review-only agents still often skip the risk assessment and work inline (12 of 12 runs of the 1.3.0 arm, before and after the wording change, created no QEP; after the second wording change 2 of 4 stated the FULL path in their answer but still worked inline). The risk stage therefore did not change behavior in those runs.

## [1.3.0] - 2026-12-14

Two changes: a **risk assessment stage** between analysis and the QEP, and cross-platform compatibility (one skill tree for Claude Code, OpenAI Codex and Cursor). Existing skills, commands and contracts keep working. Every new field is optional, and runs without a risk assessment behave as in 1.2.0.

### Added (risk assessment)
- Tenth skill **`qadozer-risk-assessment`**: rates ten risk categories LOW to CRITICAL from the git diff and the analyzer's output, with confidence, evidence, triggers and unknowns, and turns them into the QEP's checks.
- `qdz.py risk seed | plan | reassess`: a diff-only seed, risk-driven QEP generation (skills, modes, depth per category, focus scenarios, dependencies, parallel flags, justified skips, execution waves), and incremental reassessment of only the changed categories.
- Escalation rules:
  - The overall level is the maximum category.
  - Missing evidence raises security, data, business and API categories to `risk.unknown_floor` and lowers confidence.
  - A user-selected FAST or STANDARD is raised to the risk-required path, and the escalation is reported.
  - A disabled required skill is reported as a conflict.
- Mandatory quality gates in `qep.risk.gates` (HIGH+ security, HIGH+ data). `validate qep` and `put-qep` reject a QEP that removes, skips or downgrades one.
- `risk` configuration (`sensitive_paths`, `rules`, `unknown_floor`), `risk.schema.json`, optional `qep.risk.{confidence,path,selected_path,categories,gates,skipped,escalations,conflicts}` and `assignments[].risk_categories`.
- `qdz route` prints a `risk seed` line (its path decision is unchanged).
- 23 tests in `tests/test_risk.py`: classification, planning, escalation, gates, reassessment, CLI and backward compatibility.

### Changed (risk assessment)
- The orchestrator and the analyzer hand the draft QEP to the risk assessment on STANDARD and FULL work when `route` shows MEDIUM or higher risk.
- Version 1.3.0 across skills, manifests and the helper. The installer now installs ten skills plus the entry skill.

### Added (cross-platform)
- `install.sh --agent claude|codex|cursor` chooses the project or personal skills directory: `.claude/skills`, `.agents/skills` (Codex) or `.cursor/skills` (Cursor), each also under `~`. Works with `--project`, `--user`, `--skills`, `--uninstall`, `--list` and `--dry-run`.
- `install.sh --update` refreshes only QADozer-managed skills already at the target and installs nothing new.
- Installer tests for each agent target and for `--update`, plus a check that shared SKILL.md files have no mandatory Claude-only paths.
- Codex and Cursor sections and a verification-status table in [docs/platforms.md](docs/platforms.md).

### Changed (cross-platform)
- SKILL.md files define the helper as `<skill-dir>/scripts/qdz.py`. `${CLAUDE_SKILL_DIR}` is used only when the agent substitutes it.
- The orchestrator loads sibling skills through the agent's native skill mechanism, or by reading their SKILL.md (installed copy or plugin layout).
- Parallel dispatch uses the agent's native subagents when it has them, and runs sequentially otherwise. Claude-specific wording was removed from `compatibility` fields.

### Verification
- Claude Code 2.1.339: installer tests, a live headless smoke test of copy-installed skills, and `claude plugin validate .`.
- Codex and Cursor: installer tests only. **Live behavior is unverified** (Codex CLI not available; `cursor-agent` not logged in).

## [1.2.0] - 2026-12-08

Efficiency and context release. The nine skills, contracts (schema 1.0; new fields are optional), security controls and the knowledge system are unchanged in purpose; small tasks no longer pay for the full workflow. Measured results are in [docs/benchmarks.md](docs/benchmarks.md).

### Fixed
- **Unresolved failed tests could produce a clean `PASS`.** A `FAILED` test without a defect class used to be ignored by the verdict. Now:
  - an unclassified failure is treated as a defect (`FAIL`)
  - `TEST_DEFECT`, `ENVIRONMENT_FAILURE`, `DEPENDENCY_FAILURE`, `REQUIREMENT_AMBIGUITY` and `FLAKY_TEST` give `PARTIAL`
  - `PRE_EXISTING_FAILURE` gives `PASS_WITH_WARNINGS`
- **A `PASSED` test backed by a failing execution was accepted.** Before, this happened with several cited executions, with an explicitly reported non-zero `exit_code`, or (with only a warning) with a single execution. `put-result` now rejects it unless the test declares the exit code as `expected_exit_code`, which marks an intentional negative test. When several executions are cited, the latest one decides, and earlier mismatches are warned about.
- **`qdz exec` stored secret command arguments verbatim** in `executions.jsonl` and in the log header. Arguments are now redacted before storage: `--password=…`, `--token <value>`, `-u user:pass`, URL credentials, `KEY=value` assignments and known token formats.
- **The automatic final report went stale after a delta rerun.** A rerun stored under the same assignment id did not refresh the review report, so it could still say `FAIL` after the fix was verified.
- **Four helper issues found in benchmark transcripts.** Each one cost agents extra calls or left a run incomplete:
  - `qdz delta --changed a.py,b.py` treated the list as one path and reported it as out of scope. Comma-separated lists are now split.
  - Responder results needed `--allow-unplanned` even though the responder is never a planned assignment. They are now accepted without it, and their authorization is still enforced by the remediation contract.
  - `new-run --skills …,qadozer-responder` planned a responder assignment that never ran, which left the verdict `PARTIAL`. Coordination skills (responder, reporter, docs, analyzer) are no longer planned, and a note says so.
  - `template result --run <id>` now fills in the skill's planned assignment id, and rejects an id that isn't planned for that skill.
- **Documentation claimed that all 15 behavioral scenarios were exercised live.** In fact 13 were. Scenarios 8 and 11 are only unit-tested, and the 1.1.0 remediation scenario met 7 of its 8 checks.

### Added
- **Execution paths `FAST`, `STANDARD` and `FULL`** in the orchestrator. They are orchestration paths, independent of the `QUICK`, `FOCUSED` and `DEEP` depths, and no new skill or triage agent was added.
  - FAST reviews a small, low-risk change inline, with no run, registry, subagent, report or reference read.
  - STANDARD runs only the relevant skills.
  - FULL is the 1.1.0 workflow.
  - Any application-code fix still goes through a run and the responder's guarded procedure.
- **`qdz route`.** A deterministic path suggestion based on the change (size, sensitive paths and constructs), plus the related tests and matching knowledge entries. It writes nothing. Thresholds are set under `routing.*` in config.
- **`qdz new-run --scope-from-diff --skills … [--remediation MODE --select IDS]`.** Stores a deterministic minimal QEP: scope is the changed files, runtime skills are gated on functional readiness, and only the stated authorization is recorded. It replaces hand-written QEPs on the STANDARD path and in the responder's intake.
- **Cost-aware revalidation.** `qdz delta` adds `revalidation{strategy: TARGETED|FULL_SUITE|BROADER|NO_TESTS, reason, related_tests}`. Related tests come from a reverse-import closure over the changed files. Responder results record `remediation.revalidation{strategy, reason, tests_run}`; leaving it out triggers a warning.
- **`qdz template result --skill …`.** Prints a minimal valid result skeleton, so agents fill it in instead of reading the contracts.
- **New fixture `tests/fixtures/market-app`.** A layered app with 31 tests: fast unit tests plus a slow, unrelated integration suite (about 24 s).
- **Benchmark expansion.** 8 new scenarios with harder planted defects, 4 arms (plain, generic QA prompt, QADozer 1.1.0 and QADozer 1.2.0), counterbalanced arm order, and new metrics: tests executed, full-suite runs, files accessed, subagent usage and evidence provenance.
- `tests/live/attribute.py` attributes context growth in a saved transcript to its causes. `tests/live/summarize_bench.py` renders the benchmark tables.
- **Live scenario `delta-reval`.**
- **Tests:** `tests/test_efficiency.py` (17 tests) and 7 more tests in `tests/test_hardening.py`, covering verdict, exit-code, redaction, report-refresh and template regressions.

### Changed
- **Orchestrator SKILL.md** is now a router (body 6.1k → 3.6k characters). The STANDARD and FULL procedures moved to `orchestrator/qadozer/references/workflow.md`, which is loaded only on those paths.
- **Protocol loading.** Every skill reads `protocol.md` once per conversation, not once per skill. The vendored copies are identical.
- **Skill descriptions,** which are listed in every request's system prompt while the skills are installed, are 29% shorter.
- **`qdz schedule`** prints one line per assignment. Use `--json` for the full dump. The orchestrator calls it once and then follows the "next:" lines that `put-result` prints.
- **Delta reruns** cite the responder's post-fix executions instead of rerunning the same tests.

### Evaluation
- **Benchmark (incomplete).** 76 valid sessions in 11 scenarios × 4 arms. Repetition 2 was stopped by an account usage limit, and the third repetition was not run.
  - 1.2.0 found 32/32 planted defects.
  - Its mean cost was 15 % below 1.1.0 but about 1.9× plain Claude Code.
  - There was no cost gain on remediation.
- **Live run v3.** 8 of 10 scenarios passed, including a new live `qdz delta` run (`delta-reval`, `TARGETED`). `perf-db` and `knowledge` were partial (3/4 checks each) and were not rerun.
- **Tests.** The suite has 117 tests.

## [1.1.0] - 2026-12-07

Hardening release. No architecture change; the nine skills and their contracts stay compatible (schema 1.0, new fields are optional).

### Added
- **Scope enforcement at `put-result`.** Every path is checked to be project-relative and inside the workspace: `..`, absolute paths and symlink escapes are rejected. Findings must match their `scope_relation`: `IN_SCOPE` needs a path in `scope.in`, and `DEPENDENCY` needs an authorized dependency or a recorded expansion with a reason. `scope_reviewed.refs` is checked the same way. `APPLICATION_FIX` writes are allowed only from the responder, and `REUSE_ONLY` forbids new tests.
- **Evidence provenance.** `qdz exec` runs a command and records the real exit code and a redacted private log with its sha256. Evidence is classified as `MECHANICAL`, `PRESENT`, `MISSING`, `INVALID`, `TAMPERED` or `UNCHECKED`. The following are rejected:
  - unknown exec ids
  - logs modified after recording
  - exit codes that contradict the recording
  - cited lines beyond the end of a file

  A pass with only agent-reported evidence can no longer produce a clean `PASS`. Reports show the evidence level of each test. `evidence.policy: STRICT` rejects passes without locatable evidence.
- **Remediation authorization.**
  - `queue --mode/--select` and responder results can narrow the authorized contract but never widen it.
  - Every file in `fixes[].files` is checked against the scope contract, `allowed_paths` and `protected_paths`.
  - Fixes for unselected or unapproved findings are rejected.
  - Attempts and cycles are enforced when a fix is stored.
  - New QEP field `remediation.approved` records explicit developer approvals.
- **Workspace protection.**
  - `new-run` records a git baseline: HEAD plus a hash of each uncommitted file.
  - `qdz changes` reports undeclared edits, reverted developer changes, protected paths and runtime artifacts tracked by git.
  - `qdz snapshot` and `qdz rollback` keep private pre-fix copies; a snapshot is required before editing a file that has uncommitted developer changes.
  - Rollback refuses to overwrite files that changed after the fix.
  - Run directories are `0700`, and logs and snapshots are `0600`.
- **Configurable automatic reporter invocation** (`reporting.auto_reports`): after each skill (off by default), after a batch, at review completion (with automatic export when `export_path` is set), and after remediation. Each trigger fires once, and coinciding triggers produce one report.
- Result field `files_written[]`; test field `exit_code`; evidence fields `exec_id` and `sha256`.
- `tests/test_hardening.py`: 34 regression tests covering scope, evidence, remediation authorization, workspace protection and auto-reports.
- CI runs on a Python matrix: 3.8 (the advertised minimum) and 3.13.
- Live evaluation harness v2 (`tests/live/run_live_eval.py`): pinned model, personal settings isolated, real Playwright browser, multi-session scenarios, and a comparative benchmark mode. Results are in `docs/validation.md` and `docs/benchmarks.md`.

### Changed
- Permission guidance: the README no longer suggests `Bash(python3:*)`. `docs/platforms.md` gives per-subcommand allow rules and explains why `qdz exec`, `rollback`, `snapshot` and `clean` must stay behind a prompt.
- Skills now run tests through `qdz exec` when a run exists. The responder snapshots files before editing and runs `qdz changes` before reporting. The reporter and orchestrator rely on automatic reports instead of rendering duplicates.
- The fixture app gained a web UI, a SQLite report, admin authorization and a policy for production environments. These support the new live scenarios.

## [1.0.0] - 2026-12-07

### Added
- Core protocol (`core/protocol.md`) and shared contracts (`core/contracts.md`, `schemas/` v1.0: QEP, unified result, finding, evidence, config).
- Nine specialized skills: analyzer, architecture, functional, security, performance, e2e, reporter, responder, docs.
- `qadozer` workflow entry skill (dependency-aware orchestration, optional subagent dispatch, bounded remediation loop).
- `qdz.py` stdlib helper: run registry, validation, gate-aware scheduling, consolidation and deduplication, verdicts, QUICK/STANDARD/DETAILED/MACHINE_READABLE reports, safe Markdown export (CREATE/UPDATE/OVERWRITE/APPEND/VERSIONED), redaction, remediation queue, delta revalidation, knowledge index lookup and lint, tool detection, configuration.
- Claude Code plugin + marketplace manifests; `install.sh` for project, personal and arbitrary Agent Skills directories (install, update, selective, uninstall, dry run, conflict protection).
- Validation: repository validator, 59 unit/scenario/installer tests, live headless Claude Code evaluation harness, GitHub Actions workflow.
- Documentation: README, architecture, configuration, platforms, validation, authoring; worked example and knowledge-base example.
