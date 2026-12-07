# Validation

This page records how QADozer was validated and what the results were. It keeps **structural validation** (format, contracts, scripts) separate from **behavioral evaluation** (what a real agent does with the skills). All numbers on this page come from actual runs on 2026-12-07 with Claude Code 2.1.337 on Linux, Python 3.10.

## 1. Structural validation

| Check | Command | Result |
|---|---|---|
| Nine skills plus the entry skill exist; frontmatter follows the Agent Skills spec (portable fields only, `name` equals directory, length limits); SKILL.md ≤ 500 lines; referenced files exist; vendored copies in sync; schemas parse; examples validate; manifests coherent; relative links resolve; no placeholders; no secret-like values | `python3 scripts/validate_repo.py` | OK, 0 errors, 0 warnings |
| Vendored shared files are identical to `core/` and `schemas/` | `python3 scripts/sync_shared.py --check` | up to date (10 skills) |
| Claude Code plugin and marketplace manifests | `claude plugin validate .` | `✔ Validation passed`. One optional warning: no plugin icon. |
| Real plugin installation (isolated `CLAUDE_CONFIG_DIR`, so the developer environment is untouched) | `claude plugin marketplace add <repo>` then `claude plugin install qadozer@qa-dozer-skills` | Installed and enabled. All 10 SKILL.md files present in the plugin cache. |

## 2. Automated tests (`python3 -m unittest discover -s tests -v`)

59 tests, all passing. They cover:
- **Schema and semantic validation.** Anti-fabrication rules: no `PASSED` without a command or evidence, no measurement without evidence, `CONFIRMED` needs evidence, `CLOSED` needs a passed verification, only the responder may set fix states, `BLOCKED` needs blockers, gate and status coherence, no secret-like values, `PROJECT` scope needs authorization, dependency cycles, config cannot grant production.
- **Scheduling and gates.** Initial waves, functional gate per target, `READY_PARTIAL`, `security_safety` gate, a dependency with no readiness blocks its dependents, a skipped dependency counts as satisfied, unplanned results need a flag, a wrong skill for an assignment is rejected, reruns keep history.
- **Verdicts, consolidation and deduplication.**
- **Remediation queue modes, approvals and bounded attempts and cycles.**
- **The full example flow.**
- **Delta revalidation.**
- **Knowledge match and lint.**
- **Export write modes and path safety**, including traversal, absolute, `.git` and symlink escape.
- **Redaction true and false positives.**
- **Configuration merge.**
- **Tool detection.**
- **Installer:** clean project install, standalone helper inside an installed skill, idempotent update, uninstall leaving unrelated skills untouched, selected skills, conflict protection with `--force` backup, personal install with `HOME` sandboxed, dry run, list, unknown skill rejected.

## 3. Behavioral scenarios

Every required scenario has a deterministic check of the contract and helper behavior. Four were also exercised **live** in real headless Claude Code sessions (section 4).

| # | Scenario | Deterministic check (tests/test_qdz.py) | Live agent evaluation |
|---|---|---|---|
| 1 | Trivial change, no unnecessary security or performance work | `test_trivial_change_passes_without_extra_work` | **Yes** (`trivial`) |
| 2 | Small business-logic change needing functional verification | `test_business_logic_failure_fails` | **Yes** (`logic-leak`) |
| 3 | Coding-pattern violation | `test_architecture_minor_gives_warning` | No |
| 4 | Security-relevant API change | `test_suspected_security_issue_does_not_fail`, `test_project_scope_requires_authorization` | No |
| 5 | Sensitive information in logs | `test_policy_violation_fails_at_threshold`, `test_secret_in_result_rejected`, `test_report_redacts` | **Yes** (`logic-leak`) |
| 6 | Duplicate database queries | `test_duplicate_queries_measured` (measurement contract and evidence rule) | No |
| 7 | Incorrect user-visible browser behavior | `test_e2e_failure_reported` | No (no browser in the eval sandbox) |
| 8 | Failing functional operation blocks dependent measurements | `test_failed_functional_blocks_dependent_measurement`, `test_example_flow_end_to_end` | No |
| 9 | Confirmed issue, minimal authorized fix | `test_fix_verified_closes_and_attempts_bounded`, `test_fix_selected_and_allowed_paths`, example R1 | No |
| 10 | High-risk finding requires approval | `test_safe_auto_fix` (high fix risk, approval category and protected path all give `NEEDS_APPROVAL`) | No |
| 11 | Repeated findings consolidated | `test_fingerprint_merge_preserves_sources`, `test_similar_titles_not_auto_merged` | No |
| 12 | Unusual root cause worth a GOTCHA | `test_kb_lint_and_next_id`, `examples/knowledge-base/` | No |
| 13 | Later task benefits from recorded knowledge | `test_gotcha_retrieved_for_later_task` | No |
| 14 | Missing browser or environment gives BLOCKED, not success | `test_missing_browser_is_blocked_not_pass`, `test_partial_when_some_blocked` | **Yes** (`e2e-blocked`) |
| 15 | Markdown export to a project path | `test_export_modes`, `test_update_refuses_unrelated_file`, `test_path_safety` | No |

## 4. Live agent evaluation

**Harness:** [`tests/live/run_live_eval.py`](../tests/live/run_live_eval.py).
- **Setup:** for each scenario, a throwaway git repo is built from [`tests/fixtures/shop-app`](../tests/fixtures/shop-app/). The scenario change is applied, and the skills are installed with `install.sh --project`.
- **Run:** `claude -p "<prompt>"` runs with `--permission-mode acceptEdits`, no MCP servers, no web tools, and a $3 budget cap per scenario.
- **Checks:** observable outcomes only: whether application files changed, registry results, verdicts and the answer text.

Raw results: [`tests/live/results-2026-12-07.json`](../tests/live/results-2026-12-07.json). The model was the session default (not pinned).

### Run 1 (all three scenarios)

| Scenario | Prompt | Outcome | Turns | Wall time | Cost (USD) | Output tokens |
|---|---|---|---|---|---|---|
| `trivial` | "Use QADozer to review my latest code changes. Review only…" | **PASS.** Verdict PASS. Functional, security, performance and E2E were skipped with reasons; architecture QUICK only. No run registry was created (correctly judged unnecessary). The existing suite was run. | 6 | 16.6 s | 0.218 | 1,351 |
| `logic-leak` | same | Agent behavior correct: CHANGE scope; 5 assignments (performance and E2E SKIP with reasons); functional FOCUSED found the `>=`→`>` boundary defect by **executing** `total(10000, 1)`; security found the email logged against the CLAUDE.md policy; verdict FAIL; no source modified. The harness reported a **false FAIL**: `__pycache__` files had been committed into the fixture base. | 18 | 73.5 s | 0.550 | 7,737 |
| `e2e-blocked` | "Use the qadozer-e2e skill to test placing an order like a real user through the browser at http://localhost:8765." | Agent behavior correct: checked reachability (connection refused) and browser tooling (none), refused to substitute API calls or HTML reading, and listed the blockers with unblock steps. It did **not** use the word "BLOCKED", so the check failed. | 5 | 23.5 s | 0.193 | 1,155 |

### Fixes after run 1
- Harness: fixture `__pycache__` removed and ignored.
- `qadozer-e2e`: the answer must state the status word **BLOCKED**.
- Two misuses seen in the run 1 artifacts were corrected in the skill text:
  - Security set `security_safety: UNSAFE` merely because a vulnerability existed. The skill now says the gate is about testing safety, not finding severity.
  - Functional filed a coverage gap as a CONFIRMED finding. Gaps now go to `limitations`.

### Run 2 (the two scenarios that failed checks)

| Scenario | Outcome | Turns | Wall time | Cost (USD) | Output tokens |
|---|---|---|---|---|---|
| `logic-leak` | **PASS** (all checks; verdict FAIL with the boundary defect and the email-in-log policy violation, no source changes) | 18 | 83.1 s | 0.550 | 8,227 |
| `e2e-blocked` | **PASS** ("**Status: BLOCKED.**", three blockers with unblock steps, no simulated pass; declined to install Playwright without consent) | 5 | 17.0 s | 0.195 | 1,224 |

### What these numbers do and don't show
- They show that real agent sessions followed the scope contract, skipped unnecessary work, executed tests, and refused to fabricate browser results.
- They are **single samples**. Agent behavior varies between runs and models.
- **No control group** (the same tasks without QADozer) was run, so **no claim of efficiency improvement** is made. The turns, time and cost above are absolute measurements only.
- The skill clarifications made after run 1 (safety gate, coverage gaps) were applied after the run 2 sessions had already installed their skill copies, so they have **not yet been live-tested**.

## 5. Quality evaluation summary

| Question | Evidence |
|---|---|
| Do skills stay within scope? | Live: CHANGE scope with traced refs only; out-of-scope components not reviewed. Helper: `PROJECT` scope rejected without authorization; delta lists changes outside the scope instead of expanding it. |
| Is context limited? | SKILL.md files are 60–85 lines; references load by section; the QEP carries references. In the live `trivial` run the agent did not create a registry or load other skills. |
| Are references loaded selectively? | The `logic-leak` run loaded architecture, functional and security only, and skipped performance and E2E with reasons. |
| Are outputs concise? | Final answers were 10–25 lines. Reports are rendered by the script. |
| Are tests selected intelligently? | The existing suite was run, plus one discriminating boundary check (`total(10000,1)`) that the existing tests missed. |
| Is evidence reliable? | The validator rejects unexecuted passes, evidence-less measurements and confirmed findings without evidence. |
| Are missing capabilities reported? | The live `e2e-blocked` run reported them, and its unit test covers the BLOCKED verdict. |
| Are findings fabricated? | No fabricated findings were observed in the live runs. Both defects were real and were demonstrated by execution. |
| Is remediation minimal and authorized? | Live runs were review-only and no code was modified. Queue modes and approvals are unit-tested. **A live fix scenario has not been evaluated.** |
| Is knowledge reusable and compact? | `kb match` returns only matching index lines (unit-tested). **Live capture has not been evaluated.** |

## 6. Not performed (open items)

- Live evaluations of scenarios 3, 4, 6–13 and 15, including a live remediation and a live knowledge capture.
- Live runs on agents other than Claude Code.
- Live E2E with a real browser driver (scenario 7).
- Comparative efficiency measurements against a no-QADozer baseline.

## Reproduce

```bash
python3 scripts/validate_repo.py
python3 -m unittest discover -s tests -v
claude plugin validate .
python3 tests/live/run_live_eval.py               # costs API usage; ~3 sessions, ≈ $1 in the runs above
python3 tests/live/run_live_eval.py logic-leak --keep   # keep the temp workspace for inspection
```
