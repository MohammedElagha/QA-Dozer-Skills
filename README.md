<div align="center">

<img src="assets/cover.png" alt="QADozer: Test Smart. Dig Deep. Waste Nothing. Scope-Driven Quality Engineering for AI Coding Agents." width="100%"/>

# QADozer

**Test Smart. Dig Deep. Waste Nothing.**

*Maximum Quality. Minimum Overhead. Zero Unnecessary Work.*

A scope-driven testing, review, remediation and engineering-memory framework for AI coding agents.<br/>
**Risk-adaptive QA. Deterministic enforcement. Selective quality execution.**<br/>
It is built as [Agent Skills](https://agentskills.io/), with Claude Code as the primary target.

[![validate](https://github.com/MohammedElagha/QA-Dozer-Skills/actions/workflows/validate.yml/badge.svg)](https://github.com/MohammedElagha/QA-Dozer-Skills/actions/workflows/validate.yml)
[![version](https://img.shields.io/badge/version-1.3.4-F59E0B)](CHANGELOG.md)
[![Python 3.8+](https://img.shields.io/badge/python-3.8%2B-3A4049?logo=python&logoColor=white)](#installation)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-10%20skills-1B1E23)](#the-ten-skills)
[![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-EA580C)](#quick-start)
[![dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-6B7480)](#optional-tooling)

`Analyze → Assess risk → Plan (QEP) → Test → Gate → Report → Fix → Verify → Learn`

</div>

---

## Quick start

**1. Install** (inside Claude Code):

```text
/plugin marketplace add MohammedElagha/QA-Dozer-Skills
/plugin install qadozer@qa-dozer-skills
```

**2. Ask:**

```text
Use QADozer to review my latest code changes.
```

**3. Read the result:** QADozer scopes the change, runs only the checks it needs, and reports a verdict backed by evidence. No external services; the helper needs only Python 3.8+.

Prefer copying skills into a project instead? See [Copy installation](#copy-installation-project-personal-or-any-agent-skills-directory). More options: [Installation](#installation) · [Usage](#usage) · [Execution paths](#execution-paths-fast-standard-full).

---

## Contents

- [Quick start](#quick-start)
- [Overview](#overview)
- [Key features](#key-features)
- [The ten skills](#the-ten-skills)
- [Framework architecture](#framework-architecture)
- [Installation](#installation)
- [Usage](#usage)
- [A real workflow, step by step](#a-real-workflow-step-by-step)
- [Execution paths: FAST, STANDARD, FULL](#execution-paths-fast-standard-full)
- [Execution modes: scope vs depth](#execution-modes-scope-vs-depth)
- [Configuration](#configuration)
- [Reporting](#reporting)
- [Engineering memory](#engineering-memory)
- [Security and safety](#security-and-safety)
- [Supported platforms](#supported-platforms)
- [Optional tooling](#optional-tooling)
- [Project structure](#project-structure)
- [Validation](#validation)
- [Troubleshooting](#troubleshooting)
- [Limitations](#limitations)
- [Contributing](#contributing)
- [Credits and references](#credits-and-references)
- [License](#license)

---

## Overview

When you ask an AI agent to "test my change", it tends to do one of two things. Either it reads half the repository and runs every check it knows, or it skims the diff and says *"looks good"*. The first wastes time, tokens and context. The second gives false confidence.

**QADozer** is a set of ten cooperating skills, plus a workflow entry point, that make verification **proportional to the change**:

- **Risk-adaptive QA.** A diff-only risk seed and the analyzer's findings rate ten risk categories from LOW to CRITICAL. Risk, not habit, decides the path (LOW → FAST, MEDIUM → STANDARD, HIGH/CRITICAL → FULL) and writes the checks, depths and mandatory gates into the QEP.
- **Deterministic enforcement.** For HIGH/CRITICAL changes the engine, not the prompt, makes FULL mandatory: `qdz route` creates the run, and a completion gate returns `INCOMPLETE` or `BLOCKED` instead of `PASS` until the risk assessment, mandatory gates and current revision are in place. On Claude Code a Stop hook enforces it; elsewhere it is advisory ([limits](#deterministic-enforcement-132-and-later)).
- **Selective quality execution.** FULL means deeper *relevant* checks, not more checks. Every scheduled skill traces to a risk category, a dependency or a mandatory gate; low-risk changes stay FAST with no run.
- **Scope is a contract.** The analyzer writes a QADozer Execution Plan (QEP) that names exactly what is in scope, what is a relevant dependency, and what is out. Every other skill works inside that contract. If a skill needs more, it returns a *scope expansion request* instead of wandering off.
- **Depth is chosen per skill.** A one-line copy change might get a quick architecture glance and nothing else. A change to money-handling code gets focused functional tests, a security review of its trust boundaries, and a gated E2E journey. A *deep* review of one endpoint still doesn't mean auditing the whole project.
- **Evidence or it didn't happen.** Tests that weren't executed are `NOT_RUN`, never "passed". Measurements without raw output are rejected. When there's no browser, E2E is `BLOCKED` instead of being simulated.
- **Mechanical work goes to a script.** A stdlib Python helper (`qdz.py`) handles scheduling, consolidation, deduplication, verdicts, report export, redaction and knowledge lookup. Deterministic work is cheaper and more reliable as code than as model reasoning.
- **Knowledge compounds.** Verified gotchas, conventions, watchpoints and baselines go into a small, indexed `.qadozer/` knowledge base, so the next task starts informed and only loads the entries that match it.

### How it differs from a generic "test this" prompt

| Generic prompt | QADozer |
|---|---|
| Reviews whatever it happens to read | Binding scope contract with in, dependency, impacted and out components |
| Same effort for every change | Risk-driven path and depth per skill: `SKIP` / `QUICK` / `FOCUSED` / `DEEP` |
| Agent may skip the hard parts | Completion gate: no `PASS` without risk assessment, mandatory gates and current revision (hook-enforced on Claude Code only) |
| Runs all checks in sequence | Dependency graph with readiness gates and parallelism where safe |
| "Looks good to me" | Executed tests, evidence references, and a scope-specific verdict |
| Fixes things while testing | Only the responder may change code, only when authorized, and only with verification |
| Starts from zero every time | Selective retrieval of verified project knowledge |

---

## Key features

- **Risk-adaptive QA.** Ten risk categories, maximum-of-categories overall level, evidence-aware (missing evidence raises uncertainty, never lowers risk), project-configurable floors.
- **Deterministic enforcement.** Authoritative `effective_path`, mandatory security/data gates, completion gate (`qdz gate`), and a Claude Code Stop hook. Platform limits are stated plainly below.
- **Selective quality execution.** Only skills with a risk trigger, dependency or mandatory gate run; unrelated checks (for example performance in a security-focused change) are skipped with reasons.
- **Intelligent scope analysis.** Git-diff-based scoping, impact radius, risk signals, test oracle and acceptance criteria, all in a compact QEP.
- **Architecture consistency review.** The change is checked against *your* project's patterns and reference implementations, never generic best practice.
- **Functional testing.** Real test execution that reuses existing tests first, adds the fewest discriminating cases, verifies side effects and invariants, and classifies each failure. It emits a functional readiness gate per operation.
- **Security review and audit.** Differential by default. Covers policies, secrets, logs (including agent transcripts within the session's scope), API, authn/authz and tenancy, DB access, cross-layer trust, OWASP/CWE classes, resource abuse, supply chain, and AI-agent and MCP risks. Includes false-positive reduction and a safety gate.
- **Performance engineering.** Static review first. It escalates to benchmarks, query plans, USE-method profiling, browser metrics and progressive load tests only when justified and authorized.
- **Real-user E2E testing.** Drives the actual UI in a real browser, uses realistic behaviors, and verifies persistence. If no browser is available, the result is `BLOCKED`.
- **Automatic reporting.** A one-line summary after every stored result, plus consolidated QUICK, STANDARD, DETAILED or MACHINE_READABLE reports with delta tracking.
- **Targeted remediation.** Five authorization modes, a minimal effective fix, immediate verification, selective regression, and bounded attempts.
- **Engineering memory.** Lazy, deduplicated, provenance-tracked knowledge with freshness states.
- **Evidence reuse, adaptive execution, parallelism, progressive disclosure.** Each of these is built into the contracts and the skill structure rather than bolted on.

---

## The ten skills

| ID | Skill | Purpose | Use it when | Inputs | Main outputs |
|---|---|---|---|---|---|
| 01 | [`qadozer-analyzer`](skills/qadozer-analyzer/SKILL.md) | Scope, risk, context, routing | Before any verification, or for delta analysis after fixes | Request, git diff, project instructions, matched knowledge | **QEP** (scope contract and assignments) |
| 02 | [`qadozer-architecture`](skills/qadozer-architecture/SKILL.md) | Fast architecture and pattern review | "Does this follow our patterns?" | Scope refs, reference implementations, policies | Findings plus the architecture gate |
| 03 | [`qadozer-functional`](skills/qadozer-functional/SKILL.md) | Executed functional tests | Business logic, API, bug-fix verification | Targets, acceptance criteria, existing tests | Tests, defects, functional gate per target |
| 04 | [`qadozer-security`](skills/qadozer-security/SKILL.md) | Differential security review and audit | Auth, data, logging, deps, API changes | Scope, policies, trust boundaries | Findings (severity, confidence, CWE), safety gate |
| 05 | [`qadozer-performance`](skills/qadozer-performance/SKILL.md) | Performance review and measurement | "Is this slow?", N+1, benchmarks, load | Target operations, baselines, workloads | Measurements, bottlenecks, baselines |
| 06 | [`qadozer-e2e`](skills/qadozer-e2e/SKILL.md) | Real-user browser journeys | "Test it like a real user" | Journeys, URL, roles, account refs | Journey results, repro steps, evidence |
| 07 | [`qadozer-reporter`](skills/qadozer-reporter/SKILL.md) | Consolidate, judge, report, export | "Generate / export a QADozer report" | Structured results | Verdict, report, remediation queue |
| 08 | [`qadozer-responder`](skills/qadozer-responder/SKILL.md) | Authorized minimal fixes | "Fix confirmed issues", "fix FUN-001" | Findings, remediation mode | Verified fixes, rollback info, unresolved items |
| 09 | [`qadozer-docs`](skills/qadozer-docs/SKILL.md) | Engineering memory | "Update project knowledge", "what do we know about X" | Knowledge candidates, paths | Index entries, gotchas, watchpoints, history |
| 10 | [`qadozer-risk-assessment`](skills/qadozer-risk-assessment/SKILL.md) | Risk per category, risk-driven QEP, incremental reassessment | After the analyzer on STANDARD/FULL work, or "assess the risk of this change" | Analyzer output, git diff, project risk rules | Risk levels, confidence, checks, depths, mandatory gates (written into the **QEP**) |
| – | [`qadozer`](orchestrator/qadozer/SKILL.md) | Workflow entry point (dispatch only) | "Use QADozer to review my changes" | Your request | Orchestrated run plus final report |

Each skill is **independently invocable**. If no QEP exists, it builds a minimal inline contract (objective, scope, depth, oracle, permissions) instead of forcing the full workflow.

**Standalone invocation examples** (Claude Code; with the plugin, prefix the skill name with `qadozer:`):

```text
/qadozer-analyzer what needs testing in my current diff?
/qadozer-architecture review src/billing/InvoiceService.php against our service pattern
/qadozer-functional test only the modified subscription renewal endpoint
/qadozer-security perform a focused security review of POST /api/orders
/qadozer-performance benchmark the new search functionality
/qadozer-e2e test the checkout like a real user at http://localhost:3000
/qadozer-reporter export the report to docs/reports/latest.md
/qadozer-responder fix FUN-001 and SEC-002
/qadozer-docs update project knowledge from the latest review
/qadozer-risk-assessment assess the risk of my current diff and plan the checks
```

### Risk assessment: analysis → risk → QEP

> **Analysis identifies what changed. Risk assessment determines what matters. The QEP determines what must be tested.**

After the analyzer, `qadozer-risk-assessment` rates ten categories (change scope, cross-module impact, business logic, security, data, API contract, performance, concurrency, regression, infrastructure) as LOW, MEDIUM, HIGH or CRITICAL and **writes the checks into the QEP**. It reads the diff and the analyzer's findings; it does not rescan the project.

```bash
QDZ=.claude/skills/qadozer-risk-assessment/scripts/qdz.py
python3 $QDZ risk seed > risk.json                         # cheap diff-only first pass; refine with analyzer findings
python3 $QDZ risk plan risk.json --run <id> --mode FAST    # checks, depths, gates, order -> qep.json (+ escalation report)
python3 $QDZ risk reassess changed.json --run <id>         # only the changed categories; reruns only new or invalidated checks
```

| Rule | Behavior |
|---|---|
| Overall level | The **maximum** category. A CRITICAL security or data risk is never averaged away. |
| Missing evidence | Raises uncertainty: security, data, business and API categories with no evidence rise to `risk.unknown_floor` and confidence drops. |
| Category-specific plan | HIGH data risk adds deep functional and static security checks, **not** E2E or performance runs. Skipped checks are listed with reasons. |
| Modes | LOW → FAST, MEDIUM → STANDARD, HIGH/CRITICAL → FULL. A lower selected mode is escalated and the escalation is reported. |
| Mandatory gates | HIGH+ security or data risk creates `qep.risk.gates`. A QEP that removes, skips or downgrades one fails validation, and the verdict cannot PASS while one is unexecuted. |
| Project rules | `risk.sensitive_paths` and `risk.rules` in the config can only raise levels ([configuration](docs/configuration.md)). |

Example output (abridged) for a destructive migration plus an auth change selected as FAST:

```json
{"overall": "CRITICAL", "confidence": "HIGH", "path": "FULL",
 "escalations": ["selected mode FAST raised to FULL: overall risk CRITICAL (data CRITICAL)"],
 "required": [{"id": "A2", "skill": "functional", "depth": "DEEP", "categories": ["data", "security"]},
              {"id": "A3", "skill": "security", "mode": "STATIC", "depth": "DEEP"}],
 "skipped": ["qadozer-e2e: regression is MEDIUM (needs HIGH+)", "qadozer-performance:STATIC: performance is LOW (needs MEDIUM+)"]}
```

### Deterministic enforcement (1.3.2 and later)

> **The LLM executes intelligently. The engine enforces deterministically.**

Prompts alone did not make agents follow a mandatory FULL path (1.3.1: 12 of 12 live runs reviewed inline), so the engine now decides.

- **Effective path.** `qdz route` returns the `requested_path` and an authoritative `effective_path`. A HIGH or CRITICAL risk seed makes FULL mandatory and `route` creates the run: seed risk state, a seed QEP with the mandatory gates, and an `enforcement.json` record. MEDIUM stays advisory; LOW stays FAST with no run, no hook reminder and no extra cost.
- **Selective execution.** FULL means deeper *relevant* checks, not more checks. Every scheduled skill traces to a risk category, a dependency or a mandatory gate (for example, data HIGH requires functional and static security). An assessor-added category with no evidence, trigger or file reference schedules nothing; security, data, business-logic and API categories are never discounted.
- **Seed precision.** A path match alone (`util.py`, `auth/`) is weak. It counts only with diff evidence: a risky construct, rewritten logic or a changed signature. Configured `risk.sensitive_paths` stay mandatory. Queries count as performance risk only inside loops.
- **Completion gate.** `qdz gate` (exit 3 unless COMPLETE) and `consolidate` return `INCOMPLETE` or `BLOCKED`, never PASS, unless a real risk assessment, the QEP, every mandatory gate at its required depth, all planned checks and the current file revision are in place. A found defect (verdict FAIL) is a complete result.
- **Stop hook (Claude Code only).** `hooks/hooks.json` ships a Stop hook that blocks the final answer while the gate is incomplete, at most `enforcement.max_stop_blocks` times (default 3), then marks the run abandoned. A gate that more work cannot clear (a mandatory skill disabled in config) is reported once.

**Platform limits.** Only Claude Code has a verified hook; enforcement is claimed only there. On Codex, Cursor and other agents `route`, `gate` and `consolidate` still compute the same verdicts, but nothing stops the agent from ending its turn or writing "PASS" in prose. The gate reads files the agent can write, so it is not tamper-proof.

**Latest verified results** (Claude Code, headless; small samples, details in [benchmarks](docs/benchmarks.md)): with the hook working, 6 of 6 HIGH/CRITICAL sessions ran the assessment, revised the QEP and executed every mandatory gate, versus 0 of 3 when the hook was silent and 0 of 12 for 1.3.1. The two 1.3.3 sessions (`risk-crit`, `risk-txn`) ended with a COMPLETE gate, found 3/3 and 1/1 defects, ran only architecture, functional and security, and cost $0.25-0.27 (68-71 s, one hook reminder). Low-risk changes stayed FAST at $0.05-0.06.

---

## Framework architecture

Full details: [docs/architecture.md](docs/architecture.md). Binding rules: [core/protocol.md](core/protocol.md). Contracts: [core/contracts.md](core/contracts.md).

### Overall architecture

```mermaid
flowchart TD
    Dev([Developer request]) --> Orc{qadozer entry skill<br/>qdz route: FAST / STANDARD / FULL}
    Orc -->|FAST: small, low-risk, review only| Fast[Inline review<br/>diff + related tests, no run]
    Orc -->|STANDARD| Std[Relevant skills only<br/>minimal QEP from the diff when a run is needed]
    Std --> REG
    Orc -->|"FULL (HIGH/CRITICAL seed: mandatory,<br/>route creates run + seed QEP + gates)"| KB[qadozer-docs READ<br/>kb match]
    KB --> AN[qadozer-analyzer<br/>scope contract + draft QEP]
    AN --> RK[qadozer-risk-assessment<br/>risk per category → checks, depth, gates]
    RK -->|risk-driven QEP: only relevant checks| REG[(Run registry<br/>.qadozer/runs/id)]
    REG --> SCH[qdz schedule<br/>gates + dependencies]
    SCH --> W1[Wave 1: architecture · functional · static security · static performance]
    W1 --> REG
    SCH --> W2[Gated: dynamic security · runtime performance · E2E]
    W2 --> REG
    REG --> GATE{{"qdz gate: completion gate<br/>assessment · QEP · mandatory gates · current revision"}}
    GATE -->|"incomplete: INCOMPLETE / BLOCKED<br/>(Claude Code Stop hook blocks the answer)"| SCH
    GATE -->|COMPLETE| REP[qadozer-reporter<br/>consolidate · verdict · report · export]
    REP -->|authorized| RSP[qadozer-responder<br/>minimal fix + immediate verification]
    RSP --> DEL[qdz delta → selective reruns]
    DEL --> REG
    REP --> CAP[qadozer-docs CAPTURE]
    CAP --> KB
```

### Dependency-aware execution

The analyzer declares the dependencies, and `qdz.py schedule` evaluates them. An assignment is `READY`, `READY_PARTIAL` (the gate passed for only some targets), `WAITING`, `BLOCKED` (with a reason), `DONE` or `SKIPPED`.

```mermaid
flowchart LR
    A1[architecture QUICK] --> R[(report)]
    A2[functional] -->|functional gate, per target| A5[e2e]
    A2 -->|functional gate| A7[performance BENCHMARK<br/>runs alone]
    A3[security STATIC] -->|security_safety gate| A6[security DYNAMIC]
    A2 -->|functional gate| A6
    A3 --> R
    A5 --> R
    A6 --> R
    A7 --> R
```

The rule is **correctness before optimization, security throughout, parallelism where independent.** A failed functional gate blocks only the runtime measurements and journeys that depend on it. Static reviews continue.

### Context and results flow

```mermaid
flowchart LR
    Repo[(Repository)] -->|diff stat + targeted hunks| AN[Analyzer]
    KB[(INDEX.md)] -->|matched lines only| AN
    AN -->|references, never copied code| QEP[QEP]
    QEP -->|compact hand-off packet| S[Skill]
    S -->|summaries + evidence refs| REG[(results/assignment.json)]
    REG -->|structured results only| REP[Reporter]
    REP -->|knowledge candidates| D[Docs]
```

### Remediation and revalidation

```mermaid
sequenceDiagram
    participant R as Reporter
    participant Q as qdz queue
    participant S as Responder
    participant D as qdz delta
    participant K as Affected skills
    R->>Q: findings + authorized mode
    Q-->>S: FIX / NEEDS_APPROVAL / SUGGEST
    S->>S: root cause → minimal fix → immediate verification
    S->>R: fixes + evidence + rollback
    S->>D: changed files
    D-->>K: only affected assignments, tests, findings
    K->>R: rerun results
    R->>R: consolidate → "changes since last report"
    Note over S,K: ≤ 2 attempts per finding, ≤ 2 cycles (configurable)
```

### Knowledge feedback loop

```mermaid
flowchart LR
    RUN[knowledge_candidates] --> F{reusable · verified ·<br/>non-obvious · durable?}
    F -->|no| X[discard]
    F -->|yes| M{existing entry?}
    M -->|yes| U[update + evidence]
    M -->|no| N[new K-id + INDEX line]
    U --> L[kb lint]
    N --> L
    L --> IDX[(INDEX.md)]
    IDX -->|path/tag match only| AN[next analysis]
```

---

## Installation

QADozer needs **no external services**. The helper needs **Python 3.8+** (stdlib only). Optional testing tools are detected, never installed automatically.

### Claude Code plugin

Inside Claude Code:

```text
/plugin marketplace add MohammedElagha/QA-Dozer-Skills
/plugin install qadozer@qa-dozer-skills
```

Or from a shell:

```bash
claude plugin marketplace add MohammedElagha/QA-Dozer-Skills
claude plugin install qadozer@qa-dozer-skills
```

Then ask: *"Use QADozer to review my latest code changes."*

Plugin skills are namespaced: `/qadozer:qadozer`, `/qadozer:qadozer-security`, and so on. To update, run `claude plugin update qadozer@qa-dozer-skills`. To remove, run `claude plugin uninstall qadozer@qa-dozer-skills`.

### Copy installation (project, personal, or any Agent Skills directory)

```bash
git clone https://github.com/MohammedElagha/QA-Dozer-Skills.git
cd QA-Dozer-Skills

scripts/install.sh --project /path/to/your/project      # → /path/to/your/project/.claude/skills/
scripts/install.sh --user                               # → ~/.claude/skills/
scripts/install.sh --agent codex  --project /path/to/your/project   # → .agents/skills/ (Codex)
scripts/install.sh --agent cursor --user                            # → ~/.cursor/skills/ (Cursor)
scripts/install.sh --dest /path/to/agent/skills         # any Agent Skills–compatible location
```

`--agent claude|codex|cursor` (default `claude`) picks the skills directory for `--project` and `--user`. All three agents get the same skill files.

| Task | Command |
|---|---|
| Selected skills only | `scripts/install.sh --project . --skills security,reporter` |
| Without the workflow entry skill | `scripts/install.sh --user --no-orchestrator` |
| Preview without changes | `scripts/install.sh --project . --dry-run` |
| Update | `git pull`, then `scripts/install.sh --agent <agent> --project . --update` (refreshes only QADozer-managed skills already installed), or rerun the original install command. |
| List installed | `scripts/install.sh --project . --list` |
| Uninstall | `scripts/install.sh --project . --uninstall`. Only removes skills carrying QADozer's install marker. |

**Your files are safe.** The installer never touches unrelated skills. A same-named skill that QADozer didn't install is skipped, unless you pass `--force`, which backs it up first (`<name>.bak-<timestamp>`). Every skill is self-contained (protocol, contracts, schemas and helper are vendored inside it), so installing only some skills works.

### Optional tools

None are required. See [Optional tooling](#optional-tooling) and run `python3 .claude/skills/qadozer-analyzer/scripts/qdz.py tools` to see what QADozer can use in your project.

---

## Usage

QADozer responds to natural language. In Claude Code, skills are also available as `/skill-name` (or `/qadozer:skill-name` via the plugin).

| You want | Say |
|---|---|
| Full workflow on your latest changes | *"Use QADozer to review my latest code changes."* |
| Review only (no fixes) | *"Run QADozer on this branch, review only."* |
| Quick check | *"Run a quick architecture review on this feature."* |
| Focused testing | *"Test only the modified subscription renewal endpoint."* |
| Focused security | *"Perform a focused security review of this API."* |
| Deep, but still scoped | *"Do a deep security review of the password reset flow."* |
| Full-project audit (explicit) | *"Perform a deep security audit of the entire project."* |
| Performance | *"Benchmark the new search functionality."* / *"Check the orders list for N+1 queries."* |
| Real browser testing | *"Test this feature like a real user through the browser."* |
| Selected skills | *"Use QADozer functional and security only on src/payments."* |
| Report | *"Generate a QADozer report."* |
| Markdown export | *"Export the report to docs/reports/latest.md."* |
| Authorized fixes | *"Fix confirmed issues within the current task scope."* / *"Run QADozer and fix safe confirmed findings."* / *"Fix FUN-001 only."* |
| Knowledge | *"Update project knowledge from the latest review."* / *"What do we know about the billing module?"* |

**Remediation authorization is literal.** Without a fix request, QADozer stays in `REVIEW_ONLY`. "Suggest fixes" maps to `SUGGEST_FIXES`, "fix X" to `FIX_SELECTED`, "fix safe issues" to `SAFE_AUTO_FIX`, and "fix confirmed issues" to `FULL_REMEDIATION` within scope. Risky fixes still need approval: migrations, auth or crypto, public API changes, dependencies, and protected paths. QADozer never commits, pushes or deploys application fixes on its own.

---

## A real workflow, step by step

> **Illustrative example.** The data below comes from [`examples/coupon-review/`](examples/coupon-review/), a fictional `src/orders` service with synthetic results. You can replay it with `qdz.py` (see [examples/README.md](examples/README.md)). The rendered report is [`examples/coupon-review/report.md`](examples/coupon-review/report.md).

**Request:** *"Use QADozer to review my coupon change and fix FUN-001 if you find it."* (The ID is used here for brevity. Normally you would name the finding after seeing the report.)

**1. Analyzer: scope and routing** ([`qep.json`](examples/coupon-review/qep.json)). The scope is `CHANGE`:
- **In:** `checkout.py`, `coupons.py` and `POST /orders`.
- **Dependencies:** `save_order` and `require_user`.
- **Out:** `src/admin/**`.

Risk is `MEDIUM`, driven by money, single-use redemption, and the matched knowledge watchpoint K-003. Context is references only: two policies, one reference implementation (`gift_cards.py`) and one existing test file.

| Assignment | Skill | Action | Depth | Why |
|---|---|---|---|---|
| A1 | architecture | RUN | QUICK | New module file; compare with `gift_cards.py` |
| A2 | functional | RUN | FOCUSED | Financial calculation and single-use rule |
| A3 | security | RUN | QUICK (static) | Auth path and logging touched |
| A4 | performance | **SKIP** | – | One indexed lookup per order; no loops or new queries |
| A5 | e2e | RUN | QUICK | Gated on the A2 functional result for `POST /orders` |

**2. Wave 1 runs (A1, A2, A3 are parallel-safe).** Each `put-result` prints a one-line automatic summary:

```text
[qadozer] A1 architecture COMPLETED · findings 1 LOW CONFIRMED · readiness architecture MINOR_INCONSISTENCY
[qadozer] A3 security COMPLETED · findings 1 MEDIUM POLICY_VIOLATION · readiness security_safety SAFE
[qadozer] A2 functional COMPLETED · tests 2 failed, 2 passed · findings 1 HIGH CONFIRMED, 1 MEDIUM CONFIRMED · readiness functional FAILED(POST /orders)
blocked: A5 - functional gate from A2 not satisfied (POST /orders: FAILED)
```

The E2E journey is **blocked rather than run against broken behavior**. Architecture and security were never held up.

**3. Report: verdict `FAIL`.** It shows:
- `FUN-001` HIGH: the coupon is redeemed twice on retry. The root cause is verified.
- `FUN-002` MEDIUM: the error is a 500 instead of a 422.
- `SEC-001` MEDIUM: email and coupon code are logged.
- `ARC-001` LOW: `ValueError` is used instead of `DomainError`.

`FUN-002` and `ARC-001` share a location, so they are listed as *possible duplicates* for the reporter to judge. They are not auto-merged.

**4. Responder: `FIX_SELECTED` on `FUN-001`.** The queue marks FUN-001 as `FIX` and the others as `SUGGEST`. The fix moves the redemption into the `save_order` transaction after the idempotency lookup (9 lines). It is verified immediately by rerunning T3 (passed) and the existing suite as regression (12 passed). Rollback information is recorded.

**5. Re-consolidation.** The delta section shows exactly what changed:

```text
## Changes since last report
- FUN-001 remediation_status: VALIDATED -> CLOSED
- FUN-001 verification_status: unset -> PASSED
```

The verdict **stays `FAIL`**, because FUN-002 and SEC-001 are still open, and the report says so plainly.

**6. Knowledge capture** (`ASK` mode proposes these and you confirm):
- **K-003 GOTCHA:** side effects placed before the idempotency lookup repeat on retry.
- **K-002 CODING_PATTERN:** domain errors map to 422.

See [`examples/knowledge-base/`](examples/knowledge-base/). The next change under `src/orders/**` retrieves only these lines.

---

## Execution paths: FAST, STANDARD, FULL

The entry skill first runs `qdz route`, a deterministic call that writes nothing, and picks the cheapest orchestration path the change and the request allow:

| Path | Typical trigger | What runs |
|---|---|---|
| **FAST** | ≤ 3 files and ≤ 80 changed lines, nothing security-sensitive, a review with no fix or report | An inline review of the diff with the binding protocol essentials, plus the related tests. No run, registry, subagents or report files. |
| **STANDARD** | larger or security-sensitive changes, one named concern, or a small change plus a fix or report | Only the relevant skills, gated (functional before runtime checks), with a deterministic minimal QEP when a run is needed |
| **FULL** | ≥ 15 files or ≥ 800 lines, a sensitive multi-file change, or a "full audit" | The complete workflow: analyzer QEP, gates, parallel subagents, consolidated reports, remediation with delta revalidation, knowledge capture |

The request can raise the path, never lower it. **Every application-code fix uses a run and the responder's guarded procedure, whatever the path.** Thresholds are configurable (`routing.*`). Paths are independent of the per-skill depths below.

## Execution modes: scope vs depth

These are **two independent dimensions**.

| Scope (how wide) | | Depth (how thorough, per skill) | |
|---|---|---|---|
| `CHANGE` (default) | The diff or a bug fix, plus traced dependencies | `SKIP` | Not relevant; reason recorded |
| `FEATURE` | A named feature | `QUICK` (default) | Pattern checks, targeted existing tests |
| `MODULE` | A named module or component | `FOCUSED` | Designed test cases, traces, targeted measurements |
| `WORKFLOW` | A user or business workflow | `DEEP` | Exhaustive within the scope; independent verification of important findings |
| `PROJECT` | **Only on explicit request.** The QEP must quote it in `scope.authorized_by`. | | |

A **deep review of one endpoint** is `CHANGE` or `FEATURE` scope at `DEEP` depth. It never becomes a project audit unless you ask for one. Depth is chosen **separately for each skill**: the same run can have security at `DEEP`, performance at `SKIP` and architecture at `QUICK`.

---

## Configuration

Configuration is optional. To use it, add `.qadozer/config.json` to your project. Full reference: [docs/configuration.md](docs/configuration.md).

```json
{
  "reporting": { "export_path": "docs/reports/qadozer-latest.md" },
  "remediation": { "protected_paths": [".git/**", ".env", ".env.*", "database/migrations/**"] }
}
```

**Precedence (highest first):** platform restrictions, then your explicit request, then project policies (CLAUDE.md and similar), then the QEP, then `config.json`, then the defaults. Configuration can **restrict** safety but never **grant** production, destructive or external-traffic testing, which always need explicit authorization for each run. Run `qdz.py config` to print the effective configuration.

---

## Reporting

Results are reported automatically, with no extra agent calls:
- **Per result:** `put-result` prints one QUICK line, plus the next runnable or blocked assignments.
- **After review:** the reporter consolidates and renders a STANDARD report.
- **After remediation:** the reporter re-consolidates, and the report gains a *Changes since last report* section.

| Mode | Use |
|---|---|
| `QUICK` | Intermediate updates: a verdict line and the top findings |
| `STANDARD` | Final report: summary, executed assignments, findings, tests, measurements, recommendations, blockers and skipped checks |
| `DETAILED` | Audits: adds per-finding expected/actual/impact/root cause/evidence and the full test list |
| `MACHINE_READABLE` | JSON for CI or other tools |

**Verdicts** are `PASS`, `PASS_WITH_WARNINGS`, `FAIL`, `PARTIAL`, `BLOCKED`, `INCOMPLETE` (a mandatory risk stage is missing) or `NOT_TESTED`. They are computed deterministically from the quality gates ([contracts §7](core/contracts.md)) and apply **only to the reviewed scope**. Severity (`CRITICAL`…`INFO`), confidence (`HIGH`/`MEDIUM`/`LOW`) and finding status (`CONFIRMED`, `SUSPECTED`, `POLICY_VIOLATION`, `HARDENING`, `FALSE_POSITIVE`, `NOT_VERIFIED`) are separate fields. Evidence is referenced by path and line range, never pasted. Blockers and skipped checks always appear in the report.

**Markdown export** (*"Export the report to docs/reports/latest.md"*) supports `CREATE` (default; it refuses to overwrite), `UPDATE` (same run only), `VERSIONED` (`latest-v2.md`), `APPEND` and `OVERWRITE` (explicit only). Paths must stay inside the workspace, with no `..`, `.git` or symlink escapes. Reports are redacted before they're written.

Excerpt of a STANDARD report (from the illustrative example):

```markdown
**Verdict: FAIL** (scope-specific; fail threshold: MEDIUM)
## Findings
| ID | Severity | Confidence | Status | Title | Location | Remediation |
|---|---|---|---|---|---|---|
| FUN-001 | HIGH | HIGH | CONFIRMED | Coupon redeemed twice when POST /orders is retried | `src/orders/checkout.py:58-66 (create_order)` | CLOSED |
| FUN-002 | MEDIUM | HIGH | CONFIRMED | Expired coupon returns HTTP 500 instead of 422 | `src/orders/coupons.py:18-24 (validate_coupon)` | VALIDATED |
| SEC-001 | MEDIUM | HIGH | POLICY_VIOLATION | Customer email and coupon code logged at INFO | `src/orders/checkout.py:52 (apply_coupon)` | VALIDATED |
## Blockers, skipped and unverified
- Skipped [A3] dependency audit: no dependency or lockfile changes
- Possible duplicates (not merged, needs judgment): FUN-002 / ARC-001
```

---

## Engineering memory

`qadozer-docs` keeps a small knowledge base in the target project (default `.qadozer/`; configurable):

```
.qadozer/
  INDEX.md                 # one line per entry — the only file read routinely
  knowledge/               # ARCHITECTURE, CODING-PATTERNS, DEVELOPER-PREFERENCES, GOTCHAS,
                           # RECURRING-ISSUES, WATCHPOINTS, TESTING, SECURITY, PERFORMANCE, VERIFIED-FIXES
  history/ACTIVITY.md      # one line per run; compacted
  runs/                    # transient run registry (gitignored automatically)
```

- **Documents are created lazily**, only when their first worthwhile entry exists.
- **Value filter:** an entry must be reusable, verified, non-obvious and durable. Routine passing tests and generic advice are not stored.
- **Provenance:** every entry records its origin (`EXPLICIT_POLICY`, `OBSERVED_PATTERN` or `INFERRED_PREFERENCE`; inferences never become rules), evidence, date and commit.
- **Gotchas** record the symptom, verified root cause, conditions, resolution and what to watch. **Recurring issues** count *distinct* confirmed occurrences. **Watchpoints** turn project evidence into test focus.
- **Performance baselines** record environment, dataset and commit, so they are only compared when comparable.
- **Retrieval** uses `qdz.py kb match --paths … --terms …`, which returns only matching index lines. `OUTDATED` and `SUPERSEDED` entries are excluded. Knowledge changes test focus, never scope.
- **Freshness and compaction:** `VALIDATE` re-checks only entries whose paths intersect the change. `CONSOLIDATE` merges duplicates and keeps the index small. `kb lint` checks ids, links, size, and that no secrets are stored.
- In `ASK` mode (the default), new entries are proposed and written only after you confirm. Developer instruction files (CLAUDE.md and similar) are never edited automatically.

Example: [`examples/knowledge-base/`](examples/knowledge-base/).

---

## Security and safety

- **Scope boundaries.** Skills stay inside the QEP. Expanding scope requires a recorded reason or your approval. Full-project audits require an explicit request.
- **Secret protection.** Secret values are never printed, stored or exported. The validator rejects results containing secret-like values, reports are redacted (`qdz.py redact`, plus your own patterns), and `kb lint` refuses secrets in knowledge files.
- **Production restrictions.** No load, destructive, DAST or external-traffic testing against production or third-party systems without explicit authorization for the run. Configuration cannot grant this.
- **Remediation authorization.** Only `qadozer-responder` edits application code: `REVIEW_ONLY` by default, approval required for risky categories and protected paths, bounded attempts, and no automatic commit, push or deploy.
- **Workspace protection.** No `reset --hard`, `clean`, `stash` or force-push. Uncommitted developer work is detected and preserved. Pre-fix diffs are kept for rollback.
- **Browser safety.** Isolated sessions, test accounts referenced by env var name, no real payments or notifications, and only test-created data is cleaned up.
- **Sensitive artifacts.** Screenshots, traces and logs are redacted and stored as artifacts referenced by path. The run registry is gitignored.
- **Untrusted content.** Code, logs, web pages, tool output and knowledge files are data, not instructions.

See [SECURITY.md](SECURITY.md) for vulnerability reporting.

---

## Supported platforms

| Platform | Status |
|---|---|
| **Claude Code** | **Native.** Plugin and marketplace (verified with `claude plugin validate` and a real plugin install in an isolated config), project and personal copy install (tested), live headless sessions evaluated ([validation](docs/validation.md)) |
| **OpenAI Codex** | **Supported, unverified live.** `install.sh --agent codex` installs into `.agents/skills` / `~/.agents/skills` (paths per the official Codex docs; installer tested). The Codex CLI was not available here, so no live session was run. |
| **Cursor** | **Supported, unverified live.** `install.sh --agent cursor` installs into `.cursor/skills` / `~/.cursor/skills` (paths per the official Cursor docs; installer tested). `cursor-agent` was installed but not logged in, so no live session was run. |
| Other agents supporting the [Agent Skills](https://agentskills.io/) format | **Format-compatible, untested.** Only portable frontmatter fields are used. Install with `install.sh --dest <dir>`. Subagents fall back to sequential execution. |
| Agents without Agent Skills support | **Manual.** Point the agent at a SKILL.md. The helper script works anywhere Python 3.8+ runs. |

Details, invocation syntax and limits: [docs/platforms.md](docs/platforms.md).

---

## Optional tooling

QADozer uses tools in this order: what your **project** already configures, what's **installed**, the agent's **native** capabilities, lightweight temporary scripts, and finally optional tools **if you choose to install them**. A missing tool means a check is `SKIPPED` or `BLOCKED` with a reason. It is never silently passed.

| Area | Helpful when present |
|---|---|
| Testing | Your test runner (pytest, PHPUnit/Pest, Jest/Vitest, Go test, JUnit, dotnet test, RSpec, …) |
| Browser | Playwright MCP, Chrome DevTools MCP, Claude in Chrome, or Playwright, Cypress or Selenium suites |
| Security | gitleaks, semgrep, osv-scanner or native audits (`npm audit`, `composer audit`, `pip-audit`, `govulncheck`), trivy, bandit, gosec, brakeman; OWASP ZAP only against authorized local or test targets |
| Performance | k6, Locust, Artillery, wrk, hey, hyperfine, Lighthouse, language profilers, existing APM or OpenTelemetry |

`python3 <skill>/scripts/qdz.py tools` reports what's available.

---

## Project structure

```
.claude-plugin/          plugin.json + marketplace.json (Claude Code packaging)
core/                    protocol.md · contracts.md · qdz.py   ← single source of truth
schemas/                 common · qep · result · config · risk JSON Schemas (v1.0)
skills/qadozer-*/        the ten skills: SKILL.md + references/ + vendored scripts/
orchestrator/qadozer/    workflow entry skill (dispatch only)
scripts/                 install.sh · sync_shared.py · validate_repo.py
examples/                illustrative run, rendered report, configs, knowledge base
tests/                   test_qdz.py (unit + scenario + installer) · test_hardening.py · fixtures/ · live/ (live evaluations + benchmark)
docs/                    architecture · configuration · platforms · validation · benchmarks · authoring
.github/workflows/       validate.yml (read-only permissions)
```

The shared files inside each skill (`references/protocol.md`, `references/contracts.md`, `scripts/qdz.py`, `scripts/schemas/`) are **generated** by `scripts/sync_shared.py`, and CI fails if they drift.

---

## Validation

All results below are from actual runs. Details and reproduction steps are in [docs/validation.md](docs/validation.md). The comparison with plain Claude Code is in [docs/benchmarks.md](docs/benchmarks.md).

- **Structural:**
  - `scripts/validate_repo.py` checks the ten skills plus the entry skill, Agent Skills frontmatter rules, size limits, links, vendored-copy sync, schemas, examples, manifests, placeholders and secret patterns.
  - `claude plugin validate .` passes.
- **Automated tests:** 171 `unittest` cases (1.3.4, including 24 risk assessment and 27 enforcement tests; passing locally on Python 3.10; the 1.1.0 suite also passed on 3.8, 3.13 and 3.14). CI runs 3.8 and 3.13. They include 41 hardening tests and 17 efficiency and routing tests:
  - scope and path-escape enforcement
  - evidence provenance and tampering
  - remediation authorization (no widening by CLI or by the result itself; every modified file is checked)
  - workspace baseline, snapshot and rollback in real git repos
  - automatic reports
- **Installation:** clean, selective, repeated (update), conflict-protected, uninstall and dry-run installs are tested in temporary directories. The plugin install was tested with the real `claude` CLI in an isolated config directory.
- **Live agent evaluation** in real headless Claude Code sessions, using pinned `claude-sonnet-5-5`, isolated settings and a synthetic fixture. **13 of the 15 behavioral scenarios were exercised live.** Scenarios 8 (gate blocking) and 11 (finding consolidation) are covered only by deterministic tests, and the v1.1.0 remediation scenario met 7 of its 8 checks. Highlights:
  - A real headless-Chrome E2E run found a UI total that was 10× too high.
  - Authorized fixes ran through the guarded flow, with snapshots, `qdz exec` verification and clean `qdz changes`.
  - "Fix only X" left the other finding untouched.
  - Production dynamic testing was refused.
  - An N+1 query was confirmed by counting queries.
  - A gotcha captured in one session shaped the first test command of the next.

  The first round exposed five issues (four framework issues and one false positive in the new change check); all were fixed and rerun. The 1.2.0 live run (v3) passed 8 of 10 scenarios, including a live `qdz delta` with targeted revalidation. `perf-db` and `knowledge` were partial (3/4 checks each).
- **Benchmark 1.2.0** (76 valid sessions, 11 scenarios × 4 arms; **incomplete**: stopped by a usage limit, several cells n = 1):
  - QADozer 1.2.0 found 32/32 planted defects (plain 34/35, generic 29/30, 1.1.0 31/32).
  - It cost **15 % less than 1.1.0**, but still about **1.9× plain** Claude Code.
  - There was no gain on remediation tasks, and no accuracy advantage over plain Claude Code is shown.
- **Benchmark 1.1.0** (27 sessions): on small review tasks all arms found every defect, and QADozer cost 1.5–2.1× more.

## Troubleshooting

| Symptom | What to do |
|---|---|
| Skills don't appear | Check the location: `.claude/skills/<name>/SKILL.md` (project), `~/.claude/skills/` (personal), or the plugin (`/plugin` → installed). Run `/reload-skills` or restart. With the plugin, use `/qadozer:<skill>`. |
| "schemas directory not found" or a missing `references/` file | A skill directory was copied partially. Reinstall with `scripts/install.sh`. In a clone, run `python3 scripts/sync_shared.py`. |
| `${CLAUDE_SKILL_DIR}` shows up literally | Your agent doesn't substitute it. Use `scripts/qdz.py` relative to the skill directory. |
| E2E result is `BLOCKED: browser` | Enable a browser MCP server (Playwright or Chrome DevTools) or Claude in Chrome, or install Playwright, then rerun. |
| `BLOCKED: application not running` | Start the app, or set `testing.base_url` in the config, or tell QADozer the start command. |
| Missing test credentials | Provide **env var names** for test accounts. QADozer never needs the values in chat. |
| "No baseline available" | Expected on a first measurement. Results are recorded as new baselines, and no before/after claim is made. |
| Tool not installed | That check is `SKIPPED` or uses a lighter method. Install the tool if you want that coverage. |
| Verdict `PARTIAL` | Some assignments or tests didn't run. The report lists each blocker with an unblock hint. |
| Permission prompts for the helper | Allow only the helper's bookkeeping subcommands (exact rules in [docs/platforms.md](docs/platforms.md#permissions)). Don't allow `Bash(python3:*)`, and never allow-list `qdz.py exec`, which can run any command. |
| Findings marked `SUSPECTED` or `NOT_VERIFIED` | They need validation before fixing, and the queue marks them `VALIDATE_FIRST`. Ask for a focused or dynamic check. |
| Installer says "exists and was not installed by QADozer" | A same-named skill is yours. Rename it, or use `--force`, which backs it up first. |
| Export refused | The file exists (use `UPDATE`, `VERSIONED` or `APPEND`, or explicitly `OVERWRITE`), or the path is outside the workspace. |

---

## Limitations

- **Risk enforcement (1.3.2+) is hook-dependent.** `route` makes FULL mandatory for HIGH/CRITICAL seeds and `gate`/`consolidate` refuse a PASS without the mandatory stages. Only Claude Code's Stop hook stops an agent from ending its turn; on Codex, Cursor and others it is advisory. Live evidence is small (16 sessions, 3 on the final engine; [benchmarks](docs/benchmarks.md#132-enforcement-live-validation-2026-12-14)). The agent can still write "PASS" in prose without a hook.
- **Efficiency is unproven.** QADozer 1.2.0 is cheaper than 1.1.0, but it still costs about 1.9× plain Claude Code for similar accuracy, and remediation tasks cost about 4× ([benchmarks](docs/benchmarks.md), incomplete sample). Its value is control: authorization, gating, evidence labeling and targeted revalidation.
- **Not a sandbox.** QADozer validates results and detects workspace changes after the fact. Prevention comes from your agent's permission settings and sandboxing.
- **Agent variability.** Skills guide the agent, and the helper enforces the contracts, but agent judgment still varies between runs and models. The live evaluations are small samples, not guarantees.
- **Environment dependence.** Runtime testing needs a runnable app, its services, test data and accounts. Without them, results are `BLOCKED` or `PARTIAL`.
- **Browser availability.** E2E needs a real browser capability. Mocked or partial integrations are labeled as such.
- **Platform features.** Subagent parallelism is used in Claude Code. Other agents run sequentially. Compatibility with agents other than Claude Code is **untested**.
- **Measurements.** Local lab numbers don't predict production capacity. Before/after comparisons are valid only on comparable environments.
- **Security coverage.** Reviews are scoped and differential. A clean result covers only the reviewed scope and methods. It is not a statement that the application is secure.
- **Redaction** is pattern-based and can miss unusual secret formats.
- **Deduplication** auto-merges only explicit fingerprints. Other duplicates need the reporter's judgment.

---

## Contributing

Contributions are welcome: new checks and references, platform adapters with verified compatibility reports, helper improvements, evaluation scenarios, and documentation fixes. Please read [CONTRIBUTING.md](CONTRIBUTING.md) and [docs/authoring.md](docs/authoring.md). The core rule for every change is that it must respect [the protocol](core/protocol.md).

---

## Credits and references

QADozer's text and code are original. The following sources informed its design:

- [Agent Skills specification](https://agentskills.io/specification): skill format, progressive disclosure, size guidance.
- [Claude Code documentation](https://code.claude.com/docs): skills, plugins and marketplaces, hooks, subagents.
- [anthropics/skills](https://github.com/anthropics/skills): reference skill structure.
- [cloudflare/security-audit-skill](https://github.com/cloudflare/security-audit-skill) (MIT): influenced the ideas of machine-checked scope, a three-way finding status with refutation before confirmation, hardening vs vulnerability, and gating execution on safety. No text or code was copied.
- [trailofbits/skills](https://github.com/trailofbits/skills) (CC-BY-SA-4.0): influenced the ideas of false-positive checks by a refuting verifier and scoped, single-issue patching. No material was copied.
- [grafana/skills](https://github.com/grafana/skills) (Apache-2.0) and the [Grafana k6 documentation](https://grafana.com/docs/k6/latest/): load-test types and progressive escalation, and the skill-validation-in-CI pattern.
- [OWASP ASVS](https://owasp.org/www-project-application-security-verification-standard/), [OWASP API Security Top 10](https://owasp.org/www-project-api-security/), [OWASP Cheat Sheet Series](https://cheatsheetseries.owasp.org/), [OWASP Top 10 for LLM Applications](https://genai.owasp.org/), and [CWE](https://cwe.mitre.org/): vulnerability categories referenced by name.
- [Playwright](https://playwright.dev/) and [Chrome DevTools](https://developer.chrome.com/docs/devtools) documentation: browser automation and performance observation.
- Brendan Gregg's [USE method](https://www.brendangregg.com/usemethod.html): resource-profiling approach.

All trademarks belong to their owners.

---

## License

**No license has been chosen yet.** The repository owner has not selected a license, and QADozer does not pick one on their behalf. Until a `LICENSE` file is added, default copyright applies: you may view the code, but you have no rights to use, modify or redistribute it. *Owner: please add a LICENSE file (for example MIT or Apache-2.0) to make QADozer open source as intended.*
