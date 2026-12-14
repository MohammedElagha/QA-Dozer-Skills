#!/usr/bin/env python3
"""Structural validation of the QADozer repository (used locally and in CI).

Checks: the nine skills + orchestrator exist; SKILL.md frontmatter follows the Agent Skills
specification (portable fields only); size guidance; relative links resolve; vendored copies are in
sync; schemas parse; examples validate; plugin manifests are coherent; no placeholders; no secrets.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "core"))
import qdz  # noqa: E402

REQUIRED = ["qadozer-analyzer", "qadozer-architecture", "qadozer-functional", "qadozer-security",
            "qadozer-performance", "qadozer-e2e", "qadozer-reporter", "qadozer-responder", "qadozer-docs", "qadozer-risk-assessment"]
PORTABLE_FIELDS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TEXT_EXT = {".md", ".py", ".sh", ".json", ".yml", ".yaml", ".txt", ".js", ".toml"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".qadozer"}
ALLOW_SECRET_MARK = "qadozer:allow-secret-fixture"

errors, warnings = [], []


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


def parse_frontmatter(text, where):
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        err(f"{where}: frontmatter must start on line 1 with '---'")
        return None, text
    try:
        end = lines[1:].index("---") + 1
    except ValueError:
        err(f"{where}: unterminated frontmatter")
        return None, text
    fm, current = {}, None
    for raw in lines[1:end]:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if raw.startswith(" ") or raw.startswith("\t"):
            if current is None or not isinstance(fm.get(current), dict):
                err(f"{where}: unexpected indented line: {raw!r}")
                continue
            k, _, v = raw.strip().partition(":")
            v = v.strip()
            if not (v.startswith('"') and v.endswith('"')) and not re.fullmatch(r"[A-Za-z0-9 ._/@+-]+", v):
                err(f"{where}: metadata.{k} must be a plain or double-quoted string")
            fm[current][k.strip()] = v.strip('"')
            continue
        k, sep, v = raw.partition(":")
        if not sep:
            err(f"{where}: bad frontmatter line {raw!r}")
            continue
        k, v = k.strip(), v.strip()
        if v == "":
            fm[k] = {}
        else:
            if v.startswith('"') and v.endswith('"'):
                v = v[1:-1]
            if ": " in v and not raw.strip().startswith("description"):
                pass
            fm[k] = v
        current = k
    return fm, "\n".join(lines[end + 1:])


def check_skill(d: Path, expect_name: str):
    where = str(d.relative_to(REPO))
    sk = d / "SKILL.md"
    if not sk.is_file():
        err(f"{where}: missing SKILL.md")
        return
    text = sk.read_text(encoding="utf-8")
    fm, body = parse_frontmatter(text, where)
    if fm is None:
        return
    extra = set(fm) - PORTABLE_FIELDS
    if extra:
        err(f"{where}: non-portable frontmatter fields {sorted(extra)}")
    name = fm.get("name", "")
    if name != expect_name or name != d.name:
        err(f"{where}: name '{name}' must equal directory name '{d.name}'")
    if not NAME_RE.fullmatch(name or "x-") or len(name) > 64:
        err(f"{where}: invalid name '{name}'")
    desc = fm.get("description", "")
    if not (1 <= len(desc) <= 1024):
        err(f"{where}: description length {len(desc)} not in 1..1024")
    if ": " in desc:
        warn(f"{where}: description contains ': ' (YAML-sensitive); keep it unquoted-safe")
    comp = fm.get("compatibility")
    if comp is not None and not (1 <= len(comp) <= 500):
        err(f"{where}: compatibility length {len(comp)} not in 1..500")
    if "metadata" in fm and not isinstance(fm["metadata"], dict):
        err(f"{where}: metadata must be a mapping")
    n_lines = len(text.splitlines())
    if n_lines > 500:
        err(f"{where}: SKILL.md has {n_lines} lines (> 500)")
    if len(body) / 4 > 5000:
        warn(f"{where}: SKILL.md body ~{len(body) // 4} tokens (> 5000 recommended)")
    for ref in set(re.findall(r"`(references/[\w./-]+\.md)`", body)) | set(re.findall(r"`(scripts/[\w./-]+)`", body)):
        if not (d / ref).exists():
            err(f"{where}: referenced file {ref} does not exist")
    for must in ("references/protocol.md", "references/contracts.md", "scripts/qdz.py", "scripts/schemas/common.schema.json"):
        if not (d / must).exists():
            err(f"{where}: missing vendored {must}")
    for p in d.rglob("*"):
        if p.is_file() and ".." in str(p.relative_to(d)):
            err(f"{where}: unexpected path {p}")


def check_links():
    for md in REPO.rglob("*.md"):
        if set(md.relative_to(REPO).parts) & SKIP_DIRS:
            continue
        text = md.read_text(encoding="utf-8")
        text = re.sub(r"```.*?```", "", text, flags=re.S)
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if re.match(r"^(https?:|mailto:|#)", target):
                continue
            path = target.split("#")[0]
            if path and not (md.parent / path).exists():
                err(f"{md.relative_to(REPO)}: broken link {target}")


def iter_text_files():
    try:
        out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=REPO,
                             capture_output=True, text=True, timeout=30)
        files = [REPO / f for f in out.stdout.splitlines()] if out.returncode == 0 else []
    except OSError:
        files = []
    if not files:
        files = [p for p in REPO.rglob("*") if p.is_file() and not (set(p.relative_to(REPO).parts) & SKIP_DIRS)]
    return [f for f in files if f.suffix in TEXT_EXT and f.is_file()]


def check_placeholders_and_secrets():
    placeholder = re.compile(r"\b(TODO|TBD|FIXME)\b|lorem ipsum|<insert[ -]", re.I)
    for f in iter_text_files():
        rel = f.relative_to(REPO)
        text = f.read_text(encoding="utf-8", errors="replace")
        if rel.parts[0] != "scripts" and placeholder.search(text):
            for n, line in enumerate(text.splitlines(), 1):
                if placeholder.search(line):
                    err(f"{rel}:{n}: placeholder text")
                    break
        if ALLOW_SECRET_MARK in text or rel.name == "qdz.py" or rel.parts[0] == "schemas" or "schemas" in rel.parts:
            continue
        _, hits = qdz.redact_text(text)
        if hits:
            err(f"{rel}: {hits} secret-like value(s) (redact, or mark synthetic fixtures with '{ALLOW_SECRET_MARK}')")


def check_manifests():
    pj = REPO / ".claude-plugin/plugin.json"
    mj = REPO / ".claude-plugin/marketplace.json"
    try:
        plugin = json.loads(pj.read_text())
        market = json.loads(mj.read_text())
    except (OSError, ValueError) as exc:
        err(f"plugin manifests: {exc}")
        return
    if plugin.get("name") not in [p.get("name") for p in market.get("plugins", [])]:
        err("marketplace.json must list the plugin by its plugin.json name")
    for p in market.get("plugins", []):
        if ".." in p.get("source", ""):
            err("marketplace source must not contain '..'")
    for s in plugin.get("skills", []):
        if not s.startswith("./") or not (REPO / s).is_dir():
            err(f"plugin.json skills path invalid: {s}")


def check_examples():
    for ex in sorted((REPO / "examples").rglob("qep.json")):
        e, _ = qdz.validate_doc("qep", json.loads(ex.read_text()))
        if e:
            err(f"{ex.relative_to(REPO)}: {e[:3]}")
    for ex in sorted((REPO / "examples").rglob("results/*.json")):
        e, _ = qdz.validate_doc("result", json.loads(ex.read_text()))
        if e:
            err(f"{ex.relative_to(REPO)}: {e[:3]}")
    for ex in sorted((REPO / "examples").rglob("config*.json")):
        e, _ = qdz.validate_doc("config", json.loads(ex.read_text()))
        if e:
            err(f"{ex.relative_to(REPO)}: {e[:3]}")


def main():
    skills_dir = REPO / "skills"
    present = sorted(p.name for p in skills_dir.iterdir() if p.is_dir())
    if present != sorted(REQUIRED):
        err(f"skills/ must contain exactly the nine QADozer skills; found {present}")
    for s in REQUIRED:
        check_skill(skills_dir / s, s)
    check_skill(REPO / "orchestrator/qadozer", "qadozer")
    for p in sorted((REPO / "schemas").glob("*.json")):
        try:
            json.loads(p.read_text())
        except ValueError as exc:
            err(f"{p.relative_to(REPO)}: {exc}")
    sync = subprocess.run([sys.executable, str(REPO / "scripts/sync_shared.py"), "--check"], capture_output=True, text=True)
    if sync.returncode != 0:
        err(sync.stdout.strip())
    for script in ("scripts/install.sh", "scripts/sync_shared.py", "scripts/validate_repo.py", "core/qdz.py"):
        if not (REPO / script).stat().st_mode & 0o111:
            err(f"{script} is not executable")
    check_manifests()
    check_examples()
    check_links()
    check_placeholders_and_secrets()
    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"ERROR {e}")
    print(f"{'FAILED' if errors else 'OK'}: {len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
