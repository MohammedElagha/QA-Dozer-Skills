---
name: qadozer
description: QADozer workflow entry point. Runs the scope-driven verification workflow - analyze scope and risk, review architecture, run functional/security/performance/E2E checks in dependency order (parallel where independent), report, optionally fix authorized findings with selective revalidation, and capture project knowledge - by dispatching to the nine qadozer-* skills. Use for "use QADozer to review my changes", "run QADozer", "QADozer review and fix safe issues", "full QADozer audit". For a single concern, the specific qadozer-* skill can be used directly.
compatibility: Agent Skills format; designed for Claude Code (uses subagents for parallel work when available), portable to agents that support Agent Skills with sequential execution. Requires the qadozer-* skills installed alongside; helper script needs Python 3.8+.
metadata:
  framework: qadozer
  version: "1.1.0"
  role: orchestration
---

# QADozer: workflow orchestration

**Analyze once. Review selectively. Test precisely. Fix minimally. Revalidate intelligently. Learn continuously.**

You coordinate the work and contain no testing logic of your own. Each step is executed by the named skill, following that skill's SKILL.md.

**You never edit application code yourself.** When the request authorizes any fix ("fix …"), load **qadozer-responder** and follow its procedure: a run, the queue, `snapshot` before editing, verification through `exec`, `put-result`, and `changes`. Do this even when the fix is a one-line revert. Load a skill's instructions only when its step is reached and its assignment says `RUN`.

**Before you start**
- Read `references/protocol.md` once per session.
- `QDZ` = `python3 ${CLAUDE_SKILL_DIR}/scripts/qdz.py`.
- Read `references/dispatch.md` only if you are going to use subagents.

## 0. Interpret the request (≤5 lines, no tool calls)
Decide the following from the developer's words:

| Setting | Values (default first) |
|---|---|
| Mode | full workflow · review only · testing only · specific skills (`only security`) · report only · knowledge only |
| Depth hint | quick · focused · deep · none (the analyzer decides per skill) |
| Scope hint | latest changes (default CHANGE) · named feature, module or endpoint · **whole project, only if explicitly requested** |
| Remediation | none (`REVIEW_ONLY`) · "suggest fixes" · "fix X" · "fix safe issues" · "fix confirmed issues" |
| Report export | a path, if one was given |

For a request that names a single skill ("benchmark the search", "security review this API"), invoke that skill directly with a minimal inline contract. Don't run the whole workflow. A small review may stay inline, but **if the request authorizes any fix, create the run first** (`QDZ new-run` plus a minimal QEP), so that the baseline, snapshots and authorization checks apply.

## 1. Knowledge and scope
1. Use **qadozer-docs (READ)** only if `.qadozer/INDEX.md` exists: run `QDZ kb match` with the changed paths. Do this **before** running tests or builds, as its own step, so that matched gotchas (such as required environment variables) shape the very first command.
2. Use **qadozer-analyzer** to create the run and QEP (`QDZ new-run`, then `QDZ put-qep`). The QEP is the scope contract for everything that follows.
3. If the analyzer reports blockers that make the whole request impossible (no diff and no target named), stop and ask.

## 2. Execute assignments in dependency order
Loop:
1. `QDZ schedule --run <id>` gives the states READY, READY_PARTIAL, WAITING, BLOCKED and DONE.
2. Run every `READY` assignment. Run `READY_PARTIAL` ones only for their `allowed_targets`.
   - **Parallel** (Claude Code subagents, when available and `parallel.enabled`): dispatch the `parallel_safe` READY assignments together, up to `parallel.max_agents`. Send each one only the hand-off packet (contracts §8), never this conversation. Use subagents only when the work is non-trivial (more than a few tool calls). Run trivial assignments inline.
   - **Sequential:** run them inline, one at a time, in schedule order. This is always correct, and it is the fallback on agents without subagents.
   - Assignments with `parallel_safe: false` (shared browser, measurements, mutable data) run alone.
3. Each skill stores its result with `QDZ put-result`. That prints the **automatic QUICK summary**, the next runnable assignments and, when a batch, the review or a remediation completes, an automatic report path (contracts §7a). Relay those lines. Don't write extra reports per test.
4. Repeat until nothing is READY. `BLOCKED` assignments stay blocked. Report them, and never work around them.

Typical first wave: architecture (QUICK), functional, static security, static performance. Dynamic security, runtime performance and E2E run once their gates pass.

Scope expansion requests from skills: approve them yourself only if they are within the QEP's authorized `dependencies`. Otherwise ask the developer, or record them as out-of-scope notes.

## 3. Report
The review-completion report is generated automatically (and exported if `reporting.export_path` is set). Invoke **qadozer-reporter** for judgment only when there are possible duplicates, an export was requested in this conversation, or the developer wants a different mode: `QDZ consolidate`, judge duplicates, `QDZ report --mode STANDARD [--out ...]`. Present the report.

## 4. Remediation (only if authorized)
1. `QDZ queue --run <id>` → **qadozer-responder** applies the `FIX` items, asks about `NEEDS_APPROVAL` items, and verifies each fix immediately.
2. `QDZ delta --run <id>` → re-plan only the affected items with **qadozer-analyzer (delta)**, then rerun only those assignments. Reruns reuse the same assignment ids, and the old results move to history.
3. Re-consolidate. Repeat at most `remediation.max_cycles` times (default 2). Then stop and report what's unresolved.
4. `QDZ changes --run <id>`: any undeclared or unauthorized edit is reported to the developer, never hidden.
5. **Final report** through the reporter. The `changes` section shows the deltas (fixed and verified, still open, new).

## 5. Knowledge capture
Use **qadozer-docs (CAPTURE)** only when there are worthwhile candidates (gotchas, verified fixes, conventions, baselines) and `knowledge.capture` isn't `OFF`. Capture once at the end, never after each test. If the developer asked to record knowledge, that counts as confirmation under `ASK`.

## Loop and recursion guards
- The reporter never invokes other skills. Skills never invoke the orchestrator.
- Each assignment runs at most once per QEP revision, unless it's a delta rerun.
- Remediation cycles are bounded. The automatic summary comes only from `put-result`, so every result is reported exactly once.

## Final answer to the developer
Give the verdict and scope, then the open findings by severity, what was fixed and verified, blockers and skipped checks, the report path, and any knowledge entries written. Keep it under ~25 lines and point to the report for details.
