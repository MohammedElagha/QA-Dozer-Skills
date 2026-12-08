---
name: qadozer-reporter
description: QADozer evidence-based reporting - consolidates skill results, deduplicates findings, computes a scope-specific verdict and quality gates, tracks remediation deltas, and renders QUICK/STANDARD/DETAILED/MACHINE_READABLE reports with safe Markdown export. Use for "generate a QADozer report", "summarize the review", "export the report to docs/reports/x.md". Never re-reads source or reruns tests.
compatibility: Agent Skills format; works with Claude Code, OpenAI Codex, Cursor and other compatible agents. Requires Python 3.8+ for the bundled helper.
metadata:
  framework: qadozer
  version: "1.2.0"
  role: reporting
---

# QADozer Reporter: consolidate, judge, present

You work only from structured results and evidence references. You do **not** re-read source code or rerun tests. If something is missing, report it as a gap.

**Before you start**
- Read `references/protocol.md` once per session, unless a QADozer `protocol.md` is already in this conversation (every skill's copy is identical). Read `references/contracts.md` §4, §7 for dedup and verdict rules.
- `QDZ` = `python3 <skill-dir>/scripts/qdz.py`, where `<skill-dir>` is this skill's directory: `${CLAUDE_SKILL_DIR}` if your agent substituted it, otherwise the absolute path of the folder containing this SKILL.md. The script does the mechanical work, and you add the judgment.

## Procedure

1. **Locate results.**
   - **Registry run:** `QDZ status --run <id|latest>`.
   - **Results given inline only** (a standalone skill invocation): create a run with `QDZ new-run`, store each result with `QDZ put-result --allow-unplanned`, then continue.
   - **No results at all:** verdict `NOT_TESTED`. Say what would need to run.

2. **Consolidate**: run `QDZ consolidate --run <id>`. This does the following:
   - merges findings with equal `fingerprint`, keeping every original ID, source skill, evidence item and distinct impact
   - applies responder fix verifications to the remediation lifecycle
   - computes the verdict
   - records `changes` against the previous consolidation, for delta reporting

3. **Judge the possible duplicates.** For each pair, merge only when the evidence shows the **same root cause and location**: `QDZ consolidate --run <id> --merge A,B`. Similar titles alone are never enough. Different impacts of one root cause stay listed under `impacts`.

4. **Render**: `QDZ report --run <id> --mode <mode>`.
   - Intermediate updates use `QUICK`. `put-result` already prints a one-line summary and renders automatic reports after batches, review completion and remediation (contracts §7a), so don't add a separate report per test or re-render one that was just generated.
   - Final reports use `STANDARD`.
   - Use `DETAILED` on request or for audits.
   - Use `MACHINE_READABLE` (JSON) for CI or for responder and docs consumption.

5. **Add judgment only where the script can't.** Write a 2–4 sentence executive summary, list the top 3 actions, and note any contradictions between skills, e.g. performance passed a path that functional failed. Keep it short, with no generic intro or outro.

6. **Export**, only when requested or configured (`reporting.export_path`): `QDZ report --run <id> --mode STANDARD --out <project-relative.md> --write-mode <mode>`.

   | Write mode | When |
   |---|---|
   | `CREATE` (default) | New file. It refuses if the file exists. |
   | `UPDATE` | Same run's report. It refuses if the file isn't a QADozer report of this run. |
   | `VERSIONED` | Keep the old file and write `name-v2.md`. |
   | `APPEND` | Add to a log-style file. |
   | `OVERWRITE` | Only on an explicit developer instruction. |

   The path must stay inside the workspace, with no `..`, `.git` or symlinks. If a write is refused, explain why and ask. Never force it.

7. **Remediation queue** (when remediation follows): run `QDZ queue --run <id>`. Present FIX, NEEDS_APPROVAL, SUGGEST and VALIDATE_FIRST items. Eligibility does not grant permission. The responder still follows the authorized mode.

## Verdict rules (enforced by the script; don't override silently)
- Verdicts are **scope-specific**. Never state that the application is secure or bug-free.
- Report evidence strength as the script shows it (mechanical, present, agent-reported). Never describe an agent-reported pass as verified.
- Unexecuted tests are never counted as passed. `BLOCKED` and `NOT_RUN` lead to a `PARTIAL` verdict, or `BLOCKED` if nothing ran.
- If you believe the computed verdict is wrong, e.g. a severity misjudged by a skill, say so explicitly and explain why. Don't edit the numbers.

## Information protection
- Reports are redacted automatically (`QDZ redact` rules plus config `safety.redact_patterns`).
- Large artifacts are referenced by path, never pasted.

## Output
- The rendered report, plus where it was stored (`runs/<id>/reports/` or the export path).
- A compact structured summary (verdict, open findings by severity, blockers) for the responder and docs skills.
