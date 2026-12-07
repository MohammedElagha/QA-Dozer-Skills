# Changelog

All notable changes to this project are documented here. The project uses [Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-12-07

### Added
- Core protocol (`core/protocol.md`) and shared contracts (`core/contracts.md`, `schemas/` v1.0: QEP, unified result, finding, evidence, config).
- Nine specialized skills: analyzer, architecture, functional, security, performance, e2e, reporter, responder, docs.
- `qadozer` workflow entry skill (dependency-aware orchestration, optional subagent dispatch, bounded remediation loop).
- `qdz.py` stdlib helper: run registry, validation, gate-aware scheduling, consolidation and deduplication, verdicts, QUICK/STANDARD/DETAILED/MACHINE_READABLE reports, safe Markdown export (CREATE/UPDATE/OVERWRITE/APPEND/VERSIONED), redaction, remediation queue, delta revalidation, knowledge index lookup and lint, tool detection, configuration.
- Claude Code plugin + marketplace manifests; `install.sh` for project, personal and arbitrary Agent Skills directories (install, update, selective, uninstall, dry run, conflict protection).
- Validation: repository validator, 59 unit/scenario/installer tests, live headless Claude Code evaluation harness, GitHub Actions workflow.
- Documentation: README, architecture, configuration, platforms, validation, authoring; worked example and knowledge-base example.
