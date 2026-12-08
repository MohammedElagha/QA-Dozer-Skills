# Comparative benchmark

QADozer's goal is efficient testing and review **without sacrificing accuracy**. This page records an actual comparison. It does not claim any advantage the data doesn't show.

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
