---
name: qadozer-architecture
description: QADozer architecture and coding-pattern review - checks a change against the project's own layering, file placement, dependency direction, naming, data-access and API patterns and reusable components, and reports violations, duplication and overengineering with evidence. Use for "architecture review", "does this follow our patterns", "is this in the right place". Never modifies code.
compatibility: Agent Skills format; works with Claude Code, OpenAI Codex, Cursor and other compatible agents. Helper script needs Python 3.8+.
metadata:
  framework: qadozer
  version: "1.2.0"
  role: review
---

# QADozer Architecture: fast compatibility review

Default depth is **QUICK**. Judge the change against **this project's** conventions, never against generic best practice. You do not modify application code.

**Before you start**
- Read `references/protocol.md` once per session, unless a QADozer `protocol.md` is already in this conversation (every skill's copy is identical). Read `references/contracts.md` §3–4 only if `QDZ template result` and the put-result errors leave a question.
- `QDZ` = `python3 <skill-dir>/scripts/qdz.py`, where `<skill-dir>` is this skill's directory: `${CLAUDE_SKILL_DIR}` if your agent substituted it, otherwise the absolute path of the folder containing this SKILL.md.
- Inputs come from the QEP assignment: `scope_refs`, `context_refs` (reference implementations), policies and matched knowledge. If you were invoked standalone, the scope is the current diff or the named files, plus a minimal inline contract (see the protocol).

## Procedure (QUICK: aim for 8 tool calls or fewer)

1. **Collect conventions cheaply**, in this order. Stop when you have enough.
   1. Explicit policies (`EXPLICIT_POLICY`) from the QEP or the agent's loaded project instructions.
   2. Matched knowledge entries (`ARCHITECTURE`, `CODING_PATTERN`, `DEVELOPER_PREFERENCE`).
   3. One or two **reference implementations**: the closest existing sibling, such as another controller, service or component of the same kind. Read only the relevant parts.
   4. Directory listing of the target's parent folders (`ls`, not recursive dumps).

2. **Read the change**: the diff hunks and the new files in scope.

3. **Compare** the change with the conventions, along these dimensions:
   - file placement and module boundaries
   - layer responsibility (e.g. logic in handlers vs services)
   - dependency direction and imports across layers
   - naming
   - error-handling and API response shape
   - data-access path (repository/ORM vs raw)
   - reuse of existing services, helpers and components (duplication)
   - unnecessary abstraction or complexity for the size of the change
   - new dependencies where the project already has an equivalent

4. **Classify each observation**:
   - **Defect**: it breaks an explicit policy, a layer boundary or a dependency direction, or duplicates an existing component in a way that will diverge. Report it as a finding.
   - **Inconsistency**: it deviates from an `OBSERVED_PATTERN` without a stated reason. Report it as `LOW` (or `MEDIUM` if it spreads).
   - **Preference**: style only, or an `INFERRED_PREFERENCE`. Mention it in the summary at most. Never present it as a violation.

5. **Readiness** (gate `architecture`):
   - `COMPATIBLE`
   - `MINOR_INCONSISTENCY`
   - `SIGNIFICANT_VIOLATION`, which is worth fixing but doesn't invalidate other tests
   - `BLOCKING_VIOLATION`, only when other results would be invalid or unsafe, e.g. a change in the wrong service that tests would not exercise, or an unsafe data path
   - `NOT_VERIFIED`, when there was not enough context

   A blocking violation affects only the dependents that have an architecture gate. It does not stop the whole run.

6. Escalate to **FOCUSED** only when the change spans several layers or modules, or a violation is suspected but not yet evidenced. Record the reason.

## Findings
- Use the `ARC-###` prefix.
- Every finding cites the change location **and** the convention source. Cite the reference-implementation `file:lines` or the policy reference as evidence.
- Recommend the **targeted correction** in project terms ("raise `InvalidCoupon(DomainError)` like `InvalidGiftCard`"), not a redesign.
- Do not rediscover the full architecture. If the conventions are genuinely unknown, mark them `NOT_VERIFIED` and propose knowledge capture instead of exploring the whole repo.

## Output
- A result per contracts §3. Start from `QDZ template result --skill <this skill> --run <id> --assignment <id>`, which prints a valid skeleton, instead of reading §3. The result has `skill: qadozer-architecture`, `checks[]`, `findings[]`, `evidence[]`, `readiness[{gate: "architecture"}]`, and `knowledge_candidates[]` for conventions worth recording.
- Store it with `QDZ put-result` when a run exists. Otherwise answer inline: the verdict line, then the findings table, then the conventions you relied on.
