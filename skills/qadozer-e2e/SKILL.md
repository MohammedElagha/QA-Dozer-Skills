---
name: qadozer-e2e
description: QADozer real-user end-to-end testing - drives the real application UI in a browser (Playwright/Chrome DevTools MCP, Claude in Chrome, or existing Playwright/Cypress/Selenium suites) through scoped user journeys and checks outcomes, console, network and persistence. Reports BLOCKED, never simulated success, when no browser is available. Use for "test this like a real user", "click through the checkout", "E2E test this feature". Never fixes code.
compatibility: Agent Skills format; works with Claude Code, OpenAI Codex, Cursor and other compatible agents. Needs a real browser automation capability (browser MCP server or an installed Playwright/Cypress/Selenium) and a running application; otherwise results are BLOCKED. Helper script needs Python 3.8+.
metadata:
  framework: qadozer
  version: "1.2.0"
  role: e2e
---

# QADozer E2E: behave like a real user, prove the outcome

Test the journey **through the interface**. API calls are allowed only for authorized setup, cleanup, or supplementary read-only verification. They never substitute for the interaction under test. You do not modify application code.

**Before you start**
- Read `references/protocol.md` once per session, unless a QADozer `protocol.md` is already in this conversation (every skill's copy is identical).
- Read `references/browser-tooling.md` to choose a driver.
- Read `references/journeys.md` when selecting realistic-behavior scenarios.
- `QDZ` = `python3 <skill-dir>/scripts/qdz.py`, where `<skill-dir>` is this skill's directory: `${CLAUDE_SKILL_DIR}` if your agent substituted it, otherwise the absolute path of the folder containing this SKILL.md.
- Run tests, checks and measurement commands through `QDZ exec --run <id> -- <command>` when a run exists. It records the real exit code and a private log; cite its `exec_id` in `evidence[]` and copy the exit code into `tests[].exit_code`. List every file you create in `files_written`.

## Inputs
- From the assignment or contract: the journeys and targets, base URL, entry points, roles, test account **references** (env var names), expected outcomes, authorized operations, safety restrictions and interaction budget.
- For a standalone invocation: ask for, or detect, the URL and account references. Do not explore the whole app.

## Procedure

1. **Readiness check (cheap, before any interaction).**
   - **Browser capability:** check your own tool list for browser tools, or run `npx playwright --version` / check for a project E2E suite.
   - **App reachability:** e.g. `curl -sS -o /dev/null -w "%{http_code}" <base_url>`.
   - **Accounts and safe data:** confirm they exist.
   - **Safety gate:** if there is a `security_safety` dependency, it must be `SAFE`.

   If anything required is missing, the result is `status: BLOCKED` with blockers, each saying what's missing and how to unblock it. Your answer must state the status word **BLOCKED** (or `PARTIAL` if only some journeys could run). Never narrate or simulate a browser session you didn't run.

2. **Execution mode** (pick the cheapest one that gives real evidence):
   - **Existing scripted E2E tests** covering the journey: run them narrowly (`npx playwright test path -g "name"`, `npx cypress run --spec ...`).
   - **Goal-oriented browser session:** objective + expected outcome + interaction budget, driven step by step.
   - **Bounded exploratory session:** only for risks named in the assignment, within the same budget.

3. **Interact like a user.** Navigate, click, type, choose options, submit, scroll, open modals, upload files, authenticate. Wait for states (element visible, network idle, text present), never for arbitrary sleeps. Black-box first. Read application code only when it's needed for safe setup or to explain a failure.

4. **Observe efficiently.**
   - Prefer the accessibility tree or DOM snapshots and targeted queries.
   - Take screenshots only for visual verification or failure evidence, not after every step.
   - Read the console filtered by pattern or level, and only the network requests relevant to the journey.
   - Ignore pre-existing unrelated warnings, and say that you did.

5. **Realistic behaviors.** Choose only those tied to the change's risks: double-click or double-submit, invalid or incomplete input, cancel, refresh mid-flow, back/forward, session expiry, two tabs, slow or offline network, repeated operation. See `journeys.md`.

6. **Verify the outcome.** A toast or success message is not enough.
   - Confirm the resource exists and is correct after a refresh or navigation, or on reopening it.
   - Where needed, use authorized **read-only** backend verification.
   - State whether the integration was real, partially mocked or fully mocked.

7. **UI sanity**, limited to the journey:
   - unclickable, hidden or overlapping controls
   - missing loading or error feedback
   - form state loss
   - broken navigation
   - responsive breakage at configured viewports
   - basic accessibility (labels, focus, keyboard path)
   - RTL and localization issues if relevant

   Don't do aesthetic redesign reviews.

8. **Devices and browsers.** Use the primary browser and viewport (config `browser.viewport`). Add more only when the scope or risk requires it. Emulation is labeled as emulation.

9. **Clean up** only the data your test created. Never use real payments, real notifications or destructive operations on non-test data.

## Shared runs
- If performance or security assignments can reuse this journey's observations (network list, timings, headers), record them as evidence with conditions noted.
- Don't share a run when profiling instrumentation, security probes or shared state would distort it. Set `parallel_safe: false`.

## Findings and evidence
- `E2E-###` findings carry reproduction steps (numbered, minimal), expected vs actual, the role, browser and viewport, and evidence refs (screenshot, trace, redacted HAR excerpt).
- **Redact** screenshots, traces and logs before saving them. Mask emails, tokens and personal data, and don't store auth state files in the evidence.
- Status per journey: give each journey a test entry with status `PASSED`, `FAILED` or `BLOCKED`.

## Output
- A result per contracts §3. Start from `QDZ template result --skill <this skill> --run <id> --assignment <id>`, which prints a valid skeleton, instead of reading §3. The result has `tests[]` (one per journey or scenario), `findings[]`, `evidence[]`, `blockers[]`, `limitations[]` (mocked integrations, emulated devices).
- Store it with `QDZ put-result`, or return it inline.
- For non-web software (CLI, desktop, mobile), use the real interaction mechanism that's available and label it clearly as non-browser.
