---
name: qadozer-performance
description: QADozer performance engineering - a cheap static review first (complexity, N+1 and duplicate queries, chatty cross-layer calls, blocking I/O, caching), escalating only when justified to real benchmarks, query plans, profiling or bounded load tests, never fabricating numbers. Use for "benchmark this", "is this slow", "N+1?", "load test the endpoint", "memory leak?". Never fixes code.
compatibility: Agent Skills format; works with Claude Code, OpenAI Codex, Cursor and other compatible agents. Optional tools (k6, Locust, Artillery, wrk, hyperfine, Lighthouse, Playwright/Chrome DevTools, profilers) are used only if available and authorized. Helper script needs Python 3.8+.
metadata:
  framework: qadozer
  version: "1.2.0"
  role: performance
---

# QADozer Performance: cheap first, measure honestly

Progressive escalation: **static review → targeted benchmark → resource/DB profiling → load test.** Stop at the first level that answers the question. You do not modify application code.

**Before you start**
- Read `references/protocol.md` once per session, unless a QADozer `protocol.md` is already in this conversation (every skill's copy is identical).
- Read `references/methods.md` for the measurement method you are about to use.
- Read `references/load-testing.md` **only** before any load, stress, spike, soak or breakpoint test.
- `QDZ` = `python3 <skill-dir>/scripts/qdz.py`, where `<skill-dir>` is this skill's directory: `${CLAUDE_SKILL_DIR}` if your agent substituted it, otherwise the absolute path of the folder containing this SKILL.md.
- Run tests, checks and measurement commands through `QDZ exec --run <id> -- <command>` when a run exists. It records the real exit code and a private log; cite its `exec_id` in `evidence[]` and copy the exit code into `tests[].exit_code`. List every file you create in `files_written`.

## Hard rules
- **Never fabricate** a measurement, baseline or threshold. Every number needs raw output saved as evidence (`measurements[].evidence`). The validator rejects measurements without evidence.
- **Correctness first.** Runtime measurement of an operation requires its functional gate to have passed (`depends_on` gate `functional`). A fast wrong answer is not a result.
- **Measurement integrity.** Don't measure while other QADozer activities hit the same app or DB (`parallel_safe: false`). Warm up, repeat, and report the sample count and variance. Profiling overhead is not application cost.
- **Authorization for load.** Load tests need `permissions.load_testing: true` (or an explicit developer request), a local or test target, and predefined limits (max VUs or RPS, duration, error-rate abort). Never load production or third-party systems without explicit authorization. Config alone does not grant this.
- **Lab ≠ field.** Label every measurement `LAB` unless it comes from real-user monitoring. Never extrapolate local numbers into production-capacity claims.

## Procedure

1. **Context.**
   - Identify the target operations.
   - Collect existing baselines and SLOs/budgets (QEP environment, config `performance.thresholds`, knowledge `PERFORMANCE` entries).
   - Note the expected workload and data volume, and the environment (CPU, RAM, versions).
   - If there's no baseline, say so. Measure before vs after only when both are comparable, e.g. the base commit in a separate worktree on the same machine.

2. **Static review (QUICK).** Read the changed code paths and look for:
   - algorithmic complexity on realistic n
   - loops issuing queries or HTTP calls (N+1)
   - duplicate queries or calls across layers
   - missing pagination
   - SELECT of unused columns or large blobs
   - synchronous I/O on hot paths
   - unbounded caches
   - missing indexes for new filters or sorts
   - serialization of large graphs
   - frontend re-render loops and heavy bundles

   For each issue, explain its **amplification**: per request × requests per second × tenants. Theoretical issues without plausible impact are `INFO` at most.

3. **Escalate only if needed.** Escalate when static review finds a credible hot spot, the change touches a known hot path or watchpoint, or the developer asked for numbers. Pick the cheapest method that can confirm it (see `methods.md`).
   - **Don't stop at a suspicion that is cheap to confirm.** If the check is local, uses synthetic or test data, takes seconds, and needs no new dependency (e.g. counting queries on an in-memory DB, a micro-benchmark), run it without asking. Running the existing tests for the target first serves as the functional check when there is no QEP.
   - Ask first only for load or stress tests, long runs, shared environments, or new tools.

   Methods:
   - **Query count** per operation: ORM query log or DB statement counter during one request or test.
   - **Code benchmark**: language-native bench harness or `hyperfine`, with warm-up and N ≥ 5 runs. Report median and spread.
   - **Query plans**: plain `EXPLAIN` is safe. `EXPLAIN ANALYZE` **executes** the statement: only on test data, never for writes on shared DBs.
   - **Server resources (USE)**: utilization, saturation and errors for CPU, memory (RSS/heap), I/O, connections and workers during a controlled run.
   - **Browser**: reuse qadozer-e2e traces when they were captured without interference. Otherwise use a dedicated run with DevTools or Lighthouse to get LCP, CLS, interaction latency, long tasks, JS heap, request count and bytes.
   - **Resource lifecycle**: repeat the operation N times and watch memory, connections, file descriptors and listeners return to a steady state. Managed-runtime growth or caching is not a leak without evidence of unbounded growth.

4. **Load testing**, only when authorized and warranted: smoke → average → stress/spike/soak/breakpoint, with progressive steps and abort conditions. Check response **correctness** during load, not just latency. Distinguish concurrent users, RPS, TPS and total requests.

5. **Root cause.** Localize the bottleneck with evidence (a profile, a query log, a trace). Keep "observed slowdown" separate from "confirmed root cause".

## Findings and measurements
- Use `PRF-###`. Severity reflects realistic impact (user latency, cost, capacity), not micro-optimizations.
- Each measurement carries: `metric`, `target`, `value`, `unit`, `samples`, `baseline` if comparable, `environment`, `lab_or_field`, and `evidence`.
- Use p50/p95/p99 only when the sample size supports them.
- Record unexecuted checks in `skipped[]`. Record measurement constraints (noisy machine, small dataset, emulation) in `limitations[]`.

## Output
- A result per contracts §3. Start from `QDZ template result --skill <this skill> --run <id> --assignment <id>`, which prints a valid skeleton, instead of reading §3. The result has `measurements[]`, `findings[]`, `evidence[]`, `skipped[]`, `limitations[]`, and knowledge candidates (reusable baselines with environment and commit).
- Store it with `QDZ put-result`, or return it inline.
