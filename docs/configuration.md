# Configuration reference

QADozer works with **no configuration**. To change the defaults, add `.qadozer/config.json` to the target project. You can also point the `QADOZER_CONFIG` environment variable at another file. The file is validated against [`schemas/config.schema.json`](../schemas/config.schema.json), and every key is optional. Run `python3 <skill>/scripts/qdz.py config` to print the effective configuration.

## Precedence (highest first)

1. **Platform restrictions**: the agent's permission settings, sandboxing and denied tools. QADozer never bypasses them.
2. **Explicit developer request** for this run, such as "deep security review" or "fix FUN-001" or "export to docs/x.md".
3. **Authoritative project policies**: CLAUDE.md, AGENTS.md, security or contribution docs.
4. **The QEP**, which the analyzer derives from the three sources above.
5. **`.qadozer/config.json`**.
6. **Framework defaults** (below).

Configuration can **restrict** safety, but it can never **grant** production, destructive or external-traffic testing. Those need explicit authorization for each run, and the validator rejects `safety.allow_production` and similar keys. `PROJECT` cannot be a default scope.

## Keys and defaults

| Key | Default | Meaning |
|---|---|---|
| `knowledge_dir` | `.qadozer` | Location of the knowledge base and the run registry. It must be inside the workspace. |
| `default_depth` | `QUICK` | Starting depth when the analyzer has no stronger signal |
| `default_scope` | `CHANGE` | `CHANGE` · `FEATURE` · `MODULE` · `WORKFLOW` (never `PROJECT`) |
| `enabled_skills` | all ten | Skills the analyzer may route to |
| `reporting.auto` | `true` | Generate automatic reports (the one-line summary after each stored result is always printed) |
| `reporting.auto_reports` | `skill: false`, `batch: true`, `review: true`, `remediation: true` | Which events render a report into `runs/<id>/reports/` (contracts §7a). Each fires once; coinciding triggers give one report. `review` also exports to `export_path` when set. Can be overridden per run in the QEP. |
| `reporting.intermediate_mode` | `QUICK` | Mode for intermediate reports |
| `reporting.final_mode` | `STANDARD` | `QUICK` · `STANDARD` · `DETAILED` · `MACHINE_READABLE` |
| `reporting.export_path` | none | Project-relative `.md` or `.json` path for automatic export |
| `reporting.write_mode` | `CREATE` | `CREATE` · `UPDATE` · `OVERWRITE` · `APPEND` · `VERSIONED` |
| `reporting.fail_on_severity` | `MEDIUM` | Lowest severity of an open, in-scope, confirmed finding that fails the verdict |
| `knowledge.capture` | `ASK` | `OFF` · `ASK` (propose entries, write after confirmation) · `AUTO` |
| `knowledge.max_index_lines` | `150` | `kb lint` warns when INDEX.md grows beyond this |
| `knowledge.history_keep` | `30` | Activity lines kept before compaction |
| `remediation.mode` | `REVIEW_ONLY` | Default when the developer does not ask for fixes |
| `remediation.protected_paths` | `.git/**`, `.env`, `.env.*` | Changes here always need approval |
| `remediation.approval_required_for` | migrations, data deletion, authn/authz, crypto, public API contract, dependency change, production config | Finding categories that always need approval |
| `remediation.max_attempts_per_finding` | `2` | Fix attempts per finding |
| `remediation.max_cycles` | `2` | Fix-and-revalidate cycles per workflow |
| `evidence.policy` | `STANDARD` | `STANDARD`: a result whose passes cite evidence that can't be located is stored with warnings, and those passes count as agent-reported. `STRICT`: such results are rejected. |
| `testing.persistence` | `TEMPORARY_TESTS` | `REUSE_ONLY` · `TEMPORARY_TESTS` · `PERSISTENT_TESTS` |
| `testing.allowed_environments` | `local`, `test`, `ci` | Environments where tests may run |
| `testing.base_url` | none | Application URL for E2E and dynamic checks |
| `testing.commands` | `{}` | Named test commands, e.g. `{"unit": "npm test --"}` |
| `browser.preferred` | none | e.g. `playwright-mcp`, `chrome-devtools-mcp`, `claude-in-chrome`, `playwright-cli` |
| `browser.viewport` / `extra_viewports` | `1280x800` / `[]` | Viewports for E2E |
| `performance.workloads` | `{}` | Expected workload descriptions used to size load tests |
| `performance.thresholds` | `{}` | Budgets or SLOs, e.g. `{"http_req_duration_p95": "<400ms"}` |
| `performance.max_vus` / `max_duration` | `20` / `2m` | Upper limits for authorized load tests |
| `safety.forbid_hosts` / `forbid_paths` | `[]` | Never send traffic to or modify these |
| `safety.allow_load_testing` | `false` | Allows load tests in the allowed environments. The run still needs the developer's request. |
| `safety.redact_patterns` | `[]` | Extra regexes redacted from results, reports and exports |
| `parallel.enabled` / `max_agents` | `true` / `3` | Subagent dispatch for independent assignments |
| `routing.fast_max_files` / `fast_max_lines` | `3` / `80` | Largest change `qdz route` calls FAST (also requires no sensitive paths or constructs) |
| `routing.full_min_files` / `full_min_lines` | `15` / `800` | Smallest change `qdz route` calls FULL. A sensitive change touching more than `fast_max_files` files is also FULL. |
| `routing.sensitive_paths` | `[]` | Extra globs that always route at least STANDARD (built-in: auth, session, payment, migration, secrets, config and similar names; constructs such as `subprocess`, `eval(`, f-string SQL, authorization checks) |
| `routing.full_suite_max_seconds` | `10` | `qdz delta` suggests the whole suite instead of selecting when its last recorded run took at most this long |
| `routing.small_suite_files` | `5` | Suites with at most this many test files always run whole |
| `risk.sensitive_paths` | `{}` | `{category: [globs]}`. A changed match makes that risk category at least HIGH. Categories: `change_scope`, `cross_module`, `business_logic`, `security`, `data`, `api_contract`, `performance`, `concurrency`, `regression`, `infrastructure` |
| `risk.rules` | `[]` | `{category, level, paths?, pattern?, reason?}`. `paths` floors the category from changed files; `pattern` (regex on added lines) applies when seeding. Rules only raise levels. |
| `risk.unknown_floor` | `MEDIUM` | Level that security, data, business and API categories with no evidence are raised to |
| `artifacts.keep_runs` | `10` | Run directories kept by `qdz clean` (which only deletes when given `--yes`) |
| `enforcement.max_stop_blocks` | `3` | Claude Code Stop hook: how many times it blocks the final answer while a risk-enforced run is incomplete, before giving up and marking the run `abandoned` |

## Examples

- Minimal: [`examples/config.minimal.json`](../examples/config.minimal.json)
- Advanced: [`examples/config.advanced.json`](../examples/config.advanced.json)

```json
{
  "reporting": { "export_path": "docs/reports/qadozer-latest.md" },
  "remediation": { "protected_paths": [".git/**", ".env", ".env.*", "database/migrations/**"] }
}
```

## Files QADozer may create in a target project

| Path | When | Commit it? |
|---|---|---|
| `.qadozer/runs/<id>/…` | Multi-skill workflows, a requested report, or a HIGH/CRITICAL risk seed (`qdz route` initializes the run, with `enforcement.json`). Run directories are `0700`; exec logs and rollback snapshots are `0600` | **Never.** `new-run` writes `.qadozer/.gitignore` containing `runs/`, and `qdz changes` reports any tracked run artifact as an error. Snapshots hold pre-fix source and may hold sensitive data. Delete runs with `qdz clean --yes` (keeps the newest `artifacts.keep_runs`). |
| `.qadozer/INDEX.md`, `knowledge/*.md`, `history/*.md` | Only when worthwhile knowledge is captured (`knowledge.capture` ≠ `OFF`) | Yes, recommended |
| Exported reports | Only when requested or configured | Your choice |
| Temporary tests | Functional testing with `TEMPORARY_TESTS`; deleted at the end unless kept as evidence | No |
| Persistent tests | Only with `PERSISTENT_TESTS` or on request | Yes |
