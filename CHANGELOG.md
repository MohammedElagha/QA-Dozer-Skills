# Changelog

All notable changes to this project are documented here. The project uses [Semantic Versioning](https://semver.org/).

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
