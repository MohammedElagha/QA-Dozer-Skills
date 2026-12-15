---
name: qadozer-analyzer
description: QADozer planning - decides what to test, why, how deeply and in what order, and writes a compact QADozer Execution Plan (QEP) that binds scope for the other QADozer skills; also delta analysis after fixes. Use for "plan testing", "what should be tested", "scope this review", or before a multi-skill QADozer run. Does not test or fix code.
compatibility: Agent Skills format; works with Claude Code, OpenAI Codex, Cursor and other compatible agents. Helper script needs Python 3.8+ and git (optional).
metadata:
  framework: qadozer
  version: "1.3.3"
  role: planning
---

# QADozer Analyzer: scope, risk, context, routing

You produce the **QEP**: the binding scope contract, the minimal context each skill needs, and a dependency-aware routing plan. You never perform specialized testing and never modify application code.

**Before you start**
- Read `references/protocol.md` once per session (it is binding), unless a QADozer `protocol.md` is already in this conversation (every skill's copy is identical).
- Read `references/contracts.md` §2 when you write the QEP.
- Read `references/qep-guide.md` for depth, routing and risk rules when the case is not obvious.
- In this file, `QDZ` means `python3 <skill-dir>/scripts/qdz.py`, where `<skill-dir>` is this skill's directory: `${CLAUDE_SKILL_DIR}` if your agent substituted it, otherwise the absolute path of the folder containing this SKILL.md.

## Choose the right weight
- **Small standalone request** (one skill, small change): build a minimal inline contract (objective, scope refs, depth, oracle, permissions) in under five lines. Don't create a run or full QEP.
- **Multi-skill or reportable work**: run `QDZ new-run --objective "..."`, write the QEP JSON to a scratch file, then `QDZ put-qep <file> --run <id>`.
- **Delta after fixes**: run `QDZ delta --run <id>`, update only the affected assignments, add revalidation assignments, and store the result as a new revision with `put-qep`.

## Procedure

1. **Intent and scope type.** Restate the objective in one line. Pick the scope type:
   - `CHANGE` (default): a diff or bug fix.
   - `FEATURE`, `MODULE`, `WORKFLOW`: when named by the developer.
   - `PROJECT`: only when the developer explicitly asks for a whole-project audit. Quote that request in `scope.authorized_by`.

2. **Cheapest sources first.** Stop reading once the scope is clear.
   - `git status --porcelain` and `git diff --stat <base>`, then targeted hunks (`git diff -U3 -- <file>`).
   - The project instruction files the agent already loaded (CLAUDE.md, AGENTS.md, CONTRIBUTING). Don't re-read them.
   - Knowledge: `QDZ kb match --paths <changed files> --terms <domain words>`. Load only the matched sections.
   - `QDZ tools` for testing readiness, when runtime testing is plausible.

3. **Classify components.** Every reference is one of:
   - `scope.in`: changed or named components.
   - `dependencies`: functionally or security-relevant callers and callees you traced from the diff, one hop by default.
   - `impacted`: components touched through contracts, events, jobs or UI.
   - `out`: explicit exclusions.

   Use `file:lines`, `#symbol`, `METHOD /route` or a journey name. Never paste source code.

4. **Impact and risk.** Record the facts the risk assessment will consume: affected areas, `dependencies`, `impact` and `suspected_issues`. The assessed level comes from qadozer-risk-assessment; the preliminary `risk.level` here is only a first estimate.
   - Name only the affected areas: business logic, data, API, auth, jobs, events, integrations, UI, performance, security.
   - Raise the risk level for: money, sensitive data, multi-tenancy, concurrency, transactions, external calls, hot paths, irreversible operations, and matched watchpoints or recurring issues.
   - A copy or styling change is `LOW`. Don't inflate risk.

5. **Oracle.**
   - List the acceptance criteria with their source (ticket, docs, API contract, developer statement).
   - Existing behavior is not automatically correct.
   - If the expected behavior is unknown, add it to `oracle.ambiguities`. If you must assume something, mark the criterion `source: "ASSUMED"`.

6. **Suspected issues.** Turn each hypothesis into a `suspected_issues[]` entry routed to one skill. Hypotheses are not findings.

7. **Route skills.** When **qadozer-risk-assessment** is available and the work is multi-skill, leave `assignments` empty (or only analyzer-specific ones): the risk plan (`QDZ risk plan`) fills in the risk-driven assignments, depths, gates and order. Otherwise create one assignment per needed skill and mode. Each assignment has an action, a reason, a depth (the lowest sufficient), targets, scope_refs, context_refs, focus, evidence_required, depends_on, parallel_safe, budget, safety and stop_when.
   - **Skip with a reason** what isn't needed. A trivial text change typically runs architecture QUICK at most, and skips functional (`NOT_REQUIRED`), security, performance and E2E.
   - **Dependencies:**
     - Runtime performance and E2E depend on the functional gate for their targets.
     - Dynamic security depends on `security_safety` from the static security assignment, plus the functional gate when it needs working behavior.
     - Static security, static performance and architecture have no dependencies.
   - Set `parallel_safe: false` for anything sharing a browser session, mutable test data, or measurement conditions.

8. **Remediation, reporting, knowledge.**
   - Copy the remediation mode from the developer request. The default is `REVIEW_ONLY`. "fix confirmed issues" means `FULL_REMEDIATION` within scope. "fix safe" means `SAFE_AUTO_FIX`. "fix X" means `FIX_SELECTED`.
   - Copy protected paths and attempt limits from config (`QDZ config`).
   - Record the report export path only if the developer asked for one.

9. **Validate and hand off.** The QEP must pass `QDZ validate qep`. For multi-skill work, invoke qadozer-risk-assessment next, then print a compact plan: scope, a routing table (skill, action, depth, reason) and the first runnable wave from the `put-qep` output.

## Context discipline
- Use references, not content. A QEP should usually stay under ~150 lines of JSON.
- Knowledge informs test selection but never widens scope by itself.
- If your own tracing needs files outside the authorized scope, add them as `dependencies` with a reason. If they amount to a different feature or a whole module the developer didn't ask about, return a scope expansion request instead.
- Delta analysis re-plans only the changed parts. Don't redo the full analysis.

## Output
1. The QEP, stored in the registry or given inline for standalone use.
2. A 5–15 line human summary: scope, risk, skills run or skipped and why, blockers (missing environment, browser or credentials), and assumptions.
