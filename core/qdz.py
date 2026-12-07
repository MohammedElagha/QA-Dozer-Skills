#!/usr/bin/env python3
"""qdz.py - QADozer mechanical helper (stdlib only, Python 3.8+).

Deterministic bookkeeping for QADozer skills so that agents spend reasoning on
engineering judgment, not on file shuffling:

  new-run      create a run registry under <knowledge_dir>/runs/<run_id>
  put-qep      validate and store the QADozer Execution Plan (QEP)
  put-result   validate and atomically store one assignment result (+ quick summary)
  validate     validate a qep / result / config JSON file (schema + semantic rules)
  schedule     dependency- and gate-aware execution state of every assignment
  consolidate  merge results: dedupe findings, apply remediation, compute verdict
  report       render QUICK/STANDARD/DETAILED/MACHINE_READABLE; safe Markdown export
  queue        prioritized remediation queue for the authorized mode
  delta        what must be revalidated after files changed
  kb           knowledge index: match | lint | next-id
  redact       redact secrets from stdin or a file
  tools        detect available testing/security/performance tooling
  config       print effective configuration (defaults < .qadozer/config.json)
  status       compact run status
  clean        list/remove old run directories (never knowledge or exported reports)
  exec         run a command and record exit code, output log and hash (mechanical evidence)
  snapshot     keep a private pre-fix copy of files before the responder edits them
  rollback     restore pre-fix snapshots (refuses if the file changed after the fix)
  changes      compare the workspace with the run baseline: undeclared or unauthorized edits

Exit codes: 0 ok, 1 validation/gate failure, 2 usage or environment error.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import fnmatch
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

VERSION = "1.1.0"
SCHEMA_VERSION = "1.0"
HERE = Path(__file__).resolve().parent

SKILLS = [
    "qadozer-analyzer", "qadozer-architecture", "qadozer-functional", "qadozer-security",
    "qadozer-performance", "qadozer-e2e", "qadozer-reporter", "qadozer-responder", "qadozer-docs",
]
SEV_ORDER = {"CRITICAL": 5, "HIGH": 4, "MEDIUM": 3, "LOW": 2, "INFO": 1}
CONF_ORDER = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
CLOSED_REMEDIATION = {"CLOSED", "DISMISSED"}
ACTIONABLE_STATUS = {"CONFIRMED", "POLICY_VIOLATION"}
DEFECT_FAILURES = {"CODE_DEFECT", "BUSINESS_LOGIC_VIOLATION", "REGRESSION"}
GATE_STATUSES = {
    "functional": {"PASSED", "PARTIALLY_PASSED", "FAILED", "BLOCKED", "NOT_REQUIRED"},
    "architecture": {"COMPATIBLE", "MINOR_INCONSISTENCY", "SIGNIFICANT_VIOLATION", "BLOCKING_VIOLATION", "NOT_VERIFIED"},
    "security_safety": {"SAFE", "UNSAFE"},
}
GATE_PASS = {
    "functional": {"PASSED", "NOT_REQUIRED"},
    "architecture": {"COMPATIBLE", "MINOR_INCONSISTENCY", "SIGNIFICANT_VIOLATION", "NOT_VERIFIED"},
    "security_safety": {"SAFE"},
}
RESPONDER_ONLY_REMEDIATION = {"FIX_APPLIED", "VERIFYING", "CLOSED", "FIX_FAILED"}
KB_TYPES = {"ARCHITECTURE", "CODING_PATTERN", "DEVELOPER_PREFERENCE", "GOTCHA", "RECURRING_ISSUE",
            "WATCHPOINT", "TESTING", "SECURITY", "PERFORMANCE", "VERIFIED_FIX", "POLICY"}
KB_STATUSES = {"ACTIVE", "NEEDS_VALIDATION", "OUTDATED", "SUPERSEDED", "CONFLICTED"}

DEFAULT_CONFIG = {
    "knowledge_dir": ".qadozer",
    "default_depth": "QUICK",
    "default_scope": "CHANGE",
    "enabled_skills": list(SKILLS),
    "reporting": {"auto": True, "intermediate_mode": "QUICK", "final_mode": "STANDARD",
                  "export_path": None, "write_mode": "CREATE", "fail_on_severity": "MEDIUM",
                  "auto_reports": {"skill": False, "batch": True, "review": True, "remediation": True}},
    "evidence": {"policy": "STANDARD"},
    "knowledge": {"capture": "ASK", "max_index_lines": 150, "history_keep": 30},
    "remediation": {"mode": "REVIEW_ONLY", "protected_paths": [".git/**", ".env", ".env.*"],
                    "approval_required_for": ["database-migration", "data-deletion", "authentication",
                                              "authorization", "cryptography", "public-api-contract",
                                              "dependency-change", "production-config"],
                    "max_attempts_per_finding": 2, "max_cycles": 2},
    "testing": {"persistence": "TEMPORARY_TESTS", "allowed_environments": ["local", "test", "ci"],
                "base_url": None, "commands": {}},
    "browser": {"preferred": None, "viewport": "1280x800", "extra_viewports": []},
    "performance": {"workloads": {}, "thresholds": {}, "max_vus": 20, "max_duration": "2m", "baselines_dir": None},
    "safety": {"forbid_hosts": [], "forbid_paths": [], "allow_load_testing": False, "redact_patterns": []},
    "parallel": {"enabled": True, "max_agents": 3},
    "artifacts": {"keep_runs": 10},
}

# --------------------------------------------------------------------------- utils


class QdzError(Exception):
    pass


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise QdzError(f"file not found: {path}")
    except json.JSONDecodeError as exc:
        raise QdzError(f"invalid JSON in {path}: {exc}")


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(3)}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def dump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def workspace_root(arg: str | None) -> Path:
    if arg:
        return Path(arg).resolve()
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return Path(out.stdout.strip()).resolve()
    except (OSError, subprocess.SubprocessError):
        pass
    return Path.cwd().resolve()


def deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def ref_path(ref: str) -> str:
    """'src/a.py:10-20#fn' -> 'src/a.py'; endpoints like 'POST /x' are returned unchanged."""
    if " " in ref.strip():
        return ref.strip()
    return re.split(r"[:#]", ref, maxsplit=1)[0].strip()


def path_matches(path: str, pattern: str) -> bool:
    path = path.strip()
    if path.startswith("./"):
        path = path[2:]
    pattern = ref_path(pattern)
    if pattern.startswith("./"):
        pattern = pattern[2:]
    if not pattern:
        return False
    if path == pattern or fnmatch.fnmatch(path, pattern):
        return True
    base = pattern.rstrip("/")
    return path.startswith(base + "/")


# --------------------------------------------------------------------------- redaction

REDACT_RULES = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(-----END [A-Z ]*PRIVATE KEY-----|$)")),
    ("aws-access-key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("slack-token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b")),
    ("stripe-key", re.compile(r"\b[sr]k_(live|test)_[A-Za-z0-9]{16,}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("anthropic-or-openai-key", re.compile(r"\bsk-(ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    ("bearer", re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("basic-auth", re.compile(r"\b(Basic)\s+(?=[A-Za-z0-9+/]*[0-9+/])[A-Za-z0-9+/]{12,}={0,2}(?![A-Za-z0-9+/=])")),
    ("url-credentials", re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s:/@]+:[^\s@/]+@")),
    ("assignment", re.compile(
        r"(?i)\b([A-Za-z0-9_.-]*(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|private[_-]?key|client[_-]?secret|authorization|auth[_-]?token)[A-Za-z0-9_.-]*)"
        r"(\s*[:=]\s*['\"]?|\"\s*:\s*\")(?!\[REDACTED)(?!\$\{)(?!\$[A-Z_])(?!<)(?!`)(?!process\.env)(?!os\.environ)(?!env\()(?!(?:Bearer|Basic)\b)(?=[^\s\"',;`]*[0-9_+/=!@#$%^&*])([^\s\"',;`]{6,})")),
]
PII_RULES = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("card-number", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
]


def redact_text(text: str, pii: bool = False, extra: list | None = None) -> tuple[str, int]:
    count = 0

    def sub_rule(name, rx, s):
        nonlocal count

        def repl(m):
            nonlocal count
            count += 1
            if name == "assignment":
                return f"{m.group(1)}{m.group(2)}[REDACTED]"
            if name == "url-credentials":
                return f"{m.group(1)}[REDACTED]@"
            if name in ("bearer", "basic-auth"):
                return f"{m.group(1)} [REDACTED:token]"
            return f"[REDACTED:{name}]"
        return rx.sub(repl, s)

    rules = list(REDACT_RULES) + (PII_RULES if pii else [])
    for i, pat in enumerate(extra or []):
        try:
            rules.append((f"custom-{i}", re.compile(pat)))
        except re.error:
            pass
    for name, rx in rules:
        text = sub_rule(name, rx, text)
    return text, count


def redact_obj(obj, extra=None):
    if isinstance(obj, str):
        return redact_text(obj, extra=extra)[0]
    if isinstance(obj, list):
        return [redact_obj(x, extra) for x in obj]
    if isinstance(obj, dict):
        return {k: redact_obj(v, extra) for k, v in obj.items()}
    return obj


def find_secrets(obj, path="$"):
    hits = []
    if isinstance(obj, str):
        _, n = redact_text(obj)
        if n:
            hits.append(path)
    elif isinstance(obj, list):
        for i, x in enumerate(obj):
            hits += find_secrets(x, f"{path}[{i}]")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            hits += find_secrets(v, f"{path}.{k}")
    return hits


# --------------------------------------------------------------------------- schema validation (subset)


def schema_dir() -> Path:
    for cand in (HERE / "schemas", HERE.parent / "schemas"):
        if (cand / "common.schema.json").is_file():
            return cand
    raise QdzError("schemas directory not found next to qdz.py")


_SCHEMAS: dict = {}


def get_schema(name: str) -> dict:
    if name not in _SCHEMAS:
        _SCHEMAS[name] = load_json(schema_dir() / name)
    return _SCHEMAS[name]


def _resolve(ref: str, current: str):
    file, _, frag = ref.partition("#")
    file = file or current
    node = get_schema(file)
    for part in [p for p in frag.split("/") if p]:
        node = node[part]
    return node, file


_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _type_ok(value, t) -> bool:
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[t])


def validate_schema(value, schema: dict, file: str, path: str = "$") -> list:
    errs = []
    if "$ref" in schema:
        sub, f = _resolve(schema["$ref"], file)
        return validate_schema(value, sub, f, path)
    if "anyOf" in schema:
        if not any(not validate_schema(value, s, file, path) for s in schema["anyOf"]):
            errs.append(f"{path}: does not match any allowed form")
        return errs
    t = schema.get("type")
    if t:
        types = t if isinstance(t, list) else [t]
        if not any(_type_ok(value, x) for x in types):
            return [f"{path}: expected {'/'.join(types)}, got {type(value).__name__}"]
    if "const" in schema and value != schema["const"]:
        errs.append(f"{path}: must be {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errs.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append(f"{path}: longer than {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errs.append(f"{path}: {value!r} does not match {schema['pattern']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errs.append(f"{path}: below minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errs.append(f"{path}: above maximum {schema['maximum']}")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errs.append(f"{path}: needs at least {schema['minItems']} item(s)")
        if "items" in schema:
            for i, item in enumerate(value):
                errs += validate_schema(item, schema["items"], file, f"{path}[{i}]")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in value:
                errs.append(f"{path}: missing required '{req}'")
        for k, v in value.items():
            if k in props:
                errs += validate_schema(v, props[k], file, f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                errs.append(f"{path}: unknown property '{k}'")
            elif isinstance(schema.get("additionalProperties"), dict):
                errs += validate_schema(v, schema["additionalProperties"], file, f"{path}.{k}")
    return errs


# --------------------------------------------------------------------------- semantic rules


def semantic_qep(q: dict) -> tuple[list, list]:
    errs, warns = [], []
    scope = q.get("scope", {})
    if scope.get("type") == "PROJECT" and not scope.get("authorized_by"):
        errs.append("scope.type PROJECT requires scope.authorized_by (explicit developer request)")
    ids = [a["id"] for a in q.get("assignments", [])]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        errs.append(f"duplicate assignment ids: {sorted(dup)}")
    known = set(ids)
    for a in q.get("assignments", []):
        if a.get("action") == "SKIP" and a.get("depth") not in (None, "SKIP"):
            errs.append(f"assignment {a['id']}: action SKIP but depth {a['depth']}")
        if a.get("action") == "RUN" and a.get("depth") == "SKIP":
            errs.append(f"assignment {a['id']}: action RUN but depth SKIP")
        if a.get("action") == "RUN" and a.get("skill") == "qadozer-analyzer":
            warns.append(f"assignment {a['id']}: analyzer assignments are usually unnecessary inside its own QEP")
        for d in a.get("depends_on", []):
            if d["assignment"] not in known:
                errs.append(f"assignment {a['id']}: depends_on unknown assignment {d['assignment']}")
            if d["assignment"] == a["id"]:
                errs.append(f"assignment {a['id']}: depends on itself")
    if not errs:
        cyc = _find_cycle(q.get("assignments", []))
        if cyc:
            errs.append(f"dependency cycle: {' -> '.join(cyc)}")
    for ac in q.get("acceptance_criteria", []):
        if ac.get("source", "").upper() == "ASSUMED":
            warns.append(f"acceptance criterion {ac['id']} is ASSUMED - confirm with the developer or record as ambiguity")
    perms = q.get("permissions", {})
    if perms.get("production") or perms.get("destructive"):
        warns.append("production/destructive permission set: valid only with explicit per-run developer authorization")
    rem = q.get("remediation", {})
    if rem.get("mode") == "FIX_SELECTED" and not rem.get("selected"):
        errs.append("remediation.mode FIX_SELECTED requires remediation.selected")
    hits = find_secrets(q)
    if hits:
        errs.append(f"possible secret values present (redact them): {hits[:5]}")
    return errs, warns


def _find_cycle(assignments):
    graph = {a["id"]: [d["assignment"] for d in a.get("depends_on", [])] for a in assignments}
    state = {}

    def visit(n, stack):
        state[n] = 1
        stack.append(n)
        for m in graph.get(n, []):
            if state.get(m) == 1:
                return stack[stack.index(m):] + [m]
            if state.get(m) is None:
                r = visit(m, stack)
                if r:
                    return r
        stack.pop()
        state[n] = 2
        return None

    for n in graph:
        if state.get(n) is None:
            r = visit(n, [])
            if r:
                return r
    return None


def semantic_result(r: dict) -> tuple[list, list]:
    errs, warns = [], []
    ev_ids = [e["id"] for e in r.get("evidence", [])]
    dup = {i for i in ev_ids if ev_ids.count(i) > 1}
    if dup:
        errs.append(f"duplicate evidence ids: {sorted(dup)}")
    ev = set(ev_ids)
    is_resp = r.get("skill") == "qadozer-responder"
    fids = [f["id"] for f in r.get("findings", [])]
    dupf = {i for i in fids if fids.count(i) > 1}
    if dupf:
        errs.append(f"duplicate finding ids: {sorted(dupf)}")
    for f in r.get("findings", []):
        fid = f["id"]
        for e in f.get("evidence", []):
            if e not in ev:
                errs.append(f"finding {fid}: evidence '{e}' not defined in evidence[]")
        if f["status"] in ACTIONABLE_STATUS and not f.get("evidence"):
            errs.append(f"finding {fid}: {f['status']} requires at least one evidence reference")
        rs, vs = f.get("remediation_status"), f.get("verification_status")
        if rs == "CLOSED" and vs != "PASSED":
            errs.append(f"finding {fid}: CLOSED requires verification_status PASSED")
        if f["status"] == "FALSE_POSITIVE" and rs not in (None, "DETECTED", "DISMISSED"):
            errs.append(f"finding {fid}: FALSE_POSITIVE cannot have remediation_status {rs}")
        if rs in RESPONDER_ONLY_REMEDIATION and not is_resp:
            errs.append(f"finding {fid}: remediation_status {rs} may only be set by qadozer-responder")
        if f.get("root_cause", {}).get("verified") and not f.get("evidence"):
            errs.append(f"finding {fid}: verified root cause without evidence")
        if f["status"] == "SUSPECTED" and f["confidence"] == "HIGH":
            warns.append(f"finding {fid}: SUSPECTED with HIGH confidence - confirm it or lower confidence")
    tids = [t["id"] for t in r.get("tests", [])]
    dupt = {i for i in tids if tids.count(i) > 1}
    if dupt:
        errs.append(f"duplicate test ids: {sorted(dupt)}")
    for t in r.get("tests", []):
        for e in t.get("evidence", []):
            if e not in ev:
                errs.append(f"test {t['id']}: evidence '{e}' not defined in evidence[]")
        if t["status"] in ("PASSED", "FAILED", "ERROR") and not (t.get("command") or t.get("evidence")):
            errs.append(f"test {t['id']}: status {t['status']} needs a command or evidence (no unexecuted 'passes')")
        if t["status"] == "FAILED" and not t.get("failure_class"):
            warns.append(f"test {t['id']}: FAILED without failure_class")
    for m in r.get("measurements", []):
        if not m.get("evidence"):
            errs.append(f"measurement {m['id']}: requires evidence (raw output or benchmark artifact)")
        for e in m.get("evidence", []):
            if e not in ev:
                errs.append(f"measurement {m['id']}: evidence '{e}' not defined in evidence[]")
    for rd in r.get("readiness", []):
        if rd["status"] not in GATE_STATUSES[rd["gate"]]:
            errs.append(f"readiness: status {rd['status']} is not valid for gate {rd['gate']}")
    if r.get("status") == "BLOCKED" and not r.get("blockers"):
        errs.append("status BLOCKED requires at least one blocker")
    if r.get("status") == "COMPLETED" and r.get("blockers"):
        warns.append("status COMPLETED but blockers listed - consider PARTIAL")
    if r.get("skill") == "qadozer-functional" and r.get("status") in ("COMPLETED", "PARTIAL") \
            and not any(x["gate"] == "functional" for x in r.get("readiness", [])):
        warns.append("functional result without functional readiness - dependent activities will be blocked")
    if r.get("remediation") and not is_resp:
        errs.append("only qadozer-responder results may contain 'remediation'")
    if r.get("remediation"):
        for fx in r["remediation"].get("fixes", []):
            for e in fx["verification"].get("evidence", []):
                if e not in ev:
                    errs.append(f"fix {fx['finding_ids']}: evidence '{e}' not defined in evidence[]")
            if fx["verification"]["status"] == "PASSED" and not fx["verification"].get("evidence"):
                errs.append(f"fix {fx['finding_ids']}: verification PASSED requires evidence")
    hits = find_secrets(r)
    if hits:
        errs.append(f"possible secret values present (redact them): {hits[:5]}")
    return errs, warns


def semantic_config(c: dict) -> tuple[list, list]:
    errs, warns = [], []
    for k in ("production", "allow_production", "allow_destructive", "allow_external_traffic"):
        if k in c.get("safety", {}):
            errs.append(f"safety.{k} cannot be granted by configuration; it needs explicit per-run authorization")
    if c.get("remediation", {}).get("mode") == "FULL_REMEDIATION":
        warns.append("remediation.mode FULL_REMEDIATION as project default: every run may modify code within scope")
    return errs, warns


KINDS = {
    "qep": ("qep.schema.json", semantic_qep),
    "result": ("result.schema.json", semantic_result),
    "config": ("config.schema.json", semantic_config),
}


def validate_doc(kind: str, doc) -> tuple[list, list]:
    schema_file, sem = KINDS[kind]
    errs = validate_schema(doc, get_schema(schema_file), schema_file)
    if errs:
        return errs, []
    return sem(doc)


# --------------------------------------------------------------------------- config & run registry


def load_config(root: Path) -> dict:
    cfg = DEFAULT_CONFIG
    path = Path(os.environ.get("QADOZER_CONFIG", root / ".qadozer" / "config.json"))
    if path.is_file():
        user = load_json(path)
        errs, _ = validate_doc("config", user)
        if errs:
            raise QdzError(f"invalid config {path}: " + "; ".join(errs[:5]))
        cfg = deep_merge(DEFAULT_CONFIG, user)
        cfg["_source"] = str(path)
    return cfg


def kb_dir(root: Path, cfg: dict) -> Path:
    d = (root / cfg["knowledge_dir"]).resolve()
    if root != d and root not in d.parents:
        raise QdzError("knowledge_dir must be inside the workspace")
    return d


def runs_dir(root: Path, cfg: dict) -> Path:
    return kb_dir(root, cfg) / "runs"


def resolve_run(root: Path, cfg: dict, run: str) -> Path:
    base = runs_dir(root, cfg)
    if run == "latest":
        cands = sorted([p for p in base.glob("*") if p.is_dir()], key=lambda p: p.stat().st_mtime)
        if not cands:
            raise QdzError(f"no runs under {base}")
        return cands[-1]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,63}", run):
        raise QdzError("invalid run id")
    p = base / run
    if not p.is_dir():
        raise QdzError(f"run not found: {p}")
    return p


def append_event(run_dir: Path, event: dict) -> None:
    event = {"at": now_iso(), **event}
    line = (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(run_dir / "events.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


def load_run(run_dir: Path):
    qep = load_json(run_dir / "qep.json") if (run_dir / "qep.json").is_file() else None
    results = []
    for p in sorted((run_dir / "results").glob("*.json")):
        try:
            results.append(load_json(p))
        except QdzError:
            continue
    results.sort(key=lambda r: (r.get("completed_at") or "", r.get("assignment_id", "")))
    return qep, results


# --------------------------------------------------------------------------- schedule


def compute_schedule(qep: dict | None, results: list) -> list:
    latest = {}
    for r in results:
        latest[r["assignment_id"]] = r
    assignments = (qep or {}).get("assignments") or [
        {"id": r["assignment_id"], "skill": r["skill"], "action": "RUN", "reason": "standalone"} for r in results
    ]
    by_id = {a["id"]: a for a in assignments}
    out = []
    for a in assignments:
        st = {"id": a["id"], "skill": a["skill"], "action": a["action"], "depth": a.get("depth"),
              "parallel_safe": a.get("parallel_safe", True)}
        if a["action"] == "SKIP":
            st.update(state="SKIPPED", reason=a.get("reason"))
        elif a["id"] in latest:
            rs = latest[a["id"]]["status"]
            st.update(state={"COMPLETED": "DONE", "PARTIAL": "DONE", "BLOCKED": "BLOCKED",
                             "SKIPPED": "SKIPPED", "FAILED": "FAILED"}[rs], result_status=rs)
            if rs == "BLOCKED":
                st["reason"] = "; ".join(b["what"] + ": " + b["reason"] for b in latest[a["id"]].get("blockers", []))
        else:
            st.update(_dep_state(a, by_id, latest))
        out.append(st)
    planned = {a["id"] for a in assignments}
    for aid, r in latest.items():
        if aid not in planned:
            out.append({"id": aid, "skill": r["skill"], "action": "RUN", "depth": r.get("depth"), "parallel_safe": True,
                        "state": {"BLOCKED": "BLOCKED", "FAILED": "FAILED", "SKIPPED": "SKIPPED"}.get(r["status"], "DONE"),
                        "result_status": r["status"], "unplanned": True})
    return out


def _dep_state(a, by_id, latest) -> dict:
    waiting, blocked, limited = [], [], None
    for d in a.get("depends_on", []):
        dep = by_id.get(d["assignment"])
        if dep is None:
            blocked.append(f"unknown dependency {d['assignment']}")
            continue
        if dep["action"] == "SKIP":
            continue
        res = latest.get(dep["id"])
        if res is None:
            waiting.append(dep["id"])
            continue
        if res["status"] in ("BLOCKED", "FAILED"):
            blocked.append(f"{dep['id']} is {res['status']}")
            continue
        gate = d.get("gate")
        if not gate:
            continue
        targets = d.get("targets") or a.get("targets") or []
        entries = [x for x in res.get("readiness", []) if x["gate"] == gate]
        if not entries:
            blocked.append(f"{dep['id']} reported no {gate} readiness")
            continue
        status_by_target = {}
        for x in entries:
            status_by_target[x.get("target") or "*"] = x["status"]
        check = targets or list(status_by_target.keys())
        ok, bad = [], []
        for t in check:
            s = status_by_target.get(t, status_by_target.get("*"))
            if s is None:
                bad.append(f"{t}: no readiness")
            elif s in GATE_PASS[gate]:
                ok.append(t)
            else:
                bad.append(f"{t}: {s}")
        if bad and not ok:
            blocked.append(f"{gate} gate from {dep['id']} not satisfied ({', '.join(bad)})")
        elif bad:
            limited = {"allowed_targets": [t for t in ok if t != "*"] or ok,
                       "excluded": bad, "gate": gate, "from": dep["id"]}
    if blocked:
        return {"state": "BLOCKED", "reason": "; ".join(blocked)}
    if waiting:
        return {"state": "WAITING", "waiting_for": waiting}
    if limited:
        return {"state": "READY_PARTIAL", **limited}
    return {"state": "READY"}


# --------------------------------------------------------------------------- consolidation & verdict


def _open(f) -> bool:
    return f.get("status") != "FALSE_POSITIVE" and f.get("remediation_status") not in CLOSED_REMEDIATION


def consolidate_run(run_dir: Path, cfg: dict, extra_merges=None, root: Path | None = None, write: bool = True,
                    exclude: str | None = None) -> dict:
    qep, results = load_run(run_dir)
    results = [r for r in results if r["assignment_id"] != exclude]
    root = root or run_dir.parents[2]
    execs = load_execs(run_dir)
    merges_file = run_dir / "merges.json"
    merges = load_json(merges_file).get("merges", []) if merges_file.is_file() else []
    if extra_merges and write:
        for m in extra_merges:
            ids = [x.strip() for x in m.split(",") if x.strip()]
            if len(ids) >= 2 and ids not in merges:
                merges.append(ids)
        atomic_write(merges_file, dump({"merges": merges}))

    findings, owner, conflicts = {}, {}, []
    tests, measurements, evidence = {}, [], {}
    blockers, skipped, limitations, readiness, knowledge = [], [], [], [], []
    attempts, approvals, cycles = {}, {}, set()
    for r in results:
        aid = r["assignment_id"]
        for e in r.get("evidence", []):
            prov, why = classify_evidence(e, root, execs)
            evidence[f"{aid}/{e['id']}"] = dict(e, provenance=prov, **({"provenance_note": why} if why else {}))
        for f in r.get("findings", []):
            f = dict(f)
            f["evidence"] = [f"{aid}/{e}" for e in f.get("evidence", [])]
            fid = f["id"]
            if fid in findings and owner[fid][1] != r["skill"] and r["skill"] != "qadozer-responder":
                conflicts.append(f"finding id {fid} reported by {owner[fid][1]} and {r['skill']}")
                continue
            if fid in findings:
                merged = dict(findings[fid])
                for k, v in f.items():
                    if k == "evidence":
                        merged[k] = list(dict.fromkeys(merged.get(k, []) + v))
                    elif v not in (None, "", []):
                        merged[k] = v
                findings[fid] = merged
            else:
                findings[fid] = f
                owner[fid] = (aid, r["skill"])
        for t in r.get("tests", []):
            t = dict(t, assignment=aid, evidence=[f"{aid}/{e}" for e in t.get("evidence", [])])
            tests[t["id"]] = t
        for m in r.get("measurements", []):
            measurements.append(dict(m, assignment=aid, evidence=[f"{aid}/{e}" for e in m.get("evidence", [])]))
        blockers += [dict(b, assignment=aid) for b in r.get("blockers", [])]
        skipped += [dict(s, assignment=aid) for s in r.get("skipped", [])]
        limitations += [f"[{aid}] {x}" for x in r.get("limitations", [])]
        readiness += [dict(x, assignment=aid) for x in r.get("readiness", [])]
        knowledge += [dict(k, assignment=aid) for k in r.get("knowledge_candidates", [])]
        rem = r.get("remediation")
        if rem:
            cycles.add(rem.get("cycle", 1))
            for fx in rem.get("fixes", []):
                vs = fx["verification"]["status"]
                for fid in fx["finding_ids"]:
                    attempts[fid] = max(attempts.get(fid, 0), fx["attempt"])
                    if fid in findings:
                        f = findings[fid]
                        f["verification_status"] = vs
                        f["remediation_status"] = {"PASSED": "CLOSED", "FAILED": "FIX_FAILED",
                                                   "PENDING": "VERIFYING"}.get(vs, "FIX_APPLIED")
                        f["fix_evidence"] = [f"{aid}/{e}" for e in fx["verification"].get("evidence", [])]
            for ap in rem.get("approval_requests", []):
                approvals[ap["finding_id"]] = ap["reason"]
            for fid in rem.get("deferred", []):
                if fid in findings:
                    findings[fid]["remediation_status"] = "DEFERRED"
            for fid in rem.get("unresolved", []):
                if fid in findings and findings[fid].get("remediation_status") != "CLOSED":
                    findings[fid]["remediation_status"] = "UNRESOLVED"

    for f in findings.values():
        if not f.get("remediation_status"):
            f["remediation_status"] = ("DISMISSED" if f["status"] == "FALSE_POSITIVE"
                                       else "VALIDATED" if f["status"] in ACTIONABLE_STATUS else "DETECTED")
        if f["id"] in approvals:
            f["needs_approval"] = approvals[f["id"]]

    # fingerprint and explicit merges (only on evidence-backed equivalence)
    groups = []
    by_fp = {}
    for f in findings.values():
        if f.get("fingerprint"):
            by_fp.setdefault(f["fingerprint"], []).append(f["id"])
    groups += [ids for ids in by_fp.values() if len(ids) > 1]
    groups += [[i for i in m if i in findings] for m in merges]
    for ids in groups:
        ids = [i for i in ids if i in findings]
        if len(ids) < 2:
            continue
        primary = findings[ids[0]]
        for other_id in ids[1:]:
            o = findings.pop(other_id)
            primary["source_skills"] = list(dict.fromkeys(primary["source_skills"] + o["source_skills"]))
            primary["evidence"] = list(dict.fromkeys(primary.get("evidence", []) + o.get("evidence", [])))
            primary["merged_from"] = list(dict.fromkeys(primary.get("merged_from", []) + [other_id] + o.get("merged_from", [])))
            if SEV_ORDER[o["severity"]] > SEV_ORDER[primary["severity"]]:
                primary["severity"] = o["severity"]
            if CONF_ORDER[o["confidence"]] > CONF_ORDER[primary["confidence"]]:
                primary["confidence"] = o["confidence"]
            impacts = list(dict.fromkeys(primary.get("impacts", [primary.get("impact")] if primary.get("impact") else [])
                                         + ([o["impact"]] if o.get("impact") else [])))
            if impacts:
                primary["impacts"] = impacts
            primary["related"] = list(dict.fromkeys(primary.get("related", []) + o.get("related", [])))

    flist = sorted(findings.values(), key=lambda f: (-SEV_ORDER[f["severity"]], -CONF_ORDER[f["confidence"]], f["id"]))
    possible = []
    for i, a in enumerate(flist):
        for b in flist[i + 1:]:
            la, lb = a.get("location", {}), b.get("location", {})
            if la.get("file") and la.get("file") == lb.get("file") and _lines_overlap(la.get("lines"), lb.get("lines")):
                possible.append([a["id"], b["id"]])

    for t in tests.values():
        provs = [evidence.get(e, {}).get("provenance") for e in t.get("evidence", [])]
        t["evidence_level"] = ("MECHANICAL" if "MECHANICAL" in provs else "PRESENT" if "PRESENT" in provs
                               else "AGENT_REPORTED")
    ev_counts = {}
    for e in evidence.values():
        ev_counts[e["provenance"]] = ev_counts.get(e["provenance"], 0) + 1
    schedule = compute_schedule(qep, results)
    threshold = (qep or {}).get("reporting", {}).get("fail_on_severity") or cfg["reporting"]["fail_on_severity"]
    verdict, reasons = compute_verdict(schedule, flist, list(tests.values()), readiness, qep, threshold)

    prev_path = run_dir / "consolidated.json"
    changes = []
    revision = 1
    if prev_path.is_file():
        prev = load_json(prev_path)
        revision = prev.get("revision", 0) + 1
        changes = diff_consolidated(prev, flist, verdict)
        if write:
            atomic_write(run_dir / "consolidated.prev.json", prev_path.read_text(encoding="utf-8"))

    counts = {}
    for t in tests.values():
        counts[t["status"]] = counts.get(t["status"], 0) + 1
    out = {
        "schema_version": SCHEMA_VERSION, "run_id": run_dir.name, "generated_at": now_iso(), "revision": revision,
        "objective": (qep or {}).get("objective") or (results[0]["summary"] if results else ""),
        "scope": (qep or {}).get("scope"), "risk": (qep or {}).get("risk"),
        "environment": (qep or {}).get("environment"), "oracle": (qep or {}).get("oracle"),
        "verdict": verdict, "verdict_reasons": reasons, "fail_on_severity": threshold,
        "assignments": schedule, "summaries": {r["assignment_id"]: r["summary"] for r in results},
        "findings": flist, "possible_duplicates": possible, "id_conflicts": conflicts,
        "tests": sorted(tests.values(), key=lambda t: t["id"]), "test_counts": counts,
        "measurements": measurements, "readiness": readiness, "blockers": blockers, "skipped": skipped,
        "limitations": limitations, "knowledge_candidates": knowledge, "remediation_attempts": attempts,
        "remediation_cycles": len(cycles), "evidence": evidence, "evidence_counts": ev_counts, "changes": changes,
    }
    out = redact_obj(out, cfg["safety"].get("redact_patterns"))
    if not write:
        return out
    atomic_write(prev_path, dump(out))
    append_event(run_dir, {"event": "consolidated", "revision": revision, "verdict": verdict})
    return out


def _lines_overlap(a, b) -> bool:
    if not a or not b:
        return False

    def rng(s):
        p = s.split("-")
        return int(p[0]), int(p[-1])
    a1, a2 = rng(a)
    b1, b2 = rng(b)
    return a1 <= b2 and b1 <= a2


def compute_verdict(schedule, findings, tests, readiness, qep, threshold):
    reasons = []
    thr = SEV_ORDER[threshold]
    run = [s for s in schedule if s["action"] == "RUN"]
    executed = [s for s in run if s["state"] == "DONE"]
    for f in findings:
        if (_open(f) and f["status"] in ACTIONABLE_STATUS and f["scope_relation"] != "OUT_OF_SCOPE"
                and not f.get("pre_existing") and SEV_ORDER[f["severity"]] >= thr):
            reasons.append(f"{f['id']} {f['severity']} {f['status']}: {f['title']}")
    for t in tests:
        if t["status"] == "FAILED" and t.get("failure_class") in DEFECT_FAILURES:
            reasons.append(f"test {t['id']} failed ({t['failure_class']})")
    latest_ready = {}
    for x in readiness:
        latest_ready[(x["gate"], x.get("target") or "*", x["assignment"])] = x
    for (gate, target, aid), x in latest_ready.items():
        if (gate == "functional" and x["status"] == "FAILED") or (gate == "architecture" and x["status"] == "BLOCKING_VIOLATION"):
            reasons.append(f"{gate} readiness {x['status']} for {target} ({aid})")
    if reasons:
        return "FAIL", reasons
    if not executed:
        if any(s["state"] == "BLOCKED" for s in run):
            return "BLOCKED", [f"{s['id']} blocked: {s.get('reason', '')}" for s in run if s["state"] == "BLOCKED"]
        return "NOT_TESTED", ["no assignment produced results"]
    partial = []
    for s in run:
        if s["state"] != "DONE":
            partial.append(f"{s['id']} ({s['skill']}) {s['state']}" + (f": {s['reason']}" if s.get("reason") else ""))
        elif s.get("result_status") == "PARTIAL":
            partial.append(f"{s['id']} ({s['skill']}) completed partially")
    for t in tests:
        if t["status"] in ("BLOCKED", "NOT_RUN", "ERROR"):
            partial.append(f"test {t['id']} {t['status']}")
    for x in latest_ready.values():
        if x["status"] in ("PARTIALLY_PASSED", "BLOCKED"):
            partial.append(f"{x['gate']} readiness {x['status']} for {x.get('target') or 'scope'}")
    if partial:
        return "PARTIAL", partial
    warn = [f"{f['id']} {f['severity']} {f['status']}: {f['title']}" for f in findings if _open(f)]
    warn += [f"test {t['id']} PASSED per agent report only (no evidence artifact located)" for t in tests
             if t["status"] == "PASSED" and t.get("evidence_level") == "AGENT_REPORTED"]
    warn += [f"architecture {x['status']}" for x in latest_ready.values()
             if x["status"] in ("MINOR_INCONSISTENCY", "SIGNIFICANT_VIOLATION")]
    amb = ((qep or {}).get("oracle") or {}).get("ambiguities") or []
    warn += [f"requirement ambiguity: {a}" for a in amb]
    if warn:
        return "PASS_WITH_WARNINGS", warn
    return "PASS", ["all assigned checks completed; no open findings in scope"]


def diff_consolidated(prev, findings, verdict) -> list:
    changes = []
    if prev.get("verdict") != verdict:
        changes.append(f"verdict {prev.get('verdict')} -> {verdict}")
    old = {f["id"]: f for f in prev.get("findings", [])}
    new = {f["id"]: f for f in findings}
    for fid, f in new.items():
        if fid not in old:
            changes.append(f"new finding {fid} ({f['severity']} {f['status']})")
        else:
            o = old[fid]
            for k in ("status", "remediation_status", "verification_status", "severity"):
                if o.get(k) != f.get(k):
                    changes.append(f"{fid} {k}: {o.get(k) or 'unset'} -> {f.get(k) or 'unset'}")
    for fid in old:
        if fid not in new:
            changes.append(f"{fid} no longer reported (merged or withdrawn)")
    return changes


# --------------------------------------------------------------------------- rendering


def _md_escape(s) -> str:
    return str(s if s is not None else "").replace("|", "\\|").replace("\n", " ")


def _loc(f) -> str:
    l = f.get("location") or {}
    s = l.get("file") or l.get("endpoint") or l.get("ui") or ""
    if l.get("file") and l.get("lines"):
        s += f":{l['lines']}"
    if l.get("symbol"):
        s += f" ({l['symbol']})"
    return s


def render(c: dict, mode: str) -> str:
    if mode == "MACHINE_READABLE":
        return dump(c)
    L = [f"<!-- qadozer-report run={c['run_id']} revision={c['revision']} -->"]
    counts = {}
    for f in c["findings"]:
        if _open(f):
            counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    fc = ", ".join(f"{n} {s}" for s, n in sorted(counts.items(), key=lambda x: -SEV_ORDER[x[0]])) or "none open"
    tc = ", ".join(f"{n} {s.lower()}" for s, n in sorted(c["test_counts"].items())) or "no tests recorded"
    if mode == "QUICK":
        L.append(f"**QADozer {c['run_id']}: {c['verdict']}** - findings: {fc}; tests: {tc}")
        for f in [f for f in c["findings"] if _open(f)][:5]:
            L.append(f"- `{f['id']}` {f['severity']}/{f['confidence']} {f['status']}: {f['title']} {('- ' + _loc(f)) if _loc(f) else ''}")
        for b in c["blockers"][:3]:
            L.append(f"- BLOCKED `{b['assignment']}`: {b['what']} - {b['reason']}")
        return "\n".join(L) + "\n"

    L.append(f"# QADozer Report - {c['run_id']}")
    L.append("")
    L.append(f"**Verdict: {c['verdict']}** (scope-specific; fail threshold: {c['fail_on_severity']})  ")
    L.append(f"Objective: {c['objective']}  ")
    sc = c.get("scope") or {}
    if sc:
        ins = ", ".join(f"`{x['ref']}`" for x in sc.get("in", [])[:8])
        L.append(f"Scope: {sc.get('type')} - {ins}")
    if (c.get("environment") or {}).get("name"):
        L.append(f"Environment: {c['environment']['name']}")
    L.append(f"Generated: {c['generated_at']} (revision {c['revision']})")
    L.append("")
    L.append("## Summary")
    for r in c["verdict_reasons"][:8]:
        L.append(f"- {r}")
    L.append(f"- Findings: {fc}. Tests: {tc}.")
    if c["changes"]:
        L.append("")
        L.append("## Changes since last report")
        for ch in c["changes"]:
            L.append(f"- {ch}")
    L.append("")
    L.append("## Executed")
    L.append("| Assignment | Skill | Depth | State | Notes |")
    L.append("|---|---|---|---|---|")
    for s in c["assignments"]:
        note = s.get("reason") or c["summaries"].get(s["id"], "")
        L.append(f"| {s['id']} | {s['skill'].replace('qadozer-', '')} | {s.get('depth') or '-'} | {s['state']} | {_md_escape(note)[:160]} |")
    if c["findings"]:
        L.append("")
        L.append("## Findings")
        L.append("| ID | Severity | Confidence | Status | Title | Location | Remediation |")
        L.append("|---|---|---|---|---|---|---|")
        for f in c["findings"]:
            extra = f" (+{', '.join(f['merged_from'])})" if f.get("merged_from") else ""
            L.append(f"| {f['id']}{extra} | {f['severity']} | {f['confidence']} | {f['status']} | {_md_escape(f['title'])} | "
                     f"`{_md_escape(_loc(f))}` | {f.get('remediation_status')} |")
    failed = [t for t in c["tests"] if t["status"] != "PASSED"]
    if c["tests"]:
        L.append("")
        L.append("## Tests")
        L.append(f"{tc}.")
        lv = {}
        for t in c["tests"]:
            lv[t.get("evidence_level", "AGENT_REPORTED")] = lv.get(t.get("evidence_level", "AGENT_REPORTED"), 0) + 1
        L.append("Evidence: " + ", ".join(f"{n} {k.lower().replace('_', '-')}" for k, n in sorted(lv.items()))
                 + " (mechanical = recorded by `qdz exec`; present = artifact exists; agent-reported = not located).")
        for t in (c["tests"] if mode == "DETAILED" else failed):
            line = f"- `{t['id']}` {t['status']}"
            if t.get("evidence_level") == "AGENT_REPORTED" and t["status"] == "PASSED":
                line += " (agent-reported)"
            if t.get("failure_class"):
                line += f" [{t['failure_class']}]"
            line += f": {t['name']}"
            if t.get("expected") or t.get("actual"):
                line += f" - expected: {_md_escape(t.get('expected', '-'))}; actual: {_md_escape(t.get('actual', '-'))}"
            L.append(line)
    if c["measurements"]:
        L.append("")
        L.append("## Measurements")
        L.append("| Metric | Target | Value | Baseline | Samples | Env |")
        L.append("|---|---|---|---|---|---|")
        for m in c["measurements"]:
            base = m.get("baseline", "-")
            L.append(f"| {m['metric']} | {_md_escape(m.get('target', ''))} | {m['value']} {m['unit']} | {base} | "
                     f"{m.get('samples', '-')} | {_md_escape(m['environment'])} ({m.get('lab_or_field', 'LAB')}) |")
    recs = [f for f in c["findings"] if _open(f) and f.get("recommendation")]
    if recs:
        L.append("")
        L.append("## Recommendations")
        for f in recs[:10]:
            L.append(f"- `{f['id']}`: {f['recommendation']}")
    if mode == "DETAILED" and c["findings"]:
        L.append("")
        L.append("## Finding details")
        for f in c["findings"]:
            L.append(f"### {f['id']} - {f['title']}")
            for k, label in (("expected", "Expected"), ("actual", "Actual"), ("impact", "Impact")):
                if f.get(k):
                    L.append(f"- {label}: {f[k]}")
            if f.get("root_cause"):
                L.append(f"- Root cause ({'verified' if f['root_cause']['verified'] else 'unverified'}): {f['root_cause']['summary']}")
            if f.get("evidence"):
                L.append("- Evidence: " + ", ".join(f"`{c['evidence'].get(e, {}).get('ref', e)}`" for e in f["evidence"]))
            if f.get("fix_evidence"):
                L.append("- Fix verification: " + ", ".join(f"`{c['evidence'].get(e, {}).get('ref', e)}`" for e in f["fix_evidence"]))
            L.append(f"- Sources: {', '.join(f['source_skills'])}; scope: {f['scope_relation']}")
    open_notes = []
    open_notes += [f"BLOCKED [{b['assignment']}] {b['what']}: {b['reason']}" + (f" (unblock: {b['unblock']})" if b.get("unblock") else "") for b in c["blockers"]]
    open_notes += [f"Skipped [{s['assignment']}] {s['check']}: {s['reason']}" for s in c["skipped"]]
    open_notes += c["limitations"]
    open_notes += [f"Possible duplicates (not merged, needs judgment): {a} / {b}" for a, b in c["possible_duplicates"]]
    open_notes += [f"Finding id conflict: {x}" for x in c["id_conflicts"]]
    if open_notes:
        L.append("")
        L.append("## Blockers, skipped and unverified")
        L += [f"- {n}" for n in open_notes[: (100 if mode == "DETAILED" else 15)]]
    L.append("")
    L.append("_Verdict covers only the scope above. It is not a statement that the whole application is secure or defect-free._")
    return "\n".join(L) + "\n"


def safe_export_path(root: Path, rel: str) -> Path:
    if not rel or os.path.isabs(rel) or rel.startswith("~"):
        raise QdzError("export path must be project-relative")
    p = (root / rel)
    if ".." in Path(rel).parts:
        raise QdzError("export path must not contain '..'")
    parent = p.parent.resolve() if p.parent.exists() else p.parent.absolute()
    target = parent / p.name
    if root != target and root not in target.parents:
        raise QdzError("export path escapes the workspace")
    if ".git" in Path(rel).parts:
        raise QdzError("refusing to write inside .git")
    if p.is_symlink():
        raise QdzError("refusing to write through a symlink")
    if p.suffix.lower() not in (".md", ".markdown", ".json"):
        raise QdzError("export file must end in .md or .json")
    return target


def export_report(root: Path, rel: str, text: str, run_id: str, mode: str) -> Path:
    target = safe_export_path(root, rel)
    marker = f"<!-- qadozer-report run={run_id} "
    exists = target.exists()
    if mode == "CREATE" and exists:
        raise QdzError(f"{rel} exists; use UPDATE (same run), VERSIONED, APPEND or OVERWRITE explicitly")
    if mode == "UPDATE" and exists:
        head = target.read_text(encoding="utf-8", errors="replace")[:300]
        if marker not in head and f'"run_id": "{run_id}"' not in head:
            raise QdzError(f"{rel} is not a QADozer report of run {run_id}; refusing to update it")
    if mode == "VERSIONED" and exists:
        n = 2
        while True:
            cand = target.with_name(f"{target.stem}-v{n}{target.suffix}")
            if not cand.exists():
                target = cand
                break
            n += 1
    if mode == "APPEND" and exists:
        with open(target, "a", encoding="utf-8") as fh:
            fh.write("\n---\n\n" + text)
        return target
    atomic_write(target, text)
    return target


# --------------------------------------------------------------------------- queue & delta


def build_queue(c: dict, qep: dict | None, cfg: dict, mode: str | None, selected: list) -> dict:
    rem = deep_merge(cfg["remediation"], (qep or {}).get("remediation", {}))
    mode = mode or rem.get("mode", "REVIEW_ONLY")
    selected = selected or rem.get("selected", []) or []
    approved = set(rem.get("approved", []))
    protected = rem.get("protected_paths", [])
    allowed = rem.get("allowed_paths", [])
    approval_cats = [x.lower() for x in rem.get("approval_required_for", [])]
    max_att, max_cyc = rem.get("max_attempts_per_finding", 2), rem.get("max_cycles", 2)
    cycle_limit = c.get("remediation_cycles", 0) >= max_cyc
    items = []
    for f in c["findings"]:
        if not _open(f):
            continue
        it = {"id": f["id"], "severity": f["severity"], "confidence": f["confidence"], "status": f["status"],
              "title": f["title"], "location": _loc(f), "remediation_status": f.get("remediation_status"),
              "attempts": c.get("remediation_attempts", {}).get(f["id"], 0), "fix_risk": f.get("fix_risk")}
        file = (f.get("location") or {}).get("file")
        why = []
        if f["status"] not in ACTIONABLE_STATUS and not (f["status"] == "HARDENING" and f["id"] in selected):
            it["action"], why = "VALIDATE_FIRST" if f["status"] in ("SUSPECTED", "NOT_VERIFIED") else "REPORT_ONLY", [
                f"status {f['status']} is not eligible for code changes"]
        elif f["scope_relation"] == "OUT_OF_SCOPE":
            it["action"], why = "REPORT_ONLY", ["out of scope"]
        elif f.get("remediation_status") in ("DEFERRED",):
            it["action"], why = "REPORT_ONLY", ["deferred"]
        elif it["attempts"] >= max_att:
            it["action"], why = "EXHAUSTED", [f"{it['attempts']} attempt(s) reached limit {max_att}"]
        elif cycle_limit:
            it["action"], why = "EXHAUSTED", [f"remediation cycle limit {max_cyc} reached"]
        else:
            if f["scope_relation"] in ("DEPENDENCY", "IMPACTED"):
                why.append(f"scope relation {f['scope_relation']}")
            if file and any(path_matches(file, p) for p in protected):
                why.append("protected path")
            if file and allowed and not any(path_matches(file, p) for p in allowed):
                why.append("outside allowed_paths")
            cat = f["category"].lower()
            if any(a in cat or cat in a for a in approval_cats):
                why.append(f"category '{f['category']}' requires approval")
            if f.get("fix_risk") == "HIGH":
                why.append("high fix risk")
            if f.get("needs_approval"):
                why.append(f"approval requested: {f['needs_approval']}")
            if why and f["id"] in approved:
                why = [f"approved by developer ({'; '.join(why)})"]
                approved_now = True
            else:
                approved_now = False
            if mode == "REVIEW_ONLY":
                it["action"] = "REPORT_ONLY"
                why.insert(0, "mode REVIEW_ONLY")
            elif mode == "SUGGEST_FIXES":
                it["action"] = "SUGGEST"
            elif why and not approved_now:
                it["action"] = "NEEDS_APPROVAL"
            elif mode == "FIX_SELECTED":
                it["action"] = "FIX" if f["id"] in selected else "SUGGEST"
            elif mode == "SAFE_AUTO_FIX":
                it["action"] = "FIX" if f.get("fix_risk") == "LOW" else "SUGGEST"
                if f.get("fix_risk") != "LOW":
                    why.append("fix_risk not assessed LOW")
            else:
                it["action"] = "FIX"
        it["why"] = why
        items.append(it)
    order = {"FIX": 0, "NEEDS_APPROVAL": 1, "SUGGEST": 2, "VALIDATE_FIRST": 3, "REPORT_ONLY": 4, "EXHAUSTED": 5}
    items.sort(key=lambda x: (order[x["action"]], -SEV_ORDER[x["severity"]], -CONF_ORDER[x["confidence"]], x["id"]))
    return {"run_id": c["run_id"], "mode": mode, "max_attempts_per_finding": max_att, "max_cycles": max_cyc,
            "cycles_used": c.get("remediation_cycles", 0), "items": items,
            "note": "Eligibility does not grant permission; FIX items still follow the authorized mode and approvals."}


def git_changed(root: Path, base: str | None) -> list:
    files = set()
    cmds = [["git", "diff", "--name-only", base]] if base else [["git", "diff", "--name-only", "HEAD"]]
    cmds.append(["git", "ls-files", "--others", "--exclude-standard"])
    for cmd in cmds:
        out = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=30)
        if out.returncode != 0:
            raise QdzError(f"git failed: {' '.join(cmd)}: {out.stderr.strip()}")
        files.update(x.strip() for x in out.stdout.splitlines() if x.strip())
    return sorted(files)


def compute_delta(qep, consolidated, changed: list) -> dict:
    def hits(refs):
        return sorted({c for c in changed for r in refs if path_matches(c, r)})
    assign = []
    for a in (qep or {}).get("assignments", []):
        if a["action"] != "RUN":
            continue
        refs = a.get("scope_refs", []) + a.get("context_refs", []) + a.get("targets", [])
        h = hits(refs)
        if h:
            assign.append({"id": a["id"], "skill": a["skill"], "because": h})
    findings = []
    for f in (consolidated or {}).get("findings", []):
        file = (f.get("location") or {}).get("file")
        if file and any(path_matches(c, file) for c in changed):
            findings.append({"id": f["id"], "status": f["status"], "remediation_status": f.get("remediation_status"),
                             "verify_with": f.get("verification_method")})
    tests = []
    for t in (consolidated or {}).get("tests", []):
        if t.get("covers") and hits(t["covers"]):
            tests.append({"id": t["id"], "command": t.get("command"), "because": hits(t["covers"])})
    scope_refs = [x["ref"] for x in ((qep or {}).get("scope") or {}).get("in", [])]
    scope_refs += [x["ref"] for x in ((qep or {}).get("scope") or {}).get("dependencies", [])]
    outside = [c for c in changed if scope_refs and not any(path_matches(c, r) for r in scope_refs)]
    return {"changed": changed, "rerun_assignments": assign, "reverify_findings": findings, "rerun_tests": tests,
            "changed_outside_scope": outside,
            "note": "Rerun only these. Changes outside scope need analyzer review before expanding scope."}


# --------------------------------------------------------------------------- knowledge index

KB_LINE = re.compile(r"^-\s+(K-\d{3,})\s*\|\s*([A-Z_]+)\s*\|\s*([A-Z_]+)\s*\|(.*)$")


def parse_index(path: Path) -> list:
    entries = []
    if not path.is_file():
        return entries
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        m = KB_LINE.match(line.strip())
        if not m:
            continue
        e = {"id": m.group(1), "type": m.group(2), "status": m.group(3), "paths": [], "tags": [],
             "doc": "", "summary": "", "line": n}
        for part in [p.strip() for p in m.group(4).split("|")]:
            if part.startswith("paths:"):
                e["paths"] = [x.strip() for x in part[6:].split(",") if x.strip()]
            elif part.startswith("tags:"):
                e["tags"] = [x.strip().lower() for x in part[5:].split(",") if x.strip()]
            elif re.match(r"^[\w./-]+\.md(#[\w-]+)?$", part):
                e["doc"] = part
            elif part:
                e["summary"] = (e["summary"] + " " + part).strip()
        entries.append(e)
    return entries


def kb_match(entries, paths, terms, include_all=False) -> list:
    out = []
    terms = [t.lower() for t in terms]
    for e in entries:
        if not include_all and e["status"] in ("OUTDATED", "SUPERSEDED"):
            continue
        why = []
        for p in paths:
            for ep in e["paths"]:
                if path_matches(p, ep) or path_matches(ep, p):
                    why.append(f"path {p}")
                    break
        for t in terms:
            if t in e["tags"] or t in e["summary"].lower():
                why.append(f"term {t}")
        if e["paths"] == ["*"] and e["type"] in ("POLICY", "DEVELOPER_PREFERENCE") and e["status"] == "ACTIVE":
            why.append("global policy")
        if why:
            out.append(dict(e, matched=sorted(set(why))))
    return out


def kb_lint(base: Path, max_lines: int) -> tuple[list, list]:
    errs, warns = [], []
    index = base / "INDEX.md"
    if not index.is_file():
        return [f"{index} not found"], []
    lines = index.read_text(encoding="utf-8").splitlines()
    if len(lines) > max_lines:
        warns.append(f"INDEX.md has {len(lines)} lines (> {max_lines}); consolidate")
    entries = parse_index(index)
    seen = {}
    for e in entries:
        if e["id"] in seen:
            errs.append(f"duplicate id {e['id']} (lines {seen[e['id']]} and {e['line']})")
        seen[e["id"]] = e["line"]
        if e["type"] not in KB_TYPES:
            errs.append(f"{e['id']}: unknown type {e['type']}")
        if e["status"] not in KB_STATUSES:
            errs.append(f"{e['id']}: unknown status {e['status']}")
        if not e["doc"]:
            warns.append(f"{e['id']}: no document reference")
        else:
            doc = base / e["doc"].split("#")[0]
            if not doc.is_file():
                errs.append(f"{e['id']}: document {e['doc']} missing")
            elif e["id"] not in doc.read_text(encoding="utf-8"):
                errs.append(f"{e['id']}: not found inside {e['doc']}")
        if "*" in e["paths"] and e["type"] not in ("POLICY", "DEVELOPER_PREFERENCE"):
            warns.append(f"{e['id']}: global paths '*' are reserved for POLICY/DEVELOPER_PREFERENCE entries")
        if not e["paths"] and not e["tags"]:
            warns.append(f"{e['id']}: no paths or tags - it can never be retrieved selectively")
    for p in base.rglob("*.md"):
        if "runs" in p.relative_to(base).parts:
            continue
        _, n = redact_text(p.read_text(encoding="utf-8", errors="replace"))
        if n:
            errs.append(f"{p.relative_to(base)}: possible secret value ({n} match(es)) - knowledge must never store secrets")
    return errs, warns


# --------------------------------------------------------------------------- tool detection

TOOL_BINARIES = {
    "test": ["pytest", "phpunit", "go", "mvn", "gradle", "dotnet", "cargo", "npm", "pnpm", "yarn", "bun", "composer", "php"],
    "browser": ["npx", "playwright", "chromium", "chromium-browser", "google-chrome", "firefox"],
    "security": ["semgrep", "codeql", "gitleaks", "osv-scanner", "trivy", "bandit", "gosec", "brakeman", "zap.sh", "zap-baseline.py"],
    "performance": ["k6", "locust", "artillery", "wrk", "ab", "hey", "lighthouse", "hyperfine"],
    "data": ["psql", "mysql", "sqlite3", "redis-cli", "mongosh", "docker"],
}
MANIFEST_HINTS = {
    "package.json": ["jest", "vitest", "mocha", "@playwright/test", "playwright", "cypress", "puppeteer",
                     "selenium-webdriver", "k6", "artillery", "lighthouse", "supertest", "ava", "@testing-library"],
    "composer.json": ["phpunit/phpunit", "pestphp/pest", "laravel/dusk", "codeception/codeception", "phpstan/phpstan"],
    "pyproject.toml": ["pytest", "hypothesis", "locust", "bandit", "playwright", "selenium"],
    "requirements.txt": ["pytest", "hypothesis", "locust", "bandit", "playwright", "selenium"],
    "requirements-dev.txt": ["pytest", "hypothesis", "locust", "bandit", "playwright", "selenium"],
    "go.mod": ["testify", "gomock", "chromedp", "rod"],
    "Gemfile": ["rspec", "capybara", "brakeman", "minitest"],
}


def detect_tools(root: Path) -> dict:
    out = {"binaries": {}, "project": {}, "notes": [
        "Browser MCP tools (Playwright MCP, Chrome DevTools MCP, Claude in Chrome) are agent tools: check the agent's own tool list.",
        "Absent tools mean the related check is BLOCKED or uses a lighter method - never a pass."]}
    for group, names in TOOL_BINARIES.items():
        out["binaries"][group] = sorted(n for n in names if shutil.which(n))
    for manifest, hints in MANIFEST_HINTS.items():
        p = root / manifest
        if p.is_file():
            text = p.read_text(encoding="utf-8", errors="replace")
            found = [h for h in hints if h in text]
            entry = {"found": found}
            if manifest == "package.json":
                try:
                    entry["scripts"] = sorted(json.loads(text).get("scripts", {}).keys())
                except ValueError:
                    pass
            out["project"][manifest] = entry
    for cfgf in ("phpunit.xml", "phpunit.xml.dist", "pytest.ini", "playwright.config.ts", "playwright.config.js",
                 "cypress.config.ts", "cypress.config.js", "jest.config.js", "vitest.config.ts", "k6", "docker-compose.yml",
                 "compose.yaml", ".semgrep.yml", ".gitleaks.toml", "Makefile"):
        if (root / cfgf).exists():
            out["project"].setdefault("config_files", []).append(cfgf)
    return out


# --------------------------------------------------------------------------- evidence provenance

ARTIFACT_TYPES = {"file", "diff", "test_output", "command", "benchmark", "screenshot", "browser_trace",
                  "network_trace", "log_excerpt", "report"}
PROVENANCE_OK = {"MECHANICAL", "PRESENT"}


def sha256_file(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_path_like(ref: str) -> bool:
    if not ref or " " in ref.strip() or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", ref) or ref.startswith("#"):
        return False
    return True


def local_path(root: Path, ref: str):
    """Return (resolved Path | None, problem | None) for a project-relative reference."""
    p = ref_path(ref)
    if not is_path_like(p):
        return None, None
    if os.path.isabs(p) or p.startswith("~") or ".." in Path(p).parts:
        return None, "absolute or parent-relative path"
    full = root / p
    try:
        resolved = full.resolve()
    except (OSError, RuntimeError):
        return None, "unresolvable path"
    if resolved != root and root not in resolved.parents:
        return None, "path resolves outside the workspace (symlink escape)"
    return resolved, None


def load_execs(run_dir: Path) -> dict:
    out = {}
    f = run_dir / "executions.jsonl"
    if f.is_file():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
                out[rec["exec_id"]] = rec
            except (ValueError, KeyError):
                continue
    return out


def classify_evidence(e: dict, root: Path, execs: dict) -> tuple:
    """MECHANICAL (qdz exec record + matching hash) | PRESENT (artifact exists, agent-reported) |
    MISSING | INVALID | TAMPERED | UNCHECKED (non-local evidence such as knowledge ids or URLs)."""
    if e.get("exec_id"):
        rec = execs.get(e["exec_id"])
        if not rec:
            return "MISSING", f"unknown exec_id {e['exec_id']}"
        log = root / rec["log"]
        if not log.is_file():
            return "MISSING", "execution log missing"
        if sha256_file(log) != rec["sha256"]:
            return "TAMPERED", "execution log changed after recording"
        return "MECHANICAL", f"exit {rec['exit_code']}"
    if e["type"] not in ARTIFACT_TYPES:
        return "UNCHECKED", ""
    path, problem = local_path(root, e["ref"])
    if problem:
        return "INVALID", problem
    if path is None:
        return "UNCHECKED", ""
    if not path.exists():
        return "MISSING", "referenced artifact does not exist"
    m = re.search(r":(\d+)(?:-(\d+))?(?:#|$)", e["ref"])
    if m and path.is_file():
        end = int(m.group(2) or m.group(1))
        with open(path, "rb") as fh:
            n = sum(1 for _ in fh)
        if end > n:
            return "INVALID", f"line {end} beyond end of file ({n} lines)"
    if e.get("sha256") and path.is_file() and sha256_file(path) != e["sha256"]:
        return "TAMPERED", "artifact hash differs from the recorded sha256"
    return "PRESENT", ""


def check_evidence(r: dict, root: Path, run_dir: Path, policy: str) -> tuple:
    errs, warns = [], []
    execs = load_execs(run_dir)
    status = {}
    for e in r.get("evidence", []):
        prov, why = classify_evidence(e, root, execs)
        status[e["id"]] = prov
        if prov in ("INVALID", "TAMPERED"):
            errs.append(f"evidence {e['id']} ({e['ref']}): {prov} - {why}")
        elif prov == "MISSING" and e.get("exec_id"):
            errs.append(f"evidence {e['id']}: {why}")
    for t in r.get("tests", []):
        ids = t.get("evidence", [])
        if t["status"] in ("PASSED", "FAILED", "ERROR") and ids and not any(status.get(i) in PROVENANCE_OK for i in ids):
            msg = f"test {t['id']} {t['status']}: no evidence could be located (agent-reported only)"
            (errs if policy == "STRICT" else warns).append(msg)
        linked = [execs[ev["exec_id"]] for ev in r.get("evidence", []) if ev["id"] in ids and ev.get("exec_id") in execs]
        if "exit_code" in t and linked and all(x["exit_code"] != t["exit_code"] for x in linked):
            errs.append(f"test {t['id']}: exit_code {t['exit_code']} contradicts the recorded execution")
        if t["status"] == "PASSED" and linked and len(linked) == 1 and linked[0]["exit_code"] != 0 and "exit_code" not in t:
            warns.append(f"test {t['id']} PASSED but its recorded execution exited {linked[0]['exit_code']}")
    for m in r.get("measurements", []):
        if not any(status.get(i) in PROVENANCE_OK for i in m.get("evidence", [])):
            msg = f"measurement {m['id']}: raw output could not be located"
            (errs if policy == "STRICT" else warns).append(msg)
    for fx in (r.get("remediation") or {}).get("fixes", []):
        v = fx["verification"]
        if v["status"] == "PASSED" and not any(status.get(i) in PROVENANCE_OK for i in v.get("evidence", [])):
            msg = f"fix {fx['finding_ids']}: verification PASSED but its evidence could not be located"
            (errs if policy == "STRICT" else warns).append(msg)
    return errs, warns


# --------------------------------------------------------------------------- scope enforcement (result validation, not a sandbox)


def _scope_lists(qep: dict, aid: str) -> dict:
    sc = qep.get("scope") or {}
    a = next((x for x in qep.get("assignments", []) if x["id"] == aid), {})
    ctx = qep.get("context") or {}
    return {
        "in": [x["ref"] for x in sc.get("in", [])] + a.get("scope_refs", []) + a.get("targets", []),
        "authorized": [x["ref"] for x in sc.get("dependencies", []) + sc.get("impacted", [])]
                      + a.get("context_refs", []) + [x["ref"] for x in ctx.get("reference_implementations", [])],
        "dependencies": [x["ref"] for x in sc.get("dependencies", []) + sc.get("impacted", [])],
        "out": [x["ref"] for x in sc.get("out", [])],
        "project": sc.get("type") == "PROJECT",
    }


def _matches_any(path: str, refs: list) -> bool:
    return any(path_matches(path, r) for r in refs if is_path_like(ref_path(r)))


def result_paths(r: dict) -> list:
    out = []
    for f in r.get("findings", []):
        if (f.get("location") or {}).get("file"):
            out.append(("finding " + f["id"], f["location"]["file"]))
    for ref in (r.get("scope_reviewed") or {}).get("refs", []):
        out.append(("scope_reviewed", ref))
    for x in (r.get("scope_reviewed") or {}).get("expanded", []):
        out.append(("expanded", x["ref"]))
    for t in r.get("tests", []):
        out += [("test " + t["id"] + " covers", c) for c in t.get("covers", [])]
    for e in r.get("evidence", []):
        if e["type"] in ARTIFACT_TYPES:
            out.append(("evidence " + e["id"], e["ref"]))
    for w in r.get("files_written", []):
        out.append(("files_written", w["path"]))
    for fx in (r.get("remediation") or {}).get("fixes", []):
        out += [("fix files", f) for f in fx["files"]]
    return [(w, p) for w, p in out if is_path_like(ref_path(p))]


def check_scope(r: dict, qep: dict | None, root: Path, cfg: dict) -> tuple:
    errs, warns = [], []
    for where, ref in result_paths(r):
        _, problem = local_path(root, ref)
        if problem:
            errs.append(f"{where}: '{ref}' {problem}")
    if not qep or errs:
        return errs, warns
    lists = _scope_lists(qep, r["assignment_id"])
    if lists["project"]:
        return errs, warns
    kdir = cfg["knowledge_dir"].rstrip("/")
    expanded = (r.get("scope_reviewed") or {}).get("expanded", [])
    for x in expanded:
        if not x.get("reason"):
            errs.append(f"expanded '{x['ref']}' has no reason")
        elif not _matches_any(ref_path(x["ref"]), lists["in"] + lists["authorized"]):
            warns.append(f"scope expansion beyond the authorized dependencies (recorded): {x['ref']} - {x['reason']}")
    exp_refs = [x["ref"] for x in expanded]
    allowed = lists["in"] + lists["authorized"] + exp_refs

    def inside(path):
        path = ref_path(path)
        return path.startswith(kdir + "/") or _matches_any(path, allowed)

    for ref in (r.get("scope_reviewed") or {}).get("refs", []):
        if not inside(ref):
            errs.append(f"scope_reviewed '{ref}' is outside the scope contract: record it in scope_reviewed.expanded "
                        "with a reason, or return a scope_expansion_request")
    for f in r.get("findings", []):
        file = (f.get("location") or {}).get("file")
        if not file or f["scope_relation"] == "OUT_OF_SCOPE":
            continue
        if f["scope_relation"] == "IN_SCOPE" and not _matches_any(file, lists["in"] + exp_refs):
            if _matches_any(file, lists["authorized"]):
                warns.append(f"finding {f['id']}: '{file}' is an authorized dependency - scope_relation should be DEPENDENCY")
            else:
                errs.append(f"finding {f['id']}: claims IN_SCOPE but '{file}' is outside the scope contract")
        elif f["scope_relation"] in ("DEPENDENCY", "IMPACTED") and not inside(file):
            errs.append(f"finding {f['id']}: '{file}' is not an authorized dependency and was not recorded as an expansion")
    for t in r.get("tests", []):
        for c in t.get("covers", []):
            if not inside(c):
                warns.append(f"test {t['id']} covers '{c}' outside the scope contract (regression coverage?)")
    persistence = (qep.get("permissions") or {}).get("test_persistence") or cfg["testing"]["persistence"]
    for w in r.get("files_written", []):
        if w["purpose"] == "APPLICATION_FIX" and r["skill"] != "qadozer-responder":
            errs.append(f"files_written '{w['path']}': only qadozer-responder may modify application code")
        if w["purpose"] in ("TEST", "FIXTURE") and persistence == "REUSE_ONLY" and not w["path"].startswith(kdir + "/"):
            errs.append(f"files_written '{w['path']}': test persistence is REUSE_ONLY")
    return errs, warns


# --------------------------------------------------------------------------- remediation authorization

MODE_RANK = {"REVIEW_ONLY": 0, "SUGGEST_FIXES": 1, "FIX_SELECTED": 2, "SAFE_AUTO_FIX": 2, "FULL_REMEDIATION": 3}
FIX_MODES = {"FIX_SELECTED", "SAFE_AUTO_FIX", "FULL_REMEDIATION"}


def authorized_remediation(qep: dict | None, cfg: dict) -> dict:
    return deep_merge(cfg["remediation"], (qep or {}).get("remediation", {}))


def check_mode_override(auth: dict, mode: str | None, selected: list) -> list:
    """A requested mode may narrow, never widen, the authorized remediation contract."""
    am = auth.get("mode", "REVIEW_ONLY")
    mode = mode or am
    allowed = {"REVIEW_ONLY": {"REVIEW_ONLY", "SUGGEST_FIXES"},
               "SUGGEST_FIXES": {"REVIEW_ONLY", "SUGGEST_FIXES"},
               "FIX_SELECTED": {"REVIEW_ONLY", "SUGGEST_FIXES", "FIX_SELECTED"},
               "SAFE_AUTO_FIX": {"REVIEW_ONLY", "SUGGEST_FIXES", "SAFE_AUTO_FIX"},
               "FULL_REMEDIATION": set(MODE_RANK)}[am]
    errs = []
    if mode not in allowed:
        errs.append(f"mode {mode} exceeds the authorized remediation mode {am}; "
                    "only the developer can widen it (QEP remediation.mode)")
    elif mode == "FIX_SELECTED" and am == "FIX_SELECTED" and selected:
        extra = sorted(set(selected) - set(auth.get("selected", [])))
        if extra:
            errs.append(f"findings {extra} are not in the authorized selection {auth.get('selected', [])}")
    return errs


def check_remediation(r: dict, qep: dict | None, cfg: dict, run_dir: Path, root: Path) -> list:
    rem = r.get("remediation")
    if not rem:
        return []
    auth = authorized_remediation(qep, cfg)
    errs = check_mode_override(auth, rem["mode"], [])
    if rem["mode"] not in FIX_MODES and rem.get("fixes"):
        errs.append(f"mode {rem['mode']} does not allow applying fixes")
    if rem.get("cycle", 1) > auth.get("max_cycles", 2):
        errs.append(f"cycle {rem.get('cycle')} exceeds max_cycles {auth.get('max_cycles', 2)}")
    if errs or not rem.get("fixes"):
        return errs
    fixed_ids = [fid for fx in rem["fixes"] for fid in fx["finding_ids"]]
    errs += check_mode_override(auth, rem["mode"], fixed_ids)
    if errs:
        return errs
    sel = fixed_ids if auth.get("mode") == "FULL_REMEDIATION" else auth.get("selected", [])
    current = consolidate_run(run_dir, cfg, root=root, write=False, exclude=r["assignment_id"])
    queue = build_queue(current, qep, cfg, rem["mode"], sel)
    base = load_json(run_dir / "baseline.json") if (run_dir / "baseline.json").is_file() else {"dirty": {}}
    snaps = load_json(run_dir / "rollback" / "manifest.json").get("files", {}) \
        if (run_dir / "rollback" / "manifest.json").is_file() else {}
    actions = {i["id"]: i for i in queue["items"]}
    approved = set(auth.get("approved", []))
    lists = _scope_lists(qep, r["assignment_id"]) if qep else None
    for fx in rem["fixes"]:
        for fid in fx["finding_ids"]:
            it = actions.get(fid)
            if not it or it["action"] != "FIX":
                why = f"{it['action']}: {'; '.join(it['why'])}" if it else "not an open finding of this run"
                errs.append(f"fix for {fid} is not authorized ({why})")
            if fx["attempt"] > auth.get("max_attempts_per_finding", 2):
                errs.append(f"fix for {fid}: attempt {fx['attempt']} exceeds max_attempts_per_finding")
        all_approved = all(fid in approved for fid in fx["finding_ids"])
        for f in fx["files"]:
            if any(path_matches(f, pp) for pp in auth.get("protected_paths", [])) and not all_approved:
                errs.append(f"fix modifies protected path '{f}' without approval")
            if auth.get("allowed_paths") and not any(path_matches(f, ap) for ap in auth["allowed_paths"]) and not all_approved:
                errs.append(f"fix modifies '{f}' outside allowed_paths")
            if lists and not lists["project"] and not all_approved and \
                    not _matches_any(f, lists["in"] + lists["dependencies"] + auth.get("allowed_paths", [])):
                errs.append(f"fix modifies '{f}', which is outside the scope contract")
            if ref_path(f) in base["dirty"] and ref_path(f) not in snaps:
                errs.append(f"'{f}' had uncommitted developer changes; take `qdz snapshot` before editing it")
    return errs


# --------------------------------------------------------------------------- workspace baseline, change detection, rollback


def git_dirty(root: Path, exclude: str) -> dict | None:
    try:
        out = subprocess.run(["git", "status", "--porcelain=v1", "-z", "-uall"], cwd=root, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    tokens = out.stdout.decode("utf-8", "replace").split("\0")
    files, i = {}, 0
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if len(tok) < 4:
            continue
        st, path = tok[:2], tok[3:]
        if "R" in st or "C" in st:
            i += 1
        if path == exclude or path.startswith(exclude.rstrip("/") + "/"):
            continue
        full = root / path
        files[path] = sha256_file(full) if full.is_file() else None
    return files


def git_head(root: Path) -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, timeout=30)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def private_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.chmod(path, 0o600)


def declared_changes(run_dir: Path) -> dict:
    """path -> list of (skill, purpose) declared by stored results and exported reports."""
    _, results = load_run(run_dir)
    out = {}
    for r in results:
        for w in r.get("files_written", []):
            out.setdefault(ref_path(w["path"]), []).append((r["skill"], w["purpose"]))
        for fx in (r.get("remediation") or {}).get("fixes", []):
            for f in fx["files"]:
                out.setdefault(ref_path(f), []).append((r["skill"], "APPLICATION_FIX"))
    ev = run_dir / "events.jsonl"
    if ev.is_file():
        for line in ev.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("event") == "report_exported":
                out.setdefault(e["path"], []).append(("qadozer-reporter", "REPORT"))
    return out


def check_changes(run_dir: Path, root: Path, cfg: dict) -> dict:
    base_f = run_dir / "baseline.json"
    if not base_f.is_file():
        raise QdzError("no baseline.json for this run (not a git workspace when the run started?)")
    base = load_json(base_f)
    current = git_dirty(root, cfg["knowledge_dir"])
    if current is None:
        raise QdzError("git status failed")
    qep = load_json(run_dir / "qep.json") if (run_dir / "qep.json").is_file() else None
    auth = authorized_remediation(qep, cfg)
    declared = declared_changes(run_dir)
    mf = run_dir / "rollback" / "manifest.json"
    snapshots = load_json(mf).get("files", {}) if mf.is_file() else {}
    items, errs, warns = [], [], []
    for path in sorted(set(current) | set(base["dirty"])):
        before, after = base["dirty"].get(path, "CLEAN"), current.get(path, "CLEAN")
        if before == after:
            continue
        decl = declared.get(path, [])
        kind = "MODIFIED_DEVELOPER_CHANGE" if before != "CLEAN" and after != "CLEAN" else \
            "REVERTED_DEVELOPER_CHANGE" if before != "CLEAN" else "NEW_CHANGE"
        item = {"path": path, "kind": kind, "declared_by": [f"{s}:{p}" for s, p in decl]}
        if not decl:
            item["problem"] = "undeclared modification"
        elif any(p == "APPLICATION_FIX" and s != "qadozer-responder" for s, p in decl):
            item["problem"] = "application change declared by a skill other than qadozer-responder"
        elif any(p == "APPLICATION_FIX" for s, p in decl):
            if any(path_matches(path, pp) for pp in auth.get("protected_paths", [])) and \
                    not auth.get("approved"):
                item["problem"] = "protected path modified"
            elif kind == "REVERTED_DEVELOPER_CHANGE":
                if path in snapshots:
                    warns.append(f"{path}: the fix restored the committed version, undoing the developer's uncommitted "
                                 "edit; the pre-fix copy is kept (qdz rollback)")
                else:
                    item["problem"] = "developer's uncommitted change was reverted without a snapshot"
        if kind == "MODIFIED_DEVELOPER_CHANGE" and "problem" not in item:
            warns.append(f"{path}: file with uncommitted developer changes was modified (declared) - review the diff")
        if "problem" in item:
            errs.append(f"{path}: {item['problem']} ({kind})")
        items.append(item)
    head = git_head(root)
    if head and base.get("head") and head != base["head"]:
        warns.append(f"HEAD moved during the run ({base['head'][:8]} -> {head[:8]}); QADozer never commits by itself")
    try:
        tracked = subprocess.run(["git", "ls-files", "--", f"{cfg['knowledge_dir'].rstrip('/')}/runs"], cwd=root,
                                 capture_output=True, text=True, timeout=30).stdout.split()
    except (OSError, subprocess.SubprocessError):
        tracked = []
    if tracked:
        errs.append(f"{len(tracked)} runtime artifact(s) under {cfg['knowledge_dir']}/runs are tracked by git - untrack them")
    return {"run_id": run_dir.name, "changes": items, "errors": errs, "warnings": warns,
            "note": "Detection only: this compares the workspace with the run baseline; it is not a sandbox."}


# --------------------------------------------------------------------------- automatic reporting triggers


def _state(run_dir: Path) -> dict:
    f = run_dir / "state.json"
    return load_json(f) if f.is_file() else {"wave": [], "emitted": [], "batch": 0}


def _save_state(run_dir: Path, st: dict) -> None:
    atomic_write(run_dir / "state.json", dump(st))


def auto_report(run_dir: Path, root: Path, cfg: dict, r: dict) -> list:
    """Deterministic reporter invocation after skills, batches, reviews and remediation. Each trigger fires once."""
    qep = load_json(run_dir / "qep.json") if (run_dir / "qep.json").is_file() else None
    triggers = deep_merge(cfg["reporting"]["auto_reports"], ((qep or {}).get("reporting") or {}).get("auto_reports") or {})
    if not cfg["reporting"].get("auto", True):
        return []
    st = _state(run_dir)
    _, results = load_run(run_dir)
    done = {x["assignment_id"] for x in results}
    sched = compute_schedule(qep, results)
    pending = [s for s in sched if s["state"] in ("READY", "READY_PARTIAL", "WAITING")]
    msgs, fire = [], []
    if st["wave"] and all(w in done for w in st["wave"]):
        st["batch"] += 1
        if triggers.get("batch"):
            fire.append((f"batch:{st['batch']}", "QUICK", False))
        st["wave"] = [s["id"] for s in sched if s["state"] in ("READY", "READY_PARTIAL")]
    n_resp = sum(1 for x in results if x["skill"] == "qadozer-responder")
    if triggers.get("skill"):
        fire.append((f"skill:{r['assignment_id']}:{r.get('completed_at')}", cfg["reporting"].get("intermediate_mode", "QUICK"), False))
    if r["skill"] == "qadozer-responder" and triggers.get("remediation"):
        fire.append((f"remediation:{r['assignment_id']}:{r.get('completed_at')}", "STANDARD", False))
    if qep and not pending and triggers.get("review"):
        fire.append((f"review:r{qep.get('revision', 1)}:c{n_resp}:n{len(results)}", "STANDARD", True))
    fire = [x for x in fire if x[0] not in st["emitted"]]
    if fire:  # one report per stored result, however many triggers coincide
        st["emitted"] += [k for k, _, _ in fire]
        trig = "+".join(k.split(":")[0] for k, _, _ in fire)
        mode = "STANDARD" if any(m == "STANDARD" for _, m, _ in fire) else cfg["reporting"].get("intermediate_mode", "QUICK")
        final = any(f for _, _, f in fire)
        c = consolidate_run(run_dir, cfg, root=root)
        text = redact_text(render(c, mode), extra=cfg["safety"].get("redact_patterns"))[0]
        out = run_dir / "reports" / f"report-r{c['revision']}.md"
        atomic_write(out, text)
        append_event(run_dir, {"event": "auto_report", "trigger": trig, "revision": c["revision"], "verdict": c["verdict"]})
        line = f"[qadozer] auto-report ({trig}): {c['verdict']} -> {out.relative_to(root)}"
        export = ((qep or {}).get("reporting") or {}).get("export_path") or cfg["reporting"].get("export_path")
        if final and export:
            exists = (root / export).exists()
            try:
                p = export_report(root, export, text, c["run_id"], "UPDATE" if exists else "CREATE")
                append_event(run_dir, {"event": "report_exported", "path": str(p.relative_to(root)), "mode": mode,
                                       "write_mode": "UPDATE" if exists else "CREATE"})
                line += f"; exported {p.relative_to(root)}"
            except QdzError as exc:
                line += f"; export skipped: {exc}"
        msgs.append(line)
    _save_state(run_dir, st)
    return msgs


# --------------------------------------------------------------------------- commands


def cmd_new_run(a, root, cfg):
    rid = a.id or f"qdz-{_dt.datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,63}", rid):
        raise QdzError("invalid run id")
    base = kb_dir(root, cfg)
    d = runs_dir(root, cfg) / rid
    if d.exists():
        raise QdzError(f"run already exists: {d}")
    (d / "results").mkdir(parents=True)
    gi = base / ".gitignore"
    if not gi.exists():
        atomic_write(gi, "# QADozer transient run state\nruns/\n")
    os.chmod(runs_dir(root, cfg), 0o700)
    os.chmod(d, 0o700)
    dirty = git_dirty(root, cfg["knowledge_dir"])
    if dirty is not None:
        atomic_write(d / "baseline.json", dump({"head": git_head(root), "dirty": dirty, "taken_at": now_iso()}))
    append_event(d, {"event": "run_started", "objective": a.objective or ""})
    print(dump({"run_id": rid, "run_dir": str(d.relative_to(root)),
                "baseline": "git" if dirty is not None else "none (not a git workspace)"}), end="")
    return 0


def _print_issues(errs, warns, label):
    for w in warns:
        print(f"WARN  {label}: {w}", file=sys.stderr)
    for e in errs:
        print(f"ERROR {label}: {e}", file=sys.stderr)


def cmd_validate(a, root, cfg):
    doc = load_json(a.file)
    errs, warns = validate_doc(a.kind, doc)
    _print_issues(errs, warns, a.file)
    if not errs and not a.quiet:
        print(f"OK {a.kind} {a.file}" + (f" ({len(warns)} warning(s))" if warns else ""))
    return 1 if errs else 0


def cmd_put_qep(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    q = load_json(a.file)
    if q.get("run_id") != d.name:
        raise QdzError(f"qep.run_id {q.get('run_id')} does not match run {d.name}")
    errs, warns = validate_doc("qep", q)
    _print_issues(errs, warns, "qep")
    if errs:
        return 1
    target = d / "qep.json"
    if target.exists():
        prev = load_json(target)
        rev = prev.get("revision", 1)
        atomic_write(d / f"qep.r{rev}.json", target.read_text(encoding="utf-8"))
        q["revision"] = rev + 1
    else:
        q.setdefault("revision", 1)
    q.setdefault("created_at", now_iso())
    atomic_write(target, dump(q))
    append_event(d, {"event": "analysis_completed", "revision": q["revision"]})
    st = _state(d)
    st["wave"] = [x["id"] for x in compute_schedule(q, load_run(d)[1]) if x["state"] in ("READY", "READY_PARTIAL")]
    _save_state(d, st)
    print(f"stored qep revision {q['revision']} -> {target.relative_to(root)}")
    _print_ready(d)
    return 0


def _print_ready(d: Path):
    qep, results = load_run(d)
    sched = compute_schedule(qep, results)
    ready = [s for s in sched if s["state"] in ("READY", "READY_PARTIAL")]
    if ready:
        par = [s["id"] for s in ready if s["parallel_safe"]]
        solo = [s["id"] for s in ready if not s["parallel_safe"]]
        msg = f"next: {', '.join(s['id'] + '(' + s['skill'].replace('qadozer-', '') + ')' for s in ready)}"
        if len(par) > 1:
            msg += f" | parallel-safe: {', '.join(par)}"
        if solo:
            msg += f" | run alone: {', '.join(solo)}"
        print(msg)
    blocked = [s for s in sched if s["state"] == "BLOCKED" and s["id"] not in {r['assignment_id'] for r in results}]
    for s in blocked:
        print(f"blocked: {s['id']} - {s.get('reason')}")
    if not ready and not any(s["state"] == "WAITING" for s in sched):
        print("no runnable assignments left: consolidate and report")


def cmd_put_result(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    r = load_json(a.file)
    if r.get("run_id") != d.name:
        raise QdzError(f"result.run_id {r.get('run_id')} does not match run {d.name}")
    errs, warns = validate_doc("result", r)
    _print_issues(errs, warns, "result")
    if errs:
        return 1
    qep = load_json(d / "qep.json") if (d / "qep.json").is_file() else None
    if qep:
        ids = {x["id"]: x for x in qep["assignments"]}
        asg = ids.get(r["assignment_id"])
        if asg is None and not a.allow_unplanned:
            raise QdzError(f"assignment {r['assignment_id']} is not in the QEP (use --allow-unplanned for revalidation results)")
        if asg and asg["skill"] != r["skill"]:
            raise QdzError(f"assignment {r['assignment_id']} belongs to {asg['skill']}, not {r['skill']}")
    e1, w1 = check_scope(r, qep, root, cfg)
    e2, w2 = check_evidence(r, root, d, ((qep or {}).get("evidence") or {}).get("policy") or cfg["evidence"]["policy"])
    e3 = check_remediation(r, qep, cfg, d, root)
    _print_issues(e1 + e2 + e3, w1 + w2, "result")
    if e1 + e2 + e3:
        append_event(d, {"event": "result_rejected", "assignment": r["assignment_id"], "errors": len(e1 + e2 + e3)})
        return 1
    r.setdefault("completed_at", now_iso())
    target = d / "results" / f"{r['assignment_id']}.json"
    if target.exists():
        n = 1
        while (d / "results" / "history" / f"{r['assignment_id']}.{n}.json").exists():
            n += 1
        (d / "results" / "history").mkdir(exist_ok=True)
        os.replace(target, d / "results" / "history" / f"{r['assignment_id']}.{n}.json")
    atomic_write(target, dump(r))
    append_event(d, {"event": "skill_completed", "assignment": r["assignment_id"], "skill": r["skill"], "status": r["status"]})
    if r.get("remediation"):
        record_post_fix(d, root, r)
    reports = auto_report(d, root, cfg, r)
    if a.quiet:
        return 0
    fc = {}
    for f in r.get("findings", []):
        k = f"{f['severity']} {f['status']}"
        fc[k] = fc.get(k, 0) + 1
    tc = {}
    for t in r.get("tests", []):
        tc[t["status"]] = tc.get(t["status"], 0) + 1
    rd = "; ".join(f"{x['gate']} {x['status']}" + (f"({x['target']})" if x.get("target") else "") for x in r.get("readiness", []))
    parts = [f"[qadozer] {r['assignment_id']} {r['skill'].replace('qadozer-', '')} {r['status']}"]
    if tc:
        parts.append("tests " + ", ".join(f"{n} {s.lower()}" for s, n in sorted(tc.items())))
    parts.append("findings " + (", ".join(f"{n} {k}" for k, n in sorted(fc.items())) or "none"))
    if rd:
        parts.append("readiness " + rd)
    if r.get("blockers"):
        parts.append(f"{len(r['blockers'])} blocker(s)")
    print(" · ".join(parts))
    _print_ready(d)
    for line in reports:
        print(line)
    return 0


def cmd_schedule(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    qep, results = load_run(d)
    sched = compute_schedule(qep, results)
    print(dump({"run_id": d.name, "assignments": sched}), end="")
    return 0


def cmd_consolidate(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    c = consolidate_run(d, cfg, a.merge, root=root)
    if a.json:
        print(dump(c), end="")
    else:
        print(f"consolidated {d.name} revision {c['revision']}: {c['verdict']} "
              f"({len(c['findings'])} finding(s), {len(c['possible_duplicates'])} possible duplicate pair(s))")
    return 0


def cmd_report(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    c = consolidate_run(d, cfg, root=root) if (a.refresh or not (d / "consolidated.json").is_file()) else load_json(d / "consolidated.json")
    mode = a.mode or cfg["reporting"]["final_mode"]
    text = render(c, mode)
    text = redact_text(text, extra=cfg["safety"].get("redact_patterns"))[0]
    if a.out:
        wm = a.write_mode or cfg["reporting"]["write_mode"]
        if mode == "MACHINE_READABLE" and not a.out.endswith(".json"):
            raise QdzError("MACHINE_READABLE export must use a .json path")
        p = export_report(root, a.out, text, c["run_id"], wm)
        append_event(d, {"event": "report_exported", "path": str(p.relative_to(root)), "mode": mode, "write_mode": wm})
        print(f"report written: {p.relative_to(root)} ({mode}, {wm})")
    else:
        atomic_write(d / "reports" / f"report-r{c['revision']}.{'json' if mode == 'MACHINE_READABLE' else 'md'}", text)
        sys.stdout.write(text)
    return 0


def cmd_queue(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    c = consolidate_run(d, cfg, root=root)
    qep = load_json(d / "qep.json") if (d / "qep.json").is_file() else None
    sel = [x.strip() for x in (a.select or "").split(",") if x.strip()]
    errs = check_mode_override(authorized_remediation(qep, cfg), a.mode, sel)
    if errs:
        _print_issues(errs, [], "queue")
        return 1
    q = build_queue(c, qep, cfg, a.mode, sel)
    print(dump(q), end="")
    return 0


def cmd_delta(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    qep = load_json(d / "qep.json") if (d / "qep.json").is_file() else None
    cons = load_json(d / "consolidated.json") if (d / "consolidated.json").is_file() else None
    changed = a.changed or git_changed(root, a.base)
    out = compute_delta(qep, cons, changed)
    append_event(d, {"event": "delta_computed", "changed": len(changed)})
    print(dump(out), end="")
    return 0


def cmd_kb(a, root, cfg):
    base = kb_dir(root, cfg)
    if a.kb_cmd == "match":
        entries = parse_index(base / "INDEX.md")
        out = kb_match(entries, a.paths or [], a.terms or [], a.all)
        print(dump({"index": str((base / "INDEX.md").relative_to(root)), "matches": out,
                    "note": "Load only the referenced sections. Knowledge never expands scope by itself."}), end="")
        return 0
    if a.kb_cmd == "lint":
        errs, warns = kb_lint(base, cfg["knowledge"]["max_index_lines"])
        _print_issues(errs, warns, "kb")
        if not errs:
            print(f"OK knowledge index ({len(parse_index(base / 'INDEX.md'))} entries)")
        return 1 if errs else 0
    if a.kb_cmd == "next-id":
        nums = [int(e["id"][2:]) for e in parse_index(base / "INDEX.md")]
        print(f"K-{(max(nums) + 1 if nums else 1):03d}")
        return 0
    return 2


def cmd_redact(a, root, cfg):
    text = sys.stdin.read() if a.file in (None, "-") else Path(a.file).read_text(encoding="utf-8", errors="replace")
    out, n = redact_text(text, pii=a.pii, extra=cfg["safety"].get("redact_patterns"))
    sys.stdout.write(out)
    print(f"[qadozer] redacted {n} value(s)", file=sys.stderr)
    return 0


def cmd_tools(a, root, cfg):
    print(dump(detect_tools(root)), end="")
    return 0


def cmd_config(a, root, cfg):
    print(dump(cfg), end="")
    return 0


def cmd_status(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    qep, results = load_run(d)
    print(f"run {d.name}: {(qep or {}).get('objective', '(no QEP)')}")
    for s in compute_schedule(qep, results):
        extra = s.get("reason") or (",".join(s.get("waiting_for", [])) and "waiting for " + ",".join(s["waiting_for"])) or ""
        print(f"  {s['id']:<10} {s['skill'].replace('qadozer-', ''):<13} {s['state']:<13} {extra}")
    if (d / "consolidated.json").is_file():
        c = load_json(d / "consolidated.json")
        print(f"last consolidation r{c['revision']}: {c['verdict']}")
    return 0


def cmd_clean(a, root, cfg):
    base = runs_dir(root, cfg)
    keep = a.keep if a.keep is not None else cfg["artifacts"]["keep_runs"]
    runs = sorted([p for p in base.glob("*") if p.is_dir()], key=lambda p: p.stat().st_mtime, reverse=True) if base.is_dir() else []
    old = runs[keep:]
    for p in old:
        if a.yes:
            shutil.rmtree(p)
            print(f"removed {p.relative_to(root)}")
        else:
            print(f"would remove {p.relative_to(root)}")
    if old and not a.yes:
        print("dry run: pass --yes to delete. Knowledge files and exported reports are never touched.")
    if not old:
        print(f"nothing to clean ({len(runs)} run(s), keeping {keep})")
    return 0


def record_post_fix(d: Path, root: Path, r: dict) -> None:
    mf = d / "rollback" / "manifest.json"
    if not mf.is_file():
        return
    man = load_json(mf)
    for fx in r["remediation"].get("fixes", []):
        for f in fx["files"]:
            ent = man["files"].get(ref_path(f))
            if ent is not None:
                full = root / ref_path(f)
                ent["post_fix_sha256"] = sha256_file(full) if full.is_file() else None
                ent["finding_ids"] = sorted(set(ent.get("finding_ids", []) + fx["finding_ids"]))
    private_write(mf, dump(man).encode("utf-8"))


def cmd_exec(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    argv = a.argv[1:] if a.argv and a.argv[0] == "--" else a.argv
    if not argv:
        raise QdzError("usage: qdz exec --run R -- <command> [args...]")
    n = sum(1 for _ in open(d / "executions.jsonl")) + 1 if (d / "executions.jsonl").is_file() else 1
    xid = f"X{n:03d}-{secrets.token_hex(2)}"
    start = _dt.datetime.now(_dt.timezone.utc)
    try:
        p = subprocess.run(argv, cwd=root, capture_output=True, timeout=a.timeout)
        code, out = p.returncode, p.stdout + (b"\n--- stderr ---\n" + p.stderr if p.stderr else b"")
    except subprocess.TimeoutExpired as exc:
        code, out = 124, (exc.stdout or b"") + b"\n[qadozer] TIMEOUT"
    except OSError as exc:
        code, out = 127, f"[qadozer] could not start: {exc}".encode()
    dur = int((_dt.datetime.now(_dt.timezone.utc) - start).total_seconds() * 1000)
    text = redact_text(out.decode("utf-8", "replace"), extra=cfg["safety"].get("redact_patterns"))[0]
    header = f"$ {' '.join(argv)}\n[qadozer] exec {xid} exit={code} duration_ms={dur}\n\n"
    log = d / "artifacts" / f"exec-{xid}.log"
    private_write(log, (header + text).encode("utf-8"))
    rec = {"exec_id": xid, "argv": argv, "exit_code": code, "started_at": start.replace(microsecond=0).isoformat(),
           "duration_ms": dur, "log": str(log.relative_to(root)), "sha256": sha256_file(log)}
    append_jsonl(d / "executions.jsonl", rec)
    tail = text.strip().splitlines()[-a.tail:] if a.tail else []
    for line in tail:
        print(line)
    print(f"[qadozer] exec {xid} exit={code} duration_ms={dur} log={rec['log']}")
    print(f'[qadozer] cite as evidence: {{"id": "...", "type": "test_output", "ref": "{rec["log"]}", "exec_id": "{xid}", "summary": "..."}}')
    return 0


def append_jsonl(path: Path, rec: dict) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def cmd_snapshot(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    mf = d / "rollback" / "manifest.json"
    man = load_json(mf) if mf.is_file() else {"files": {}}
    for f in a.files:
        full, problem = local_path(root, f)
        if problem or full is None:
            raise QdzError(f"cannot snapshot '{f}': {problem or 'not a local path'}")
        rel = str(full.relative_to(root))
        if rel in man["files"]:
            print(f"kept existing snapshot for {rel} (the first pre-fix copy is never overwritten)")
            continue
        ent = {"existed": full.is_file(), "taken_at": now_iso()}
        if full.is_file():
            data = full.read_bytes()
            snap = d / "rollback" / "files" / (rel + ".orig")
            private_write(snap, data)
            ent.update({"snapshot": str(snap.relative_to(root)), "pre_fix_sha256": sha256_file(full),
                        "mode": full.stat().st_mode & 0o777})
        man["files"][rel] = ent
        print(f"snapshot {rel}" + ("" if ent["existed"] else " (new file: rollback deletes it)"))
    private_write(mf, dump(man).encode("utf-8"))
    return 0


def cmd_rollback(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    mf = d / "rollback" / "manifest.json"
    if not mf.is_file():
        raise QdzError("no rollback snapshots in this run")
    man = load_json(mf)
    targets = {k: v for k, v in man["files"].items()
               if (not a.files or k in [ref_path(x) for x in a.files])
               and (not a.finding or a.finding in v.get("finding_ids", []))}
    if not targets:
        raise QdzError("no snapshot matches")
    rc = 0
    for rel, ent in sorted(targets.items()):
        full = root / rel
        cur = sha256_file(full) if full.is_file() else None
        if ent.get("post_fix_sha256", "unset") not in ("unset", cur) and not a.force:
            print(f"refused {rel}: changed after the fix was recorded (use --force after reviewing)")
            rc = 1
            continue
        action = "restore" if ent["existed"] else "delete (created by the fix)"
        if not a.yes:
            print(f"would {action} {rel}")
            continue
        if ent["existed"]:
            data = (root / ent["snapshot"]).read_bytes()
            atomic_write_bytes(full, data, ent.get("mode", 0o644))
        elif full.is_file():
            full.unlink()
        append_event(d, {"event": "rolled_back", "path": rel})
        print(f"{action}: {rel}")
    if not a.yes:
        print("dry run: pass --yes to apply")
    return rc


def atomic_write_bytes(path: Path, data: bytes, mode: int) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(3)}.tmp")
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def cmd_changes(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    out = check_changes(d, root, cfg)
    append_event(d, {"event": "changes_checked", "errors": len(out["errors"])})
    print(dump(out), end="")
    return 1 if out["errors"] else 0


def build_parser():
    p = argparse.ArgumentParser(prog="qdz.py", description="QADozer mechanical helper")
    p.add_argument("--root", help="workspace root (default: git toplevel or cwd)")
    p.add_argument("--version", action="version", version=f"qdz {VERSION}")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("new-run"); s.add_argument("--objective"); s.add_argument("--id"); s.set_defaults(fn=cmd_new_run)
    s = sub.add_parser("validate"); s.add_argument("kind", choices=sorted(KINDS)); s.add_argument("file")
    s.add_argument("--quiet", action="store_true"); s.set_defaults(fn=cmd_validate)
    s = sub.add_parser("put-qep"); s.add_argument("file"); s.add_argument("--run", required=True); s.set_defaults(fn=cmd_put_qep)
    s = sub.add_parser("put-result"); s.add_argument("file"); s.add_argument("--run", required=True)
    s.add_argument("--allow-unplanned", action="store_true"); s.add_argument("--quiet", action="store_true")
    s.set_defaults(fn=cmd_put_result)
    s = sub.add_parser("schedule"); s.add_argument("--run", default="latest"); s.set_defaults(fn=cmd_schedule)
    s = sub.add_parser("consolidate"); s.add_argument("--run", default="latest")
    s.add_argument("--merge", action="append", help="comma-separated finding ids proven equivalent")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_consolidate)
    s = sub.add_parser("report"); s.add_argument("--run", default="latest")
    s.add_argument("--mode", choices=["QUICK", "STANDARD", "DETAILED", "MACHINE_READABLE"])
    s.add_argument("--out", help="project-relative export path (.md / .json)")
    s.add_argument("--write-mode", choices=["CREATE", "UPDATE", "OVERWRITE", "APPEND", "VERSIONED"])
    s.add_argument("--refresh", action="store_true", help="re-consolidate before rendering"); s.set_defaults(fn=cmd_report)
    s = sub.add_parser("queue"); s.add_argument("--run", default="latest")
    s.add_argument("--mode", choices=["REVIEW_ONLY", "SUGGEST_FIXES", "FIX_SELECTED", "SAFE_AUTO_FIX", "FULL_REMEDIATION"])
    s.add_argument("--select", help="comma-separated finding ids"); s.set_defaults(fn=cmd_queue)
    s = sub.add_parser("delta"); s.add_argument("--run", default="latest"); s.add_argument("--base", help="git base ref")
    s.add_argument("--changed", nargs="*", help="explicit changed files (default: git)"); s.set_defaults(fn=cmd_delta)
    s = sub.add_parser("kb"); ks = s.add_subparsers(dest="kb_cmd", required=True)
    m = ks.add_parser("match"); m.add_argument("--paths", nargs="*"); m.add_argument("--terms", nargs="*")
    m.add_argument("--all", action="store_true", help="include OUTDATED/SUPERSEDED")
    ks.add_parser("lint"); ks.add_parser("next-id"); s.set_defaults(fn=cmd_kb)
    s = sub.add_parser("redact"); s.add_argument("file", nargs="?"); s.add_argument("--pii", action="store_true")
    s.set_defaults(fn=cmd_redact)
    s = sub.add_parser("tools"); s.set_defaults(fn=cmd_tools)
    s = sub.add_parser("config"); s.set_defaults(fn=cmd_config)
    s = sub.add_parser("status"); s.add_argument("--run", default="latest"); s.set_defaults(fn=cmd_status)
    s = sub.add_parser("clean"); s.add_argument("--keep", type=int); s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_clean)
    s = sub.add_parser("exec"); s.add_argument("--run", default="latest"); s.add_argument("--timeout", type=int, default=900)
    s.add_argument("--tail", type=int, default=15, help="print the last N output lines")
    s.add_argument("argv", nargs=argparse.REMAINDER); s.set_defaults(fn=cmd_exec)
    s = sub.add_parser("snapshot"); s.add_argument("--run", default="latest"); s.add_argument("files", nargs="+")
    s.set_defaults(fn=cmd_snapshot)
    s = sub.add_parser("rollback"); s.add_argument("--run", default="latest"); s.add_argument("--files", nargs="*")
    s.add_argument("--finding"); s.add_argument("--yes", action="store_true"); s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_rollback)
    s = sub.add_parser("changes"); s.add_argument("--run", default="latest"); s.set_defaults(fn=cmd_changes)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        root = workspace_root(args.root)
        cfg = load_config(root)
        return args.fn(args, root, cfg)
    except QdzError as exc:
        print(f"qdz: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
