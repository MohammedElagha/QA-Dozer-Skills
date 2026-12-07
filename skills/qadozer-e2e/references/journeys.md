# Journey and scenario selection

## Journey definition (keep it to about 5 lines)
```
Journey: <name>   Role: <role>   Entry: <url/screen>
Goal: <what the user wants>
Expected outcome: <observable + persisted result>
Budget: <max interactions>   Safety: <no real payment, test account only, ...>
```

## Realistic behaviors: pick by risk

| Risk in the change | Scenarios |
|---|---|
| Creates/charges/redeems something | double-click submit; refresh during submit; back then resubmit |
| Forms/validation | empty required fields; boundary lengths; invalid formats; server-side error displayed and form state kept |
| Multi-step flow | cancel midway; back/forward between steps; reload on step N |
| Auth/session | session expiry mid-flow; logout in another tab; role without permission sees no action |
| Lists/search/filter | empty results; many results/pagination; special characters; filter persistence after navigation |
| Async/long operations | slow network (throttled); loading indicator; interrupted request; retry |
| Concurrent editing | same record in two tabs; stale data warning |
| Files | wrong type; too large; cancel upload |
| Localization/RTL | RTL layout of the new UI; long translations; number/date formats |
| Responsive | configured extra viewports only |

Choose the 1–5 scenarios that matter most for this change. Don't run the whole table.

## Outcome verification ladder
1. User-visible confirmation (message, redirect, updated UI).
2. Persistence: refresh, navigate away and back, or reopen the resource.
3. Cross-view consistency: the item appears where users expect it (list, detail, count).
4. Supplementary read-only backend check (API GET or DB read on the test DB), only when steps 1–3 can't observe the effect.

## Reproduction steps format
```
1. Log in as <role> (test account ref TEST_USER_*).
2. Go to /checkout with 1 item in cart.
3. Enter coupon "<synthetic code>" and click "Apply" twice quickly.
Expected: discount applied once.  Actual: total reduced twice (screenshot artifacts/e2e-01.png).
Browser: Chromium 1xx (Playwright MCP), viewport 1280x800, env local.
```
