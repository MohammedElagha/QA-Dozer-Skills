# Optional security tooling

Order of preference:
1. Project-configured tools (CI configs, Makefile, package scripts)
2. Tools already installed (check with `QDZ tools`)
3. Agent-native reading and grep
4. Suggest an installation to the developer. Never auto-install.

Always limit tools to the scope paths.

| Tool | Use for | Scoped invocation |
|---|---|---|
| gitleaks | secrets in diff/staged/worktree | `gitleaks protect --staged --redact --no-banner`; `gitleaks detect --redact --no-banner --log-opts="<base>..HEAD"` |
| semgrep | pattern-based SAST | `semgrep scan --config auto --metrics=off <files>` (note: `--config auto` fetches rules from the registry; with no network use local rules `--config p/...` cached or project `.semgrep.yml`) |
| CodeQL | deep dataflow (if a database already exists or CI provides it) | reuse CI results; building a DB is DEEP-only |
| osv-scanner | dependency advisories | `osv-scanner scan source -r <dir>` or `--lockfile <file>` |
| native audits | dependency advisories | `npm audit --omit=dev`, `composer audit`, `pip-audit`, `govulncheck ./...`, `bundle audit` |
| trivy | containers, IaC, deps | `trivy fs --scanners vuln,secret,misconfig <path>` |
| bandit / gosec / brakeman | language SAST | `bandit -q <files>`, `gosec ./pkg/...`, `brakeman -q --only-files <files>` |
| OWASP ZAP | DAST | **only** against an authorized local/test target, baseline (passive) by default: `zap-baseline.py -t <local-url>` |

## Rules
- Tool output is evidence, not a verdict. Triage every hit with the false-positive questions (reachability, trust boundary, existing control, impact).
- Redact tool output before saving it (`QDZ redact out.txt > artifacts/x.txt`).
- Never send private code to a remote scanning service without authorization. Prefer local modes, e.g. `--metrics=off`.
- Missing tool means the check is `SKIPPED` with the reason "tool unavailable". Do the manual equivalent where it's feasible and record that in `limitations`.
