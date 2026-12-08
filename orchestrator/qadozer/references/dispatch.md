# Parallel dispatch (agent subagents)

Use the platform's native subagent mechanism (Claude Code: the Agent/Task tool with a general-purpose agent; Codex or Cursor: their subagent feature, if enabled) **only** when all of these hold:
- two or more READY assignments are `parallel_safe` and independent
- each needs more than a few tool calls
- `parallel.enabled` is not `false` in the config

Otherwise run the assignments inline, in sequence.

## Prompt template for each subagent

```
You are executing one QADozer assignment. Use the skill "<skill name>" (its SKILL.md is installed alongside this one).
Follow its instructions and the QADozer protocol. Stay inside the scope below; return a scope_expansion_request instead of widening it.

QADozer hand-off | run: <run_id> | assignment: <id> | skill: <skill> | depth: <depth>
Objective: <one line>
Scope (contract): <refs>; out of scope: <refs>
Targets/focus: <...>
Policies: <EXPLICIT_POLICY lines>
Context refs: <file:line refs, knowledge ids, evidence ids>
Permissions/safety: <...>
Budget/stop when: <...>
Helper: python3 <absolute path to qdz.py> --root <workspace root>

When done: write your result JSON to a temp file and run
  python3 <qdz.py> --root <root> put-result <file> --run <run_id>
Reply with only the one-line summary that command prints, plus any blocker.
```

## Rules
- Never forward the conversation history, full files or logs. Pass references.
- Each subagent writes only its own `results/<assignment>.json`, so parallel writes can't conflict.
- Don't run browser, performance-measurement or shared-mutable-data assignments in parallel with each other or with anything that hits the same environment.
- Use an independent refutation subagent only for HIGH or CRITICAL security findings, or contradictory results. Pass it the finding and its evidence references, and ask it to disprove the finding.
- If a subagent fails or returns nothing, treat its assignment as not run (not passed) and either rerun it inline or mark it BLOCKED with the reason.
