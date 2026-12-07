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
| Real browser E2E | Supported when a browser capability exists: Playwright MCP, Chrome DevTools MCP, Claude in Chrome, or an installed Playwright, Cypress or Selenium | Same, if the agent has an equivalent tool | Otherwise results are `BLOCKED` |
| Live behavioral evaluation | Performed for 3 scenarios (see [validation.md](validation.md)) | **Not performed** | Not performed |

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

The skills don't use `allowed-tools`, so Claude Code's normal permission prompts apply. To reduce prompts for the helper, you can allow `Bash(python3:*)` or the specific helper path in your own settings. That choice is yours, and QADozer never edits your settings.

## Other agents

Install into the directory your agent reads skills from:

```bash
scripts/install.sh --dest /path/to/agent/skills
```

Every skill is self-contained: its protocol, contracts, schemas and helper are vendored inside it. If your agent doesn't substitute `${CLAUDE_SKILL_DIR}`, the skill instructions tell it to use `scripts/qdz.py` relative to the skill directory.
