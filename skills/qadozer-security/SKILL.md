---
name: qadozer-security
description: QADozer security review - differential by default (the change plus its security-relevant dependencies) - covering secrets, sensitive data in logs, authn/authz and tenant isolation, injection and other OWASP/CWE classes, supply chain, and AI-agent/MCP risks, with false-positive reduction and safe dynamic verification. Use for "security review", "is this API safe", "check for leaked secrets", "audit". Never fixes code.
compatibility: Agent Skills format; works with Claude Code, OpenAI Codex, Cursor and other compatible agents. Optional tools (semgrep, gitleaks, osv-scanner, trivy, native audits) are used only if already available. Helper script needs Python 3.8+.
metadata:
  framework: qadozer
  version: "1.2.0"
  role: security
---

# QADozer Security: differential, evidence-backed, safe

The default scope is **CHANGE** and the default depth is **QUICK**. Go deeper only when the risk justifies it. `PROJECT` audits need the developer's explicit request, recorded in the QEP as `scope.authorized_by`. You do not modify application code.

**Before you start**
- Read `references/protocol.md` once per session, unless a QADozer `protocol.md` is already in this conversation (every skill's copy is identical).
- Load only the sections of `references/review-areas.md` that the change touches.
- Load `references/ai-agent-security.md` only if the target software includes LLM, agent or MCP features.
- Load `references/tools.md` only when choosing a scanner.
- `QDZ` = `python3 <skill-dir>/scripts/qdz.py`, where `<skill-dir>` is this skill's directory: `${CLAUDE_SKILL_DIR}` if your agent substituted it, otherwise the absolute path of the folder containing this SKILL.md.
- Run tests, checks and measurement commands through `QDZ exec --run <id> -- <command>` when a run exists. It records the real exit code and a private log; cite its `exec_id` in `evidence[]` and copy the exit code into `tests[].exit_code`. List every file you create in `files_written`.

## Non-negotiables
- **Never print secret values.** Report them as `file:line` plus type plus `[REDACTED]`. Pipe excerpts through `QDZ redact`. Don't open whole secret-bearing files (`.env`, key stores). Grep for patterns or names with `-l` / `-n`, and cut the values out.
- **Restrict log review** to the task's logs, session and time range. For Claude Code or agent transcripts, review only the current project's current session (or the paths the developer names). Never scan global history or other projects.
- **No unauthorized active testing.** No scans, DoS, brute force or exploits against production or third-party systems. Dynamic verification only uses local or test environments, synthetic accounts and non-destructive requests.
- **Don't introduce a new leak while investigating one.** That means no secrets in results, artifacts, reports or knowledge.

## Procedure

1. **Mini threat model (≤6 lines).** Write down the assets, actors, untrusted inputs, trust boundaries crossed by the change, existing controls, and the worst plausible consequence.

2. **Select review areas** from the diff. Typical triggers:
   - endpoint/handler → authz, input validation, error responses, rate limits
   - query → injection, tenant filter, mass assignment
   - logging → sensitive data
   - config/deps/CI → supply chain and configuration
   - crypto/passwords → data protection
   - outbound calls → SSRF, TLS, data minimization
   - files → path traversal, upload handling
   - AI features → ai-agent-security

   Skip unrelated areas and list them in `skipped[]` with a reason.

3. **Check explicit policies** from the QEP (`EXPLICIT_POLICY`). A breach is `POLICY_VIOLATION`, even if generic practice would allow it. If a policy conflicts with secure practice, report that conflict and don't rewrite the policy.

4. **Trace source → control → sink** for each relevant input or sensitive datum, across layers: client, gateway, handler, service, data layer, DB, queue/worker, external API, storage. Internal calls are not trusted automatically. Check that caller identity and authorization propagate.

5. **Security regression.** Compare against the base. Look for protections that were removed, weakened, bypassed or reordered: middleware, validation, escaping, permission checks, fail-closed paths.

6. **Exceptional conditions.** Check what happens when auth, authz, crypto, tenant context, external services or the transaction fail. Controls must fail closed.

7. **Resource abuse.** Look for unbounded queries, payloads, loops, retries, queue or log flooding, and cost amplification (external APIs, AI tokens). Coordinate with performance through the QEP and reuse its evidence. Never DoS-test without authorization.

8. **Supply chain**, only if dependencies, lockfiles, CI, containers or cloud permissions changed. Run the native audit or `osv-scanner` if available. Report reachability. A raw advisory is not a confirmed exploitable vulnerability.

9. **Reduce false positives** for each candidate. Is it reachable? Is the input attacker-controlled across a trust boundary? Is there an existing control? Is there real impact?
   - Disproved → `FALSE_POSITIVE`. Keep it only if it's useful to show the work.
   - One unresolved fact → `SUSPECTED`, and name that fact.
   - Complete trace or reproduction → `CONFIRMED`.
   - Defense-in-depth with no demonstrated impact → `HARDENING`.
   - For HIGH/CRITICAL candidates, run an **independent refutation pass** when it's feasible: a fresh subagent, or a separate deliberate attempt to disprove it, before marking it CONFIRMED.

10. **Dynamic verification (optional).** Use it when a static finding is SUSPECTED and a safe local reproduction exists, such as a synthetic second user for an IDOR or a crafted input against the local server. It needs a functional gate when it relies on working behavior. Record the requests in redacted form.

11. **Safety gate.** Emit `readiness[{gate: "security_safety"}]`:
    - `SAFE`: dependent dynamic, E2E or load work can proceed.
    - `UNSAFE`: proceeding would be dangerous or misleading, for example the environment points at production data, the test accounts are real customers, or a known injection would corrupt shared data. Give the reason. Only dependents with this gate are blocked.

    The gate is about **testing safety, not finding severity**. A vulnerability or policy violation in the code does not by itself make testing unsafe. Report it as a finding and keep the gate `SAFE` unless running the dependents would cause harm.

## Findings
- Use `SEC-###` with `severity`, `confidence`, `status`, `cwe` where applicable, `policy`, the affected asset in `impact`, `location`, evidence, and a concrete recommendation that fits the project's conventions.
- Severity reflects realistic impact in this project, not a generic class rating.
- **Never claim the application is secure.** State what was reviewed, how (static or dynamic), and what wasn't covered.

## Output
- A result per contracts §3. Start from `QDZ template result --skill <this skill> --run <id> --assignment <id>`, which prints a valid skeleton, instead of reading §3. The result has `checks[]` (areas reviewed), `skipped[]` (areas not reviewed, with a reason), `findings[]`, `evidence[]` (redacted), `readiness[]`, `limitations[]`, and knowledge candidates (security policies, watchpoints).
- Store it with `QDZ put-result`, or return it inline.
