# Browser tooling

Detect the tooling; don't assume it. Use the first option that is available and fits the task.

| Option | How to detect | Strengths | Notes |
|---|---|---|---|
| Existing project E2E suite (Playwright Test, Cypress, Selenium, Laravel Dusk, Puppeteer scripts) | config files / package.json / composer.json (`QDZ tools`) | reproducible, CI-aligned | run narrowly; reuse fixtures and auth setup |
| Playwright MCP server (`@playwright/mcp`) | `browser_*` tools in the agent tool list | accessibility-snapshot driven, cheap observation | prefer snapshots over screenshots |
| Chrome DevTools MCP server (`chrome-devtools-mcp`) | tools such as navigate/click/performance trace in tool list | console, network, performance traces | good for shared E2E + performance evidence |
| Claude in Chrome (Claude Code browser extension) | `mcp__claude-in-chrome__*` tools | user's real Chrome profile | **use an isolated test profile/account**; avoid triggering JS dialogs; never use the developer's real logged-in sessions for destructive actions |
| Ad-hoc Playwright script | `npx playwright --version` works and browsers are installed | precise waits, traces (`trace: 'on'`) | write it to the run's `tmp/`; never install browsers without consent |

No option is available: the result is **BLOCKED**, with the unblock hint "install/enable a browser MCP server or Playwright, then rerun". Never fall back to reading HTML source and calling the journey "passed".

## Efficient observation
- Accessibility or DOM snapshot first. Take a screenshot only for visual claims or failures.
- Console: filter by error level or by an app-specific pattern.
- Network: filter to the journey's endpoints. Record status, timing and size, and redact headers and bodies.
- Traces (Playwright `trace.zip`, DevTools performance trace) go in `artifacts/`. Reference them, never inline them.

## Waits
Wait for visible or enabled elements, URL changes, specific responses, or text. Never use a fixed sleep except for a short, documented, bounded fallback.

## Auth
Use the test account references from the QEP, via env vars. Store auth state files only in the run's `tmp/`, and delete them at the end. Never write credential values into scripts, results or reports.
