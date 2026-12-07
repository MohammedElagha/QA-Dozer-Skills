# Security review areas

Load only the sections the change touches. Each item is a question to answer with evidence. Category names follow the OWASP Top 10, OWASP API Security Top 10 and CWE. Consult those sources for depth, e.g. ASVS chapters for requirements and the Cheat Sheet Series for remediation patterns.

## 1. Secrets and credentials
- New literals that look like keys, tokens, passwords, connection strings or private keys? Use `gitleaks detect --no-banner --redact` or `gitleaks protect --staged --redact` if available. Otherwise grep the diff for patterns and run `QDZ redact` on any excerpt.
- Secrets reaching the client: bundles, `NEXT_PUBLIC_*` or `VITE_*` env vars, HTML, mobile builds, source maps, build artifacts.
- Env var usage: is a secret read from the approved secrets mechanism, or committed in config, defaults or tests?
- Credential scope: is the key over-privileged (admin DB user, wildcard cloud policy)?
- Changed git content: was a secret added and then "removed" in the same branch? It remains in history.
- **Report** the location, the type and `[REDACTED]`. Recommend rotation if the secret was ever committed or pushed.

## 2. Sensitive data in logs and traces
- Log statements in the change: do they include request bodies, headers (Authorization, Cookie), tokens, passwords, PII, card or bank data, coupon or reset codes, or internal hosts?
- Error handlers: stack traces or SQL statements returned to clients or logged with parameters?
- Browser console, network logs and APM traces: are sensitive values captured?
- Agent artifacts in the current session only: transcripts, tool outputs, generated reports and agent memory files written during the task. Check for secrets or PII.
- Use `grep -n` with patterns on the relevant log files and time range only. Never cat whole logs.

## 3. Request and API security
- Authentication is required where expected. Authorization is checked **per object** (BOLA/IDOR) and **per function** (BFLA).
- Input validation: type, length, range, allow-lists, server-side (not just client).
- Mass assignment: are request fields bound directly to models?
- Data minimization: does the response or outbound request send more fields than needed (excessive data exposure)?
- CORS (no reflected origin with credentials), CSRF (state-changing cookie-auth routes), security headers when the change touches them.
- Webhooks: signature verification with a constant-time compare, timestamp and replay protection, idempotency.
- TLS: no disabled certificate verification, no plaintext transport for sensitive data.
- Error responses: generic to clients, detailed only in protected logs.
- Rate limiting and anti-automation on auth, OTP, coupon or enumeration-prone endpoints.

## 4. Authentication, authorization, tenancy
- Identity source is trusted (session or token validated, not taken from a client-supplied user id).
- Ownership and role checks happen on the server side, at the resource level. Default deny on sensitive operations.
- Tenant context is enforced on every query path, including background jobs, exports, search and caches.
- Session handling: rotation on login, invalidation on logout or password change, token expiry, refresh token storage.
- Authentication alone is not authorization.

## 5. Database access
- Parameterized queries or ORM binding only. Raw SQL, string-built ORDER BY or LIMIT, and dynamic column names need an allow-list.
- Tenant and ownership filters are present on every new query and survive scopes, joins and raw queries.
- Least-privilege DB credentials. No credentials in code.
- Sensitive columns are not selected or serialized unnecessarily.
- Transactions protect multi-step security-relevant writes.
- No alternative path (direct DB access, a reporting endpoint, an export job) that bypasses the service-layer checks.

## 6. Data protection and cryptography
- The data's classification drives the controls. Don't demand encryption the policy doesn't require.
- Passwords: an adaptive hash (bcrypt, scrypt, Argon2, PBKDF2 with proper parameters) via the project's library. Never reversible.
- Crypto: vetted libraries, authenticated encryption (AES-GCM, ChaCha20-Poly1305), no ECB, no static IVs or nonces, a CSPRNG for tokens.
- Keys come from the approved key management. Rotation is possible.
- Masking in UI, logs and exports. Secure temp files. Cache headers on sensitive responses. Retention and deletion follow policy.

## 7. Vulnerability classes (select the relevant ones)
- Injection: SQL, NoSQL, command, LDAP, template (SSTI), header/CRLF.
- XSS: reflected, stored, DOM. Check framework escaping bypasses (`v-html`, `dangerouslySetInnerHTML`, `{!! !!}`, `|safe`).
- SSRF: user-influenced URLs and hosts. Allow-list, block metadata IPs, re-validate after redirects.
- File handling: path traversal, upload type, size and storage location, zip slip.
- Insecure deserialization: native serializers on untrusted input.
- Race conditions: check-then-act on balances, quotas, single-use tokens.
- Unsafe state transitions; fail-open exception handling.
- Open redirect, clickjacking (when the change affects them).

## 8. Cross-layer trust
- Every hop re-establishes or propagates identity: service-to-service auth, signed messages, queue payload validation.
- Workers re-check authorization or operate on validated, immutable inputs.
- External API responses are untrusted input.

## 9. Resource abuse and availability
- Pagination limits, max payload size, timeouts on outbound calls, bounded retries with backoff and jitter.
- Expensive operations (exports, search, AI calls) have quotas per user or tenant.
- Log or queue flooding from user-triggerable paths.
- **Static review only** unless load testing is authorized, which goes through qadozer-performance.

## 10. Supply chain and configuration
- New dependencies: necessary? Maintained? Known advisories? Use `npm audit --omit=dev`, `composer audit`, `pip-audit`, `govulncheck`, `osv-scanner`, depending on what's available. Check whether the vulnerable code is reachable.
- Lockfile changes match the manifest changes (no unexpected transitive swaps).
- Debug flags, verbose errors, permissive CORS or admin panels enabled by configuration.
- Containers: root user, broad capabilities, secrets in layers. CI: `pull_request_target` misuse, unpinned third-party actions, over-broad `permissions`, secrets exposed to forks.
- Cloud/IAM: wildcard actions or resources introduced.

## Severity quick guide (adjust to actual impact)

| Severity | Typical |
|---|---|
| CRITICAL | Unauthenticated RCE/SQLi on reachable path; cross-tenant data access at scale; live production secret exposed publicly |
| HIGH | Authenticated IDOR on sensitive data; auth bypass; stored XSS in privileged context; secret committed to shared repo |
| MEDIUM | PII in logs; missing rate limit on enumeration-prone endpoint; reflected XSS with constraints |
| LOW | Verbose errors without sensitive data; missing non-critical header |
| INFO | Observations; hardening notes |
