# Risk model

## Levels
| Level | Meaning |
|---|---|
| LOW | Isolated, limited-impact change |
| MEDIUM | Business functionality or moderate dependency impact |
| HIGH | Sensitive functionality, shared components, security or data-integrity risk |
| CRITICAL | System-wide impact, irreversible change, or critical business or security operation |

Judge each category by impact, likelihood, blast radius, reversibility and evidence quality. Likelihood only softens LOW and MEDIUM impact. Irreversible or system-wide HIGH impact becomes CRITICAL.

## Categories and the checks they require
Depth comes from the category's own level: MEDIUM -> QUICK, HIGH -> FOCUSED, CRITICAL -> DEEP. Several categories needing the same check merge into one assignment at the highest depth.

| Category | Looks at | Checks (minimum level) |
|---|---|---|
| change_scope | size, complexity, files touched | architecture (HIGH) |
| cross_module | shared components, cross-module callers | architecture (MEDIUM), functional (HIGH) |
| business_logic | money, orders, pricing, rules | functional (MEDIUM) |
| security | authn, authz, secrets, input handling, PII | security STATIC (MEDIUM), functional (HIGH), security DYNAMIC (CRITICAL) |
| data | schema, queries, transactions, integrity, migrations | functional (MEDIUM), security STATIC and architecture (HIGH) |
| api_contract | endpoints, payloads, backward compatibility | functional and architecture (MEDIUM) |
| performance | queries in loops, payloads, resource use | performance STATIC (MEDIUM), BENCHMARK (CRITICAL) |
| concurrency | shared state, ordering, retries, locks | functional (MEDIUM), performance STATIC (HIGH) |
| regression | existing behavior near the change, test coverage | functional (MEDIUM), e2e (HIGH, only if `ui_touched`) |
| infrastructure | deploy, config, dependencies, CI | security STATIC (MEDIUM), architecture (HIGH) |

## Evidence states
`OBSERVED` (seen in the diff or docs), `INFERRED` (reasoned from the analyzer's findings), `MISSING` (not examined). Confidence is LOW when more than two categories are MISSING or a HIGH+ category is MISSING.

## Project rules (`.qadozer/config.json`)
```json
"risk": {
  "sensitive_paths": {"data": ["db/migrations/**"], "security": ["src/payments/**"]},
  "rules": [{"category": "security", "level": "CRITICAL", "paths": ["src/payments/**"],
             "pattern": "charge\\(", "reason": "card charging"}],
  "unknown_floor": "MEDIUM"
}
```
`sensitive_paths` make a category at least HIGH when a changed file matches. A rule with `paths` only floors the category from the file list; with `pattern` it is also matched against added lines when seeding. Rules can only raise levels.
