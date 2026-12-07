# Authoring and extending QADozer

This page covers adding checks, references, platform adapters or helper features without breaking the core protocol.

## Ground rules

1. **Edit shared sources only.** Edit `core/protocol.md`, `core/contracts.md`, `core/qdz.py` and `schemas/`, then run `python3 scripts/sync_shared.py`. Never edit the vendored copies under `skills/*/references/{protocol,contracts}.md` or `skills/*/scripts/`, because CI rejects stale copies.
2. **Keep frontmatter portable.** Use only `name`, `description`, `license`, `compatibility`, `metadata` (string values) and `allowed-tools`. `name` must equal the directory name.
3. **Keep SKILL.md operational.** Write it as a procedure, with inputs, outputs and boundaries. Domain depth goes in `references/<topic>.md`, which is loaded by section. The hard limit is 500 lines. Aim for under ~120.
4. **Use references one level deep.** SKILL.md links directly to the files it uses (`references/x.md`, `scripts/qdz.py`), with no `../` paths.
5. **Use one contract family.** New result data goes into the unified result (`schemas/result.schema.json`), not into a new per-skill schema. Extend the schema with optional fields, bump `schema_version` only for breaking changes, and update `core/contracts.md`.
6. **Protocol first.** Every new behavior must respect scope-as-contract, minimal context, evidence-based conclusions and the code-modification policy. In particular, no skill other than the responder modifies application code.

## Adding a check to a skill

- Put it in the skill's reference file, under the area where it applies, written as a *question answered with evidence* rather than a generic tip.
- State when it applies, which triggers in a diff select it, and what evidence confirms it.
- If it needs a tool, add it to the skill's tools reference with a **scoped** invocation and the fallback for when the tool is missing.

## Adding a platform adapter

- Keep skill bodies platform-neutral. Platform-specific invocation or packaging goes in `docs/platforms.md` and the packaging files: the plugin manifests now, or an `adapters/<platform>/` directory once a second platform needs real files.
- Only claim support that you have verified. Update the compatibility matrix honestly: native, adapter, limited, manual or untested.

## Changing the helper

- Stdlib only, Python 3.8+.
- Add tests to `tests/test_qdz.py`. Scenario-related tests reference the scenario numbers in `docs/validation.md`.
- Deterministic behavior only. Anything that needs engineering judgment belongs in a skill's instructions, not in a script that creates false confidence.

## Local checks before a pull request

```bash
python3 scripts/sync_shared.py --check
python3 scripts/validate_repo.py
python3 -m unittest discover -s tests -v
claude plugin validate .            # if Claude Code is installed
```
