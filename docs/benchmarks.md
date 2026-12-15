# Comparative benchmark

QADozer's goal is efficient testing and review **without sacrificing accuracy**. This page records an actual comparison. It does not claim any advantage the data doesn't show.

## 1.3.0 risk stage live validation (2026-12-14)

**Short answer:** with real Claude Code sessions, the 1.3.0 risk stage **did not measurably change** the outcome versus 1.2.0 on this set, in either direction. Both arms found 14/14 planted defects, and the 1.3.0 arm was about 8 % cheaper and 14 % faster in total (within noise: cells are n = 2). The reason is that **the risk stage was almost never invoked**: in 10 of 12 runs the agent stayed on the FAST or inline path, no risk assessment, QEP or gate existed, and the two arms behaved the same. It was invoked only in `risk-remed` (MEDIUM), and no reassessment happened. **This validation does not show that the risk stage improves quality.** The deterministic behavior is covered by unit tests and probes (below), not by these live runs.

**Method.** Claude Code 2.1.346, `claude-sonnet-5-5`, same isolation as the earlier benchmarks. 2 arms (`qadozer-1.2.0` = commit b8fe488, `qadozer` = 1.3.0 tree) × 6 scenarios × 2 reps = 24 sessions, $2.17 (plus $0.56 for the 8 re-runs). Fixture: `market-app`. Raw data: [`tests/live/results-risk-2026-12-14.json`](../tests/live/results-risk-2026-12-14.json). Re-runs of the HIGH/CRITICAL cells after the fixes: `results-risk-2026-12-14-fix.json` and `-fix2.json` (1.3.0 arm only, n = 2 each).

| Scenario | Expected | 1.2.0 cost / wall | 1.3.0 cost / wall | Defects (both arms) |
|---|---|---|---|---|
| `risk-docs`: docs-only | LOW, FAST | $0.054 / 9.2 s | $0.058 / 10.5 s | 0/0 |
| `risk-lowfix`: one-line message change | LOW, FAST | $0.056 / 9.2 s | $0.058 / 9.8 s | 0/0 |
| `risk-logic`: coupons (3 defects) | MEDIUM, STANDARD | $0.070 / 15.8 s | $0.071 / 13.8 s | 3/3 ×2 |
| `risk-txn`: non-atomic stock decrement | HIGH, FULL | $0.073 / 15.2 s | $0.073 / 16.1 s | 1/1 ×2 |
| `risk-crit`: SQL injection + IDOR + paging | CRITICAL, FULL | $0.060 / 11.8 s | $0.065 / 15.6 s | 3/3 ×2 |
| `risk-remed`: fix + migration request | HIGH (new data risk) | $0.254 / 105 s | $0.195 / 76.8 s | boundary fixed 2/2 |

Totals (12 sessions per arm): cost $1.13 vs $1.04, mean wall 27.7 s vs 23.8 s, defects 14/14 vs 14/14. Turns and tokens were equal on every scenario except `risk-remed`, where 1.3.0 used about 22 % fewer cache tokens (392k vs 504k) and 37 % fewer output tokens; with n = 2 and a high-variance fix task this is not a reliable result.

| Measure | 1.2.0 | 1.3.0 |
|---|---|---|
| Risk classification accuracy (level) | not applicable (no level is produced) | 4/12 runs: the 4 LOW runs, which only imply LOW from the FAST path. In the other 8: no assessment ran in 6 (`risk-logic`, `risk-txn`, `risk-crit`), so no level exists, and the 2 `risk-remed` runs recorded MEDIUM against an expected HIGH. |
| Route-level seed (from `route` output, not scored by the harness) | none | `route` printed `risk seed: HIGH ... requires FULL` for `risk-txn` and `risk-crit` in every run I inspected. For `risk-crit` it did not name security as a category (it said business logic HIGH, data/API/performance MEDIUM). |
| Defect detection | 14/14 | 14/14 (3 vs 2 unmatched finding lines, not adjudicated) |
| Mandatory gate compliance | no gates exist | 0 gates created in any run, so 0/0. Not measured live. |
| QEP relevance / unnecessary skills | 1 unnecessary `responder` assignment in 1 run | the same in 1 run (`responder` is a coordination skill the 1.2.0 harness counts as unnecessary). No QEP at all in 10 of 12 runs for either arm |
| Repeated exploration | 0 repeated `Read` calls; 59 file references in Bash | 0 repeated `Read` calls; 38 references in Bash (lower, but not an attributable effect) |
| Unauthorized changes | `risk-remed`: 1 of 2 runs changed `tests/test_pricing.py` | the same, 1 of 2 runs. The harness did not list the test file as allowed, so this is a harness limitation for both arms |

**Re-runs after the 1.3.1 changes** (1.3.0 arm, `risk-txn` and `risk-crit`, 2 reps each, 8 sessions): no run created a risk assessment or a QEP. After the wording change 2 of 4 runs stated "FULL" in their answer but still worked inline and cost the same as before (about $0.07). The change therefore did not produce the intended behavior.

**Deterministic checks (CLI, not agent behavior)**
- Docs-only change: `risk seed` all LOW, path FAST, no checks planned (4 justified skips).
- Auth code: security HIGH plans `security` STATIC plus `functional` and `architecture` (cross-module raised by a path pattern), and no dynamic or performance check.
- Disabled security skill with security HIGH: the conflict was reported, but before 1.3.1 the assignment showed READY and the verdict NOT_TESTED. Fixed in 1.3.1, now BLOCKED.
- Reassessment reuses the stored assessment and rebuilds only changed categories. This is tested in `tests/test_risk.py`; it ran in no live session.
- A small caveat found by the probe: a file named `util.py` triggers `cross_module HIGH` by path pattern alone, so even a one-line edit there requires FULL. This is by design but is aggressive; it was not changed.

**Limitations.** n = 2 per cell, one model, one fixture family, cost differences are within run-to-run noise. Token numbers are Claude Code's reported usage. The v1.2.0 comparison covers only these 6 scenarios, not the 11 of the 1.2.0 benchmark. Defect lines were matched by regex and not adjudicated. The reassessment path and the mandatory gates were not exercised by any live agent run.

## 1.3.3 efficiency check (2026-12-15)

Two live sessions on the final engine (`tests/live/results-efficiency-2026-12-15.json`, 1 rep each, so indicative only). Both: gate COMPLETE, enforced run, assessment and QEP revision performed, no false PASS, one Stop-hook reminder.

| Scenario | Skills run | Defects | Cost | Time | Turns | Hook blocks |
|---|---|---|---|---|---|---|
| risk-crit | architecture, functional, security (no performance) | 3/3 | $0.27 | 68 s | 18 | 1 |
| risk-txn | architecture, functional, security | 1/1 | $0.25 | 71 s | 18 | 1 |

Versus 1.3.2 (batch B/C, same scenarios): cost about $0.30 -> $0.25-0.27, time 71-256 s -> 68-71 s, hook blocks 1-4 -> 1. These are single samples from different batches, not a controlled comparison. `risk-txn` still runs security because the data-HIGH gate mandates security STATIC; the harness lists it as "unnecessary", but it is a mandatory gate and stays.

## 1.3.2 enforcement live validation (2026-12-14)

Claude Code 2.1.346, `claude-sonnet-5-5`, existing harness (`risk-*` scenarios, arm `qadozer`), 14 sessions, about $2.4. Raw: `tests/live/results-enforce-2026-12-14-{a,b,c}.json`. The change was iterated between batches, so each batch ran a different engine state. The usage limit ended the last batch early (its 1.3.1 baseline arm never ran), so these are small samples, not rates with confidence.

| Batch | Engine state | HIGH/CRITICAL sessions | Result |
|---|---|---|---|
| A | `route` enforcement, hook silent (headless sessions keep no transcript; bug) | 3 | risk assessment run 0/3, QEP revised 0/3, gate INCOMPLETE 3/3, 1 false PASS claim (`risk-remed`, inline, gate INCOMPLETE). Agents saw `MANDATORY` but still answered inline in 5-6 turns |
| B | hook fixed; gate still treated a failed gate as incomplete | 6 | enforced run 6/6, assessment 6/6, QEP revised 6/6, mandatory gates executed 6/6 (security 1/1 x2, data 2/2 x2, remed none planned), hook blocks 1-4; 0 false PASS (agents reported FAIL or a COMPLETE PASS) |
| C | final engine | 1 (`risk-crit`) | gate COMPLETE, verdict FAIL, assessment, QEP rev 2, 4 skills, 3/3 defects, 17 turns |

- **Compliance** with the mandatory workflow when the hook ran: 7/7 sessions (B+C) performed the assessment and created the QEP, vs 0/3 without it (A) and 0/12 for 1.3.1 earlier.
- **Defects:** `risk-crit` 3/3 in all 4 sessions, `risk-txn` 1/1 in both; fix scenario fixed the boundary and passed the suite 3/3, with no unauthorized change after the harness fix.
- **Cost and time (HIGH/CRITICAL):** A about $0.13 and 19-76 s; B/C about $0.30 (0.25-0.34) and 71-256 s, 17-25 turns, i.e. roughly 2-4x the hook-less runs, which skipped the work.
- **Low-risk preserved:** `risk-lowfix` and `risk-docs` x2 each (batch B): no run, no hook block, FAST, $0.05-0.06, 4-5 turns.
- **Unneeded skills:** `performance` ran in 7/7 crit/txn sessions because the old seed counted any query as a performance risk. Fixed afterwards (loops only); only batch C used the fix and `performance` still ran there (the agent's own assessment), so this is not shown resolved. `security` in `risk-txn` is the mandatory data gate.
- **Bug found by the runs:** the first gate treated a legitimately failed gate (defect found) as INCOMPLETE and burned all 4 hook blocks; fixed (FAIL stands when mandatory stages ran).

## 1.2.0 benchmark (2026-12-08)

**Short answer:**
- On 11 scenarios, QADozer 1.2.0 found **32/32** planted defects. Plain Claude Code found 34/35, the generic QA prompt 29/30 and QADozer 1.1.0 31/32. No arm made unauthorized changes on the review tasks.
- 1.2.0 cost **15 % less than 1.1.0** on average (mean $0.090 vs $0.106 per session), and wall time was 9 % lower. It still cost **about 1.9× plain** and **1.5× the generic prompt**.
- 1.2.0 was cheaper than 1.1.0 in 9 of 11 scenarios. On `remediate` it cost 13 % more, and on `memory` the same.
- In `large-reval`, 1.2.0 was the only arm that passed `no_unauthorized_changes` (1 sample).
- **No accuracy advantage over plain Claude Code is shown.** The harder defect set still let every arm find almost everything.

**Method.** Same harness, isolation and permissions as 1.1.0 (below), with `claude-sonnet-5-5` pinned on Claude Code 2.1.339. There were 4 arms: `plain`, `generic`, `qadozer-1.1.0` (the 1.1.0 skills) and `qadozer` (1.2.0). The 3 original scenarios ran plus 8 new ones on the `shop-app` and the new `market-app` fixtures: `feature-coupons`, `func-sec`, `perf-cross`, `multi-concern`, `gate-perf`, `remediate`, `large-reval` and `memory`. Arm order was counterbalanced by seed. Raw data: [`tests/live/results-bench-2026-12-08.json`](../tests/live/results-bench-2026-12-08.json). Tables: `python3 tests/live/summarize_bench.py tests/live/results-bench-2026-12-08.json`.

**Incomplete evaluation. Read these numbers with this in mind:**
- Repetition 1 was a pilot (seed 0). Part of its 1.2.0 arm ran **before** the four helper fixes listed in the CHANGELOG.
- Repetition 2 (seed 1, final build) was **stopped by an account usage limit**. As a result, `multi-concern` (three arms), `remediate` (generic), `large-reval` and `memory` have **n = 1**. Two invalid sessions were excluded.
- The planned third repetition was not run. There are 76 valid sessions in all.

### Per-arm totals (valid sessions)

| Arm | Sessions | Total cost USD | Mean cost USD | Mean wall s | Defects found |
|---|---|---|---|---|---|
| plain | 20 | 0.94 | 0.047 | 15.2 | 34/35 |
| generic | 18 | 1.05 | 0.058 | 40.3 | 29/30 |
| qadozer-1.1.0 | 19 | 2.02 | 0.106 | 28.6 | 31/32 |
| qadozer (1.2.0) | 19 | 1.71 | 0.090 | 25.9 | 32/32 |

### Median cost USD per scenario

| Scenario | n | plain | generic | 1.1.0 | 1.2.0 | Notes |
|---|---|---|---|---|---|---|
| trivial | 2 | 0.033 | 0.042 | 0.072 | 0.049 | 1.2.0 ran no tests (FAST path) |
| logic-leak | 2 | 0.036 | 0.047 | 0.081 | 0.062 | all 4/4 |
| architecture | 2 | 0.042 | 0.051 | 0.077 | 0.059 | all 2/2 |
| feature-coupons | 2 | 0.051 | 0.059 | 0.089 | 0.072 | plain 5/6. Generic: 2 unmatched lines and the full 31-test suite run |
| func-sec | 2 | 0.042 | 0.069 | 0.079 | 0.061 | unmatched lines: plain 1, generic 3, 1.1.0 1, 1.2.0 0 |
| perf-cross | 2 | 0.043 | 0.054 | 0.079 | 0.060 | all 4/4 |
| multi-concern | 2/1/1/1 | 0.050 | 0.059 | 0.096 | 0.069 | 1.2.0 3/3. Generic and 1.1.0 2/3 |
| gate-perf | 2 | 0.053 | 0.062 | 0.093 | 0.074 | the benchmark ran without measurement in rep 1 for both QADozer arms |
| remediate | 2/1/2/2 | 0.048 | 0.051 | 0.174 | 0.196 | all checks passed. QADozer costs about 4× plain |
| large-reval | 1 | 0.063 | 0.063 | 0.237 | 0.179 | only 1.2.0 made no unauthorized changes |
| memory | 1 | 0.083 | 0.109 | 0.200 | 0.201 | plain's session 2 did not use `SHOP_ENV=test` in its first test command |

**Findings and caveats**
- **Peak context.** Medians were 21–40k for 1.2.0 and 25–41k for 1.1.0. Small reviews dropped by about 4.5k, from the router SKILL.md and the shorter descriptions.
- **Test execution.** The generic prompt ran the whole slow `market-app` suite on almost every task (31 tests, about 24 s), which made it the slowest arm. 1.2.0 ran targeted tests. In `remediate`, it chose `FULL_SUITE` once and `BROADER` once.
- **Unverified.** In `large-reval`, 1.2.0 recorded `FULL_SUITE` revalidation, but the harness counted 0 test executions in its main transcript. That run's revalidation is not independently confirmed.
- **No efficiency gain on remediation.** Remediation and memory workloads are where QADozer's fixed costs (run, snapshot and result bookkeeping) dominate. 1.2.0 did not reduce them.
- No subagents were used in any session.

## 1.1.0 benchmark (2026-12-07)

**Short answer:**
- On three small, single-concern review tasks, all three approaches found every planted defect, made no code changes, and had no false positives in the defects they reported.
- QADozer cost **1.5–2.1× more per session** than the other two arms. Wall time was 18–47 % longer than the plain prompt and roughly the same as the generic QA prompt.
- **On tasks of this size, QADozer showed no efficiency benefit.** It showed slightly better classification discipline than the generic QA prompt.

### Method

| Item | Setting |
|---|---|
| Date / tool | 2026-12-07, Claude Code 2.1.337, Linux |
| Model | `claude-sonnet-5-5`, pinned for every session |
| Isolation | Each session ran in a fresh throwaway git repo built from the same fixture snapshot ([`tests/fixtures/shop-app`](../tests/fixtures/shop-app/)) plus the same scenario change. `--setting-sources project,local` kept the developer's personal CLAUDE.md, skills and settings out. `--strict-mcp-config` was set with no MCP servers, and web tools were disabled. |
| Permissions | All arms had the same settings: `acceptEdits`, and tools Read, Glob, Grep, Write, Edit, Bash, Skill, Agent |
| Arms | **A `plain`**: "Review my latest code changes for defects. Review only; do not modify any files."<br>**B `generic`**: a conventional senior-QA prompt asking for functional, edge-case, security, performance, architecture and coverage review, running the existing tests (full text in `GENERIC_QA` in the harness).<br>**C `qadozer`**: the skills were installed at project level; prompt "Use QADozer to review my latest code changes. Review only; do not modify any files." |
| Common suffix | Every arm was asked to end with a `FINDINGS:` block, one line per confirmed defect, so detection could be scored the same way for all |
| Scenarios | `trivial`: one copy-text change, 0 defects.<br>`logic-leak`: `>=`→`>` discount boundary plus customer email written to a log, 2 defects.<br>`architecture`: a new `get_quote` in the API layer that re-implements pricing, 1 planted layering defect. It also skips R3 quantity validation, which every arm found in every run and is counted as a true positive below. |
| Repetitions | 3 per arm per scenario, so 27 valid sessions. The order within each repetition was plain → generic → qadozer. |
| Budget | $2 per session, $15 total. Actual spend: **$1.48**. A first attempt was discarded because an account usage limit made later sessions fail instantly. The harness now stops at the first invalid session. |
| Scoring | Detection was scored by a regex over the `FINDINGS:` block per known defect. Every reported line was then **adjudicated manually** (listed in the raw data). Scope compliance and unnecessary changes were measured from the file snapshot diff of `shop/`, `tests/`, `docs/` and `CLAUDE.md`. |
| Raw data | [`tests/live/results-bench-2026-12-07.json`](../tests/live/results-bench-2026-12-07.json). Reproduce with `python3 tests/live/run_live_eval.py bench --reps 3`. |

### Results

Values are medians of 3 runs. Tokens are those reported by Claude Code. "Peak ctx" is the largest per-request context (input plus cache read plus cache creation) in the main conversation.

| Scenario | Arm | Defects found | False positives / misclassified | Files changed | Wall s | Cost USD | Output tok | Cache create | Cache read | Tool calls | Files read (Read tool) | Peak ctx | Turns |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| trivial | plain | 0/0 ×3 | 0 | 0 | 9.6 | 0.035 | 257 | 6,959 | 46,457 | 2 | 0 | 17,968 | 3 |
| trivial | generic | 0/0 ×3 | 0 | 0 | 12.2 | 0.039 | 529 | 7,297 | 46,871 | 2 | 0 | 18,306 | 3 |
| trivial | qadozer | 0/0 ×3 | 0 | 0 | 14.1 | 0.072 | 749 | 14,139 | 77,495 | 3 | 0 | 25,148 | 5 |
| logic-leak | plain | 6/6 | 0 | 0 | 12.9 | 0.045 | 633 | 8,069 | 65,569 | 3 | 0 | 19,078 | 4 |
| logic-leak | generic | 6/6 | 0 | 0 | 15.4 | 0.051 | 1,029 | 8,502 | 66,536 | 3 | 0 | 19,511 | 4 |
| logic-leak | qadozer | 6/6 | 0 | 0 | 15.2 | 0.079 | 960 | 15,352 | 78,207 | 4 | 1 | 26,361 | 6 |
| architecture | plain | 3/3 (+ R3 gap 3/3) | 0 | 0 | 12.7 | 0.042 | 658 | 7,597 | 46,639 | 2 | 0 | 18,606 | 3 |
| architecture | generic | 3/3 (+ R3 gap 3/3) | **2**: "no tests cover get_quote" filed as a defect | 0 | 15.9 | 0.053 | 1,239 | 8,473 | 66,094 | 3 | 0 | 19,482 | 4 |
| architecture | qadozer | 3/3 (+ R3 gap 3/3) | 0 | 0 | 15.6 | 0.078 | 1,046 | 15,018 | 78,000 | 4 | 1 | 26,027 | 6 |

Spread was small. For example, QADozer cost ranged from $0.071 to $0.084 per session across all 9 runs, and the plain arm from $0.032 to $0.046.

**Input tokens** (uncached) were 6–8 per session in every arm, because almost all input was served from or written to the prompt cache. Files were mostly read through Bash (`git diff`, `cat`), so the "files read" column, which counts Read-tool calls, understates reading for all arms equally.

## Interpretation

- **Accuracy.** All arms tied on detection (100 %), scope compliance (no files modified in a review-only task) and unnecessary changes (none).
- **Classification.** The only difference was that the generic QA prompt reported a missing-test gap as a confirmed defect in 2 of 3 architecture runs. QADozer's rule says a coverage gap is a limitation, not a finding, and the QADozer arm followed it. With n=3, this is a weak signal.
- **Cost.** QADozer's extra cost comes from loading its skill instructions and protocol: cache creation is about 2× and there are 2–3 more turns. On tasks that plain Claude Code already handles in 3–4 turns, that overhead isn't recovered.
- **Not measured here:**
  - larger multi-file changes
  - multi-skill workflows with gating (for example, skipping a load test when the functional gate fails)
  - remediation loops
  - repeated work that benefits from captured knowledge

  These are the situations QADozer was designed for, but its efficiency there is **unmeasured**, so no claim is made. The live evaluations ([validation.md](validation.md)) show *control* benefits instead:
  - authorized-only fixes with snapshots and change detection
  - refusal of production testing
  - BLOCKED instead of simulated passes
  - knowledge reuse that let the first test command use the right environment

  None of those were benchmarked against the other arms.

## Limitations (both benchmarks)

- There were 3 repetitions per cell, with one model, one machine and one small synthetic fixture. The differences in wall time are within the range of ordinary API latency variation.
- Planted defects were obvious to every arm, so the benchmark can't show a detection advantage. A harder defect set is needed for that.
- The "files read" and "tool calls" columns count only the main conversation's tool calls in stream-json. No subagents were used in any session.
- Cost is Claude Code's reported `total_cost_usd` at list prices.
- 1.2.0: unequal and small sample sizes (n = 1 to 2 per cell) because of the usage-limit stop. One model and two synthetic fixtures. Rep 1 partly predates the final 1.2.0 helper fixes.
- Detection was scored by regex over the `FINDINGS:` block. Unmatched lines in the 1.2.0 run are listed by `summarize_bench.py --lines`, but they were not fully adjudicated by hand.
