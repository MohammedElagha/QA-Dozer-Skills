# Contributing to QADozer

Thank you for helping improve QADozer. All contributions must keep the core principle intact: **scope is a contract, not a suggestion.** They must also keep the rest of the [core protocol](core/protocol.md).

## Ways to contribute
- **New checks or references** for a skill. Write them as questions answered with evidence, scoped to the change triggers that select them.
- **Platform adapters** and verified compatibility reports for other Agent Skills–compatible agents.
- **Helper (`qdz.py`) improvements** for deterministic, mechanical work.
- **Evaluation scenarios.** Add fixtures and checks under `tests/`.
- **Documentation fixes.**

Read [docs/authoring.md](docs/authoring.md) before changing a skill or the helper.

## Rules
1. Edit shared files only in `core/` and `schemas/`, then run `python3 scripts/sync_shared.py`.
2. SKILL.md frontmatter stays portable (`name`, `description`, `license`, `compatibility`, `metadata`, `allowed-tools`).
3. Only `qadozer-responder` may modify application code. Never weaken this rule.
4. No fabricated results in examples. Mark illustrative data as illustrative.
5. No secrets, real customer data or unredacted artifacts anywhere in the repository. Synthetic secret-like test fixtures must carry the marker `qadozer:allow-secret-fixture`.
6. Don't claim compatibility or performance improvements that you haven't verified.
7. Keep it small. Don't add new agents, hooks, scripts or documents unless they do real work.

## Before opening a pull request
```bash
python3 scripts/sync_shared.py --check
python3 scripts/validate_repo.py
python3 -m unittest discover -s tests -v
```
Describe what you changed and how you verified it. If you ran a live evaluation (`tests/live/run_live_eval.py`), include its summary.
