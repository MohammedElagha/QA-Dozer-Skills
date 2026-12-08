# Platforms and compatibility

QADozer separates the following layers:
- **portable skill instructions**: SKILL.md bodies and their `references/`
- **shared contracts and helper**: `scripts/`
- **platform-specific packaging**: the Claude Code plugin and marketplace manifests
- **platform features used opportunistically**: subagents and browser tools

## Compatibility matrix

| Capability | Claude Code | Other Agent Skills–compatible agents | Agents without Agent Skills support |
|---|---|---|---|
| Skill format (SKILL.md, portable frontmatter only) | **Native.** Verified with `claude plugin validate` and a real plugin install | **Native format.** Frontmatter follows the agentskills.io spec. Individual agents are **untested** | Manual: paste or point the agent at a SKILL.md |
| Installation | **Native.** Plugin marketplace, or `install.sh --project` / `--user` (tested) | **Adapter.** `install.sh --dest <agent skills dir>` (copy mechanics tested; agent loading untested) | Manual |
| Automatic skill selection from description | Native | Depends on the agent | Manual |
| Explicit invocation | `/qadozer:<skill>` (plugin) or `/<skill>` (installed copy) | The agent's own mechanism | Manual |
| `${CLAUDE_SKILL_DIR}` path substitution in instructions | Native | **Limited.** Not substituted; SKILL.md says to use the skill's own `scripts/` path instead | Same |
| Helper `qdz.py` (registry, reports, validation) | Native (needs Python 3.8+) | Native wherever the agent can run Python 3.8+ | Can be run by a human |
| Parallel execution via subagents | Supported (Agent tool, used only for independent non-trivial assignments) | **Limited.** Sequential fallback, same plan and results | Sequential |
| Lifecycle hooks | Not used (no skill-level events exist); orchestration-level dispatch instead | Same | Same |
| Real browser E2E | Supported when a browser capability exists: Playwright MCP, Chrome DevTools MCP, Claude in Chrome, or an installed Playwright, Cypress or Selenium. **Verified live** with `@playwright/mcp` 0.0.86 driving headless Chrome | Same, if the agent has an equivalent tool | Otherwise results are `BLOCKED` |
| Live behavioral evaluation | 13 of 15 scenarios live (8 and 11 only unit-tested), plus a 27-session benchmark (see [validation.md](validation.md), [benchmarks.md](benchmarks.md)) | **Not performed.** `cursor-agent` was present but not logged in, and no other compatible agent was available | Not performed |
| Python for the helper | **Verified** on 3.8.20, 3.10.12, 3.13.13 and 3.14.7 (full test suite); CI runs 3.8 and 3.13 | Same helper | Same |

"Untested" means the format follows the open specification but no run on that agent has been performed here. File an issue with your results to help fill in the matrix.

## Claude Code

### Plugin (recommended)

```text
/plugin marketplace add MohammedElagha/QA-Dozer-Skills
/plugin install qadozer@qa-dozer-skills
```

The shell equivalents are `claude plugin marketplace add MohammedElagha/QA-Dozer-Skills` and `claude plugin install qadozer@qa-dozer-skills`. Plugin skills are namespaced: `/qadozer:qadozer`, `/qadozer:qadozer-security`, and so on. Natural-language requests ("use QADozer to review my changes") also work, because Claude selects skills from their descriptions. To update, run `claude plugin update qadozer@qa-dozer-skills` (or use `/plugin`). To remove, use `claude plugin uninstall qadozer@qa-dozer-skills`.

### Copy install (project or personal)

```bash
git clone https://github.com/MohammedElagha/QA-Dozer-Skills.git
QA-Dozer-Skills/scripts/install.sh --project /path/to/your/project   # → .claude/skills/
QA-Dozer-Skills/scripts/install.sh --user                            # → ~/.claude/skills/
```

Copied skills are invoked without a namespace: `/qadozer`, `/qadozer-security`, and so on.

### Permissions

The skills don't use `allowed-tools`, so Claude Code's normal permission prompts apply. QADozer never edits your settings.

**Don't allow `Bash(python3:*)`.** It lets the agent run any Python code without asking, which is far more than QADozer needs. If the prompts for the helper bother you, allow only its bookkeeping subcommands (least privilege). Add this to `.claude/settings.local.json` or `~/.claude/settings.json`:

```json
{
  "permissions": {
    "allow": [
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py route)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py route *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py template *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py new-run *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py put-qep *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py put-result *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py validate *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py schedule *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py status *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py consolidate *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py report *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py queue *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py delta *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py changes *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py kb *)",
      "Bash(python3 */skills/qadozer-*/scripts/qdz.py tools)"
    ]
  }
}
```

Keep these subcommands behind a prompt. Never allow-list them:

| Subcommand | Why it must stay behind a prompt |
|---|---|
| `exec` | Runs any command it is given. Allowing it is equivalent to unrestricted Bash. Verified: an allow rule for `qdz.py exec *` let `exec -- echo hi` run unprompted. |
| `rollback`, `snapshot` | Write application files. |
| `clean` | Deletes run directories. |

`route` and `template` only read: `route` runs `git diff`/`git ls-files` and reads test files' import lines; `template` prints JSON. The FAST path's single routing call is `qdz.py route; git diff`. Claude Code checks each part of that chain separately, so `git diff` needs its own rule (or a prompt).
| `report --out` | Writes into the project. `report` without `--out` only reads, but the pattern above can't tell the two apart, so remove `report` from the list if you want export prompts. |

What was checked with Claude Code 2.1.337 in headless mode, passing the rules through `--settings`:
- A rule of the form `Bash(python3 */scripts/qdz.py status *)` allowed the matching command.
- An unlisted subcommand (`config`) was refused.
- A chained command (`qdz.py status … && touch file`) was refused, because Claude Code checks each part of a chain separately.

Project-level `.claude/settings.json` allow rules apply only after you accept the workspace trust dialog.

The `*/skills/qadozer-*/` part matches any directory named like a QADozer skill, including one inside an untrusted repository you open. For the strictest setup, replace `*` with your absolute install path (`~/.claude/skills`, the plugin cache, or your project's `.claude/skills`).

## Other agents

Install into the directory your agent reads skills from:

```bash
scripts/install.sh --dest /path/to/agent/skills
```

Every skill is self-contained: its protocol, contracts, schemas and helper are vendored inside it. If your agent doesn't substitute `${CLAUDE_SKILL_DIR}`, the skill instructions tell it to use `scripts/qdz.py` relative to the skill directory.
