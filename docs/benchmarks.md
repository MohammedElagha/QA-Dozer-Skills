# Comparative benchmark

QADozer's goal is efficient testing and review **without sacrificing accuracy**. This page records an actual comparison. It does not claim any advantage the data doesn't show.

**Short answer:**
- On three small, single-concern review tasks, all three approaches found every planted defect, made no code changes, and had no false positives in the defects they reported.
- QADozer cost **1.5–2.1× more per session** than the other two arms. Wall time was 18–47 % longer than the plain prompt and roughly the same as the generic QA prompt.
- **On tasks of this size, QADozer showed no efficiency benefit.** It showed slightly better classification discipline than the generic QA prompt.

## Method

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

## Results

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

## Limitations of this benchmark

- There were 3 repetitions per cell, with one model, one machine and one small synthetic fixture. The differences in wall time are within the range of ordinary API latency variation.
- Planted defects were obvious to every arm, so the benchmark can't show a detection advantage. A harder defect set is needed for that.
- The "files read" and "tool calls" columns count only the main conversation's tool calls in stream-json. No subagents were used in any session.
- Cost is Claude Code's reported `total_cost_usd` at list prices.
