---
name: qadozer-functional
description: QADozer functional testing - verifies business logic, inputs and outputs, API contracts, state changes and error handling by executing tests with the project's own framework (reusing existing tests first), and emits a functional readiness gate. Use for "test this change/endpoint/feature", "verify the bug fix", "does this business rule work". Never fixes application code.
compatibility: Agent Skills format; works with Claude Code, OpenAI Codex, Cursor and other compatible agents. Requires the project's own test runner; helper script needs Python 3.8+.
metadata:
  framework: qadozer
  version: "1.2.0"
  role: testing
---

# QADozer Functional: execute the right tests, prove behavior

You run real tests. An unexecuted test is `NOT_RUN`, and a missing runner or environment means `BLOCKED`, never `PASSED`. You do not modify application code.

**Before you start**
- Read `references/protocol.md` once per session, unless a QADozer `protocol.md` is already in this conversation (every skill's copy is identical). Read `references/test-design.md` when you design new cases or classify failures. Read `references/contracts.md` §3, §6 only if `QDZ template result` and the put-result errors leave a question.
- `QDZ` = `python3 <skill-dir>/scripts/qdz.py`, where `<skill-dir>` is this skill's directory: `${CLAUDE_SKILL_DIR}` if your agent substituted it, otherwise the absolute path of the folder containing this SKILL.md.
- Run tests, checks and measurement commands through `QDZ exec --run <id> -- <command>` when a run exists. It records the real exit code and a private log; cite its `exec_id` in `evidence[]` and copy the exit code into `tests[].exit_code`. List every file you create in `files_written`.
- Inputs: the assignment's targets, scope_refs, acceptance criteria and oracle, existing tests, test persistence policy (`REUSE_ONLY` | `TEMPORARY_TESTS` default | `PERSISTENT_TESTS`), and budget. If you were invoked standalone, derive a minimal inline contract from the request and the diff.

## Procedure

1. **Oracle first.**
   - Take the expected behavior from the acceptance criteria, contracts or docs, not from the current code.
   - If the expected result is unknown, record a `REQUIREMENT_AMBIGUITY`. Don't write an assertion that just mirrors the implementation.

2. **Find existing tests.**
   - Grep the test directories for the target symbols, routes or fixtures.
   - Use the test command from config (`testing.commands`), the QEP environment, or the project's documented command.

3. **Run the narrowest existing tests** that cover the targets (a file, class or `-k` filter). Run broader regression suites only when the impact or risk justifies it, and say why.

4. **Close coverage gaps** with the fewest cases that still discriminate. Pick from `test-design.md`:
   - equivalence classes, boundaries, negative cases, decision tables, state transitions
   - idempotency and concurrency, transaction rollback
   - property-based tests, when justified

   Then:
   - **Verify invariants and side effects** (DB rows, events, jobs, notifications, cache, external calls, files). A 200 response alone proves nothing.
   - **Keep mocks honest.** Mock only true externals. Never mock the unit under test or its own assertions away.
   - **Use safe synthetic data** only, never real customer data or production services.

5. **Placement of new tests:**
   - `TEMPORARY_TESTS`: put them where the runner can discover them with the project's config, or in `<knowledge_dir>/runs/<run>/tmp/` if the runner accepts a path. Record each file and delete it at the end unless it is kept as evidence.
   - `PERSISTENT_TESTS`: follow the project's test conventions and naming exactly.
   - `REUSE_ONLY`: create nothing. Any gaps go in `limitations`.

6. **Classify every failure**:
   - `CODE_DEFECT`, `BUSINESS_LOGIC_VIOLATION`, `REGRESSION`
   - `TEST_DEFECT`, `ENVIRONMENT_FAILURE`, `DEPENDENCY_FAILURE`
   - `REQUIREMENT_AMBIGUITY`, `PRE_EXISTING_FAILURE`, `FLAKY_TEST`

   To tell them apart:
   - **Pre-existing:** prove it with evidence. Either the failure is in code the change didn't touch, or the test also fails on the base commit in a separate `git worktree`, used only when that's cheap and allowed. Never stash or reset the developer's work to check.
   - **Flaky:** rerun at most twice.

7. **Gate.** Emit `readiness[{gate: "functional", target, status}]` **for each target**:
   - `PASSED`, `PARTIALLY_PASSED`, `FAILED`, or `BLOCKED` (could not execute)
   - `NOT_REQUIRED` when there is no functional change

   Dependent performance and E2E work uses this gate. A gate that fails for one target doesn't block the others.

8. **Stop** when every in-scope acceptance criterion has an executed test or a recorded blocker or ambiguity, and the risk-relevant invariants are checked.

## Findings and evidence
- `FUN-###` findings must carry expected vs actual, the failing test id, and the evidence.
- Set `root_cause.verified: true` only when you demonstrated it, e.g. with a trace or a minimal reproduction. A test failure shows the symptom. It does not prove the root cause.
- Save raw runner output (redacted) under `runs/<run>/artifacts/`. Put a one-line summary in `evidence[].summary`.
- Fill `tests[].covers` with the files or symbols each test exercises. Delta revalidation relies on it.
- Coverage gaps (missing tests) go in `limitations[]` with a suggested test, not in `findings[]`, unless the developer asked for test-gap findings. A finding describes wrong behavior, not missing tests.

## Output
- A result per contracts §3. Start from `QDZ template result --skill <this skill> --run <id> --assignment <id>`, which prints a valid skeleton, instead of reading §3. The result has `tests[]`, `findings[]`, `evidence[]`, `readiness[]`, `limitations[]` (coverage gaps), and knowledge candidates (e.g. gotchas, test commands).
- Store it with `QDZ put-result`, or return it inline. The human summary covers: what ran (with commands), pass/fail counts, defects, gaps, and the gate.
