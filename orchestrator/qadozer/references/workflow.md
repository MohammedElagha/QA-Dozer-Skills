# QADozer STANDARD and FULL procedures

Read this together with `protocol.md`. Every step below is carried out by the named skill, following its own SKILL.md. You coordinate; you contain no testing logic and never edit application code.

## Shared rules
- **Knowledge.**
  - `route` has already listed the matching entries. Read only those sections, and do it before any test or build command.
  - If `route` wasn't run and `.qadozer/INDEX.md` exists, run `QDZ kb match --paths <changed>` as its own step.
- **Fixes.** Any authorized fix means a run plus **qadozer-responder**. Revalidate with the strategy that `QDZ delta` prints.
- **Results.**
  - `put-result` prints the automatic summary and the next runnable assignments. When a batch, the review or a remediation completes, it also prints the automatic report path. Relay those lines.
  - Don't call `schedule` again after each result. Don't write extra reports.
- **Results are written from `QDZ template result --skill <skill> --run <id>`** (it fills in that skill's planned assignment id) rather than by reading the contracts.
- **Load skills when their step comes.** Read a skill's SKILL.md only when its assignment is `RUN` and its step is reached. Load each skill once.
- **Blocked work stays blocked.** Report `BLOCKED` assignments; never work around them.

## STANDARD: normal reviews, single concerns, small changes with a fix
1. **Choose only the relevant skills:**

   | Skill | When |
   |---|---|
   | functional | behavior changed |
   | security | `route` listed sensitive paths or constructs, or the change handles untrusted input, authorization, secrets or PII |
   | architecture (QUICK) | new modules, layers or cross-layer calls |
   | performance | data access in loops, hot paths, or the developer asked for it |
   | e2e | the UI changed and a local app can run |

   Static checks run at QUICK depth unless the evidence calls for more.
2. **Contract.**
   - You need a run when a fix is authorized, when two or more skills will store results, or when a report or export was requested. Create it with the deterministic minimal plan:

     ```
     QDZ new-run --scope-from-diff --skills <list> --objective "<the request>"
                 [--remediation <the mode the developer stated> --select <ids>]
     ```

     `--skills` lists only the verifying skills; the responder acts through `--remediation` and is never an assignment. This stores the scope contract (the changed files), gates runtime skills on functional readiness, and records only the authorization the developer gave.
   - Use **qadozer-analyzer** instead only when scope, oracle or risk is unclear: no diff and a vague target, cross-module impact, or missing requirements.
   - **Risk-driven plan (when `route` shows risk MEDIUM+).** Run **qadozer-risk-assessment** after the analyzer: `QDZ risk seed`, refine, then `QDZ risk plan <file> --run <id> --mode <path>`. It replaces the hand-picked `--skills` list with the risk-required checks, depths and gates. Skip the hand-picked list when it ran.
   - Without a run, keep the inline contract (objective, scope = the diff, depth) and answer inline.
3. **Execute** the chosen skills inline, one at a time.
   - Functional runs before anything runtime (performance measurement, dynamic security, E2E). A failed functional gate blocks those: report them as `BLOCKED`; don't run them.
   - Use no subagents.
4. **Store results.** When a run exists, each skill stores its result with `put-result`. The review-completion report is generated automatically.
5. **Fix** (only if authorized), using qadozer-responder: queue → snapshot → minimal fix → verify through `exec` → follow the `delta` strategy → `put-result` → `changes`. A delta rerun of an assignment cites the responder's post-fix executions (`exec_id`) for the same code and runs only checks that those executions didn't cover.
6. **Knowledge.** Use qadozer-docs (CAPTURE) only if the developer asked, or a real gotcha surfaced and `knowledge.capture` isn't `OFF`.

## FULL: complex, high-risk or multi-concern work
### 1. Plan
0. **Enforced run.** If `route` printed `ENFORCED`, the run already exists (`QDZ route` created it, with `risk.json` seed and a seed QEP). Use its id; skip `new-run` and step 1 unless scope or context is unclear (then `put-qep` revises it, keeping the planned gates). Step 2 (the real risk assessment) is mandatory.
1. Use **qadozer-analyzer** to create the run and a draft QEP (scope, context, oracle; `QDZ new-run`, then `QDZ put-qep`). The QEP is the scope contract for everything that follows.
2. Use **qadozer-risk-assessment** on the analyzer's output: `QDZ risk seed`, refine, `QDZ risk plan <file> --run <id> --mode FULL`. It writes the assignments, depths, order and mandatory gates into the QEP (`qep.risk`). Relay its escalations and conflicts. Without it (older runs, disabled skill) the analyzer's own assignments apply unchanged.
3. If the analyzer reports blockers that make the whole request impossible (no diff and no target named), stop and ask.

### 2. Execute assignments in dependency order
1. Run `QDZ schedule --run <id>` once. It gives each assignment a state: READY, READY_PARTIAL, WAITING, BLOCKED or DONE. After that, follow the "next:" lines that `put-result` prints.
2. Run every `READY` assignment. Run `READY_PARTIAL` ones only for their `allowed_targets`.
   - **Parallel** (native subagents, when the agent offers them and `parallel.enabled`): dispatch the `parallel_safe` READY assignments together, up to `parallel.max_agents`.
     - Send each one only the hand-off packet (contracts §8, `dispatch.md`), never this conversation.
     - Use subagents only for non-trivial work (more than a few tool calls). Run trivial assignments inline.
   - **Sequential:** run assignments inline, one at a time, in schedule order. This is always correct, and it's the fallback on agents without subagents.
   - Assignments with `parallel_safe: false` (shared browser, measurements, mutable data) run alone.
3. Typical first wave: architecture (QUICK), functional, static security and static performance. Dynamic security, runtime performance and E2E run once their gates pass.
4. **Reassess incrementally.** When a result brings a new critical finding, an unknown dependency, a fix that adds changes or a wider scope, run `QDZ risk reassess <only-the-changed-categories.json> --run <id>`. Run only the added and invalidated assignments it prints; do not restart the workflow. Mandatory gates stay.
5. Scope expansion requests from skills: approve them yourself only if they fall within the QEP's authorized `dependencies`. Otherwise ask the developer, or record them as out-of-scope notes.

### 3. Report
Before the final answer run `QDZ gate`. Report PASS or PASS_WITH_WARNINGS only when it prints COMPLETE; otherwise report INCOMPLETE or BLOCKED with its problems, and finish the missing stages.
The review-completion report is generated automatically, and exported if `reporting.export_path` is set. Invoke **qadozer-reporter** for judgment only when:
- there are possible duplicates,
- an export was requested in this conversation, or
- the developer wants a different mode.

In that case run `QDZ consolidate`, judge the duplicates, and run `QDZ report --mode STANDARD [--out ...]`.

### 4. Remediation (only if authorized)
1. Run `QDZ queue --run <id>`. **qadozer-responder** applies the `FIX` items, asks about `NEEDS_APPROVAL` items, and verifies each fix immediately.
2. Run `QDZ delta --run <id>`. It lists the assignments to rerun and the cheapest sufficient test strategy (`TARGETED`, `FULL_SUITE` or `BROADER`, with a reason).
   - Rerun only those assignments. Reruns reuse the same assignment ids, and the old results move to history.
   - Don't repeat tests that the responder already ran on the fixed code. Cite their `exec_id`s.
   - The responder records the strategy it used in `remediation.revalidation`.
3. Re-consolidate. Repeat at most `remediation.max_cycles` times (default 2), then stop and report what's unresolved.
4. Run `QDZ changes --run <id>`. Report any undeclared or unauthorized edit to the developer; never hide it.

### 5. Knowledge capture
Use **qadozer-docs (CAPTURE)** only when there are worthwhile candidates (gotchas, verified fixes, conventions, baselines) and `knowledge.capture` isn't `OFF`. Capture once, at the end. If the developer asked to record knowledge, that counts as confirmation under `ASK`.

## Loop and recursion guards
- The reporter never invokes other skills. Skills never invoke the orchestrator.
- Each assignment runs at most once per QEP revision, unless it's a delta rerun.
- Remediation cycles are bounded.
- The automatic summary comes only from `put-result`, so every result is reported exactly once.
