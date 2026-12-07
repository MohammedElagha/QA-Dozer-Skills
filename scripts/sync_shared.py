#!/usr/bin/env python3
"""Vendor QADozer shared resources into every skill (single source of truth).

Sources (edit these only):
  core/protocol.md   -> <skill>/references/protocol.md
  core/contracts.md  -> <skill>/references/contracts.md
  core/qdz.py        -> <skill>/scripts/qdz.py
  schemas/*.json     -> <skill>/scripts/schemas/*.json

Each skill stays self-contained, so a single skill copied anywhere still works.

Usage:  python3 scripts/sync_shared.py          # write copies
        python3 scripts/sync_shared.py --check  # exit 1 if any copy is stale (CI)
"""
import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MD_HEADER = "<!-- GENERATED from {src} by scripts/sync_shared.py - edit the source, not this copy. -->\n"


def skill_dirs():
    dirs = sorted(p.parent for p in (REPO / "skills").glob("*/SKILL.md"))
    dirs += sorted(p.parent for p in (REPO / "orchestrator").glob("*/SKILL.md"))
    return dirs


def expected_files():
    out = {}
    proto = (REPO / "core/protocol.md").read_text(encoding="utf-8")
    contracts = (REPO / "core/contracts.md").read_text(encoding="utf-8")
    qdz = (REPO / "core/qdz.py").read_bytes()
    schemas = {p.name: p.read_bytes() for p in sorted((REPO / "schemas").glob("*.json"))}
    for d in skill_dirs():
        out[d / "references/protocol.md"] = (MD_HEADER.format(src="core/protocol.md") + proto).encode("utf-8")
        out[d / "references/contracts.md"] = (MD_HEADER.format(src="core/contracts.md") + contracts).encode("utf-8")
        out[d / "scripts/qdz.py"] = qdz
        for name, data in schemas.items():
            out[d / "scripts/schemas" / name] = data
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    stale = []
    for path, data in expected_files().items():
        current = path.read_bytes() if path.exists() else None
        if current != data:
            stale.append(path)
            if not args.check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                if path.suffix == ".py":
                    path.chmod(0o755)
    # stale extra schema files in skills
    names = {p.name for p in (REPO / "schemas").glob("*.json")}
    for d in skill_dirs():
        for p in (d / "scripts/schemas").glob("*.json"):
            if p.name not in names:
                stale.append(p)
                if not args.check:
                    p.unlink()
    rel = [str(p.relative_to(REPO)) for p in stale]
    if args.check:
        if rel:
            print("stale vendored files (run python3 scripts/sync_shared.py):\n  " + "\n  ".join(rel))
            return 1
        print(f"vendored shared resources up to date ({len(skill_dirs())} skills)")
        return 0
    print(f"synced {len(rel)} file(s) across {len(skill_dirs())} skills")
    return 0


if __name__ == "__main__":
    sys.exit(main())
