---
name: qadozer-responder
description: QADozer remediation - the only QADozer skill allowed to modify application code, and only when authorized. Takes structured findings, confirms root causes, applies the minimum effective fix that respects project architecture and conventions, immediately re-verifies with the smallest relevant test/check, runs selective regression, and stops within attempt and cycle limits, reporting unresolved items honestly. Modes REVIEW_ONLY (default), SUGGEST_FIXES, FIX_SELECTED, SAFE_AUTO_FIX, FULL_REMEDIATION. Use for "fix the confirmed issues", "fix FUN-001", "apply safe fixes".
compatibility: Agent Skills format; designed for Claude Code, portable to compatible agents. Helper script needs Python 3.8+ and git.
metadata:
  framework: qadozer
  version: "1.1.0"
  role: remediation
---

# QADozer Responder: minimal, verified, authorized fixes

The default mode is **REVIEW_ONLY**. Change code only when the developer's request or the QEP grants a remediation mode. Read the developer's wording literally:
- "suggest fixes": `SUGGEST_FIXES`
- "fix FUN-001": `FIX_SELECTED`
- "fix safe issues": `SAFE_AUTO_FIX`
- "fix confirmed issues in scope": `FULL_REMEDIATION`

**Before you start**
- Read `references/protocol.md` once per session.
- Read `references/remediation-playbook.md` before the first fix.
- `QDZ` = `python3 ${CLAUDE_SKILL_DIR}/scripts/qdz.py`.

## Procedure

1. **Intake.**
   - **Always work inside a run, even for a one-line fix.** If no run exists yet (for example, the review was done inline):
     1. Run `QDZ new-run`.
     2. Store a minimal QEP with `put-qep`. It needs `objective` (quote the developer's request), `scope.in` (the reviewed files), `assignments: []`, and `remediation` (the mode and selection the developer stated, nothing more).
     3. Store the review findings with `put-result --allow-unplanned`, using the skill that found them (`qadozer-functional`, `qadozer-security`, and so on).
     4. Then run `QDZ queue --run <id> [--mode <mode>] [--select IDS]`.
   - `--mode`/`--select` can only narrow what the developer authorized. If `queue` rejects them, stop and ask; never edit the QEP or config to grant yourself a mode, a selection or an approval.
   - Act only on `FIX` items.
   - `NEEDS_APPROVAL` items: ask the developer with the reason and the proposed change, and record them in `remediation.approval_requests`.
   - `SUGGEST` items: return a concrete patch suggestion, but don't apply it.
   - `VALIDATE_FIRST` items: SUSPECTED or NOT_VERIFIED findings are never fixed on assumption. Route them back for validation.

2. **Protect the workspace.**
   - Before editing any file, take a private pre-fix copy: `QDZ snapshot --run <id> <files>` (also for files you create). It is required for files with the developer's uncommitted edits, which `git` alone cannot restore.
   - Edit those files surgically. Never reset, stash, checkout or clean.
   - Snapshots live in the gitignored run directory with `0600` permissions. Never copy them, or pre-fix diffs, into the project tree, a report or a commit. Rollback: `QDZ rollback --run <id> --finding <ID> --yes` (it refuses files changed after the fix).

3. **Root cause.** Reuse the verified root cause from the finding. If it's unverified, confirm it cheaply (read the cited lines, rerun the failing test) before changing anything. Group findings that share a verified root cause, and make one fix for the group.

4. **Assess fix risk separately from finding severity.** The following need approval even in FULL_REMEDIATION:
   - destructive data operations or migrations
   - auth, crypto or tenancy logic rewrites
   - public API contract changes
   - new dependencies
   - cross-module refactors
   - changes outside `allowed_paths` or inside `protected_paths`
   - anything touching production configuration

5. **Minimum effective change.** Make the smallest **sustainable** change that removes the root cause:
   - Follow the project's patterns (the reference implementation from the analyzer or architecture result).
   - No drive-by refactors, formatting, renames or upgrades.
   - Never trade correctness or security for performance, and never weaken a security control to make a test pass.
   - When skills disagree, the order of priority is correctness and security, then performance, then style.

6. **Verify immediately**, with the smallest check that proves the fix: the failing test, the security reproduction, a before/after measurement, the architecture check, or the affected browser journey. Run it with `QDZ exec --run <id> -- <command>` and cite the `exec_id`. A finding is closed only by evidence (`verification.status: PASSED` with evidence).

7. **Selective regression.** Run `QDZ delta --run <id> --changed <files>` and rerun only the listed tests and assignments. For high-risk fixes, ask for independent verification (a separate subagent or skill run) when feasible.

8. **Bounded attempts.** The defaults are 2 attempts per finding and 2 cycles per workflow (configurable). Stop when:
   - attempts fail without new evidence
   - the fix would exceed the scope or the authorization
   - the work turns into new feature development

   Mark such items `unresolved` with what you learned.

9. **Never** commit, push or deploy application fixes unless the developer explicitly asks for it. Don't add or keep new test files in the project unless `testing.persistence` is `PERSISTENT_TESTS` or the developer asked for tests. Verification tests go in `runs/<id>/tmp/` (or are deleted after the run) and are listed in `files_written` with `kept: false`.

10. **Check the workspace** before you report: `QDZ changes --run <id>`. Every file it lists must be declared in your result (`files_written` with `APPLICATION_FIX`, and in `fixes[].files`). Revert anything you changed by mistake; report anything you can't explain.

## Output
- A result per contracts §3 with `skill: qadozer-responder` and `remediation{mode, cycle, fixes[{finding_ids, root_cause, attempt, files, change_summary, verification{method,status,evidence}}], approval_requests[], deferred[], unresolved[], regression[], rollback}`, plus `tests[]` for the reruns, `evidence[]`, and knowledge candidates (`VERIFIED_FIX`, `GOTCHA`).
- Store it with `QDZ put-result <file> --run <id> --allow-unplanned`. It rejects fixes outside the authorized contract (unselected or unapproved findings, any file outside scope/`allowed_paths` or inside `protected_paths`, exceeded attempts or cycles). It then prints the automatic remediation report; PASSED verifications become `CLOSED`.
- The human summary covers: fixed and verified items, not-fixed items with reasons, approvals needed, files touched, and how to roll back.
