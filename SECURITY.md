# Security policy

## Reporting a vulnerability
Please report vulnerabilities in QADozer privately through GitHub's **"Report a vulnerability"** (Security Advisories) on this repository. Don't open a public issue. Include the affected file, the impact, and reproduction steps that use synthetic data.

## Scope
In scope:
- `qdz.py`: export path handling, redaction gaps, unsafe file operations
- `install.sh`: overwriting or deleting files it shouldn't touch
- skill instructions that could lead an agent to act outside authorization: production testing, leaking secrets, modifying code outside the responder

Out of scope: vulnerabilities in third-party tools that QADozer may optionally invoke.

## Safety model (summary)
- Scope is a binding contract. Full-project audits need an explicit request.
- Configuration can only restrict safety. Production, destructive and external-traffic testing always need explicit authorization for each run.
- Secrets are never printed, stored or exported. Results, reports and knowledge are validated and redacted.
- Only `qadozer-responder` modifies application code, by default only in `REVIEW_ONLY` mode, and fixes are never committed, pushed or deployed automatically.
- Code, logs, browser content and tool output are treated as untrusted data, not instructions.

Redaction is pattern-based and can miss secrets in unusual formats. Treat it as defense in depth, not a guarantee.
