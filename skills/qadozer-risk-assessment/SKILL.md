---
name: qadozer-risk-assessment
description: QADozer risk assessment - turns the analyzer's findings and the git diff into per-category risk levels (LOW to CRITICAL), then generates the risk-driven checks, depths, gates and order of the QEP; also reassesses only the categories affected by new findings or scope growth. Use after qadozer-analyzer on STANDARD or FULL work, or for "assess the risk of this change". Does not test or fix code.
compatibility: Agent Skills format; works with Claude Code, OpenAI Codex, Cursor and other compatible agents. Helper script needs Python 3.8+ and git.
metadata:
  framework: qadozer
  version: "1.3.2"
  role: planning
---

# QADozer Risk Assessment: what matters, and so what must be tested

Analysis identifies what changed. **Risk assessment determines what matters. The QEP determines what must be tested.** You consume the analyzer's output and the diff. You never re-explore the codebase, run specialized tests or edit application code.

**Before you start**
- Read `references/protocol.md` once per session unless a QADozer `protocol.md` is already in this conversation.
- `QDZ` means `python3 <skill-dir>/scripts/qdz.py`, where `<skill-dir>` is this skill's directory: `${CLAUDE_SKILL_DIR}` if your agent substituted it, otherwise the absolute path of the folder containing this SKILL.md.
- Read `references/risk-model.md` when you need the category definitions, level rules or the check table.

## Procedure
1. **Seed (one call).** `QDZ risk seed [--base <ref>] > <scratch>/risk.json`. It reads only the diff, so it costs almost nothing. It sets levels from paths, constructs, size and `risk.*` project rules in the config.
2. **Refine from evidence you already have.** Use the analyzer's scope, `dependencies`, `impact`, `risk.factors` and `suspected_issues`, the matched knowledge entries, and project docs. Do not scan the repository.
   - Raise a category when the evidence supports it (callers, money, tenancy, irreversible operations, public contracts, shared components).
   - Lower a seeded level only with a cited reason in `evidence`. Never lower a level set by a project rule or sensitive path.
   - Per category, set `level`, `evidence_state` (`OBSERVED` you saw it, `INFERRED` reasoned, `MISSING` you could not look), `evidence`, `triggers`, `refs`, and `scenarios` (specific edge cases for this change). Add `factors` (impact, likelihood, blast_radius, reversibility) when they decide the level.
   - Set `affected.files|features|dependencies` and `ui_touched`. List `unknowns` and `limitations` honestly.
3. **Plan.** `QDZ risk plan <risk.json> --run <id> [--mode <path the user or route selected>]`. It validates the assessment, writes the checks into the run's QEP (the analyzer's draft: scope, oracle, context), and prints the result described below. Without `--run` it only previews.
4. **Hand off.** Report the printed escalations and conflicts in one line each. The orchestrator then runs the QEP.

## Rules that cannot be argued away
- **Overall risk is the maximum category, never an average.** A CRITICAL security or data category cannot be diluted by low ones.
- **Missing evidence raises uncertainty.** An omitted category or `MISSING` evidence on security, data, business or API raises the level to `risk.unknown_floor` (default MEDIUM) and lowers confidence. Absence of evidence is not safety.
- **Mandatory gates.** HIGH+ security requires static security at FOCUSED+. HIGH+ data requires functional at FOCUSED+ and static security. They are stored in `qep.risk.gates`; `QDZ validate qep` and `put-qep` reject a QEP that removes, skips or downgrades one, and the verdict cannot PASS while one is not executed.
- **The selected mode can only be raised.** FAST, STANDARD or FULL chosen by the user or by `route` is escalated to the risk-required path (LOW -> FAST, MEDIUM -> STANDARD, HIGH or CRITICAL -> FULL) and the escalation is reported, never applied silently. A required skill that is disabled in config is reported as a conflict.
- **Depth follows the category, not the overall level.** HIGH data risk gives deep functional and data checks, not E2E or performance runs. Skipped checks are recorded with their justification.

## Output
`risk plan` prints one compact JSON object: `overall`, `categories`, `confidence`, `path` and `required_path`, `escalations`, `conflicts`, `evidence` (triggers per MEDIUM+ category), `affected`, `required` (assignment id, skill, mode, depth, categories), `gates`, `skipped` (with reasons), `order` (waves; `parallel` lists what can run together), `unknowns`, `limitations`. The same facts are stored in `qep.risk` and each assignment's `risk_categories`, so the plan, not the final report, carries the assessment.

## Reassessment
Reassess only when new critical findings appear, an unknown dependency is found, a fix adds changes, or the scope grows. Write a small JSON with **only the categories that changed** (and any new `affected` entries), then `QDZ risk reassess <update.json> --run <id>`. It merges into the stored assessment and prints `plan_changes`: `added` (new checks), `invalidated` (deepened or widened checks; their old results move to history so they rerun) and `unchanged` (kept, not rerun). Planned checks and gates are never removed or downgraded. Then run only the new READY assignments (`QDZ schedule`); do not restart the workflow.
