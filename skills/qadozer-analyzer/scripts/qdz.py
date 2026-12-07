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

VERSION = "1.0.0"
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
                  "export_path": None, "write_mode": "CREATE", "fail_on_severity": "MEDIUM"},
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


def consolidate_run(run_dir: Path, cfg: dict, extra_merges=None) -> dict:
    qep, results = load_run(run_dir)
    merges_file = run_dir / "merges.json"
    merges = load_json(merges_file).get("merges", []) if merges_file.is_file() else []
    if extra_merges:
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
            evidence[f"{aid}/{e['id']}"] = e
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
        "remediation_cycles": len(cycles), "evidence": evidence, "changes": changes,
    }
    out = redact_obj(out, cfg["safety"].get("redact_patterns"))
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
        for t in (c["tests"] if mode == "DETAILED" else failed):
            line = f"- `{t['id']}` {t['status']}"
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
            if mode == "REVIEW_ONLY":
                it["action"] = "REPORT_ONLY"
                why.insert(0, "mode REVIEW_ONLY")
            elif mode == "SUGGEST_FIXES":
                it["action"] = "SUGGEST"
            elif why:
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
    append_event(d, {"event": "run_started", "objective": a.objective or ""})
    print(dump({"run_id": rid, "run_dir": str(d.relative_to(root))}), end="")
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
    return 0


def cmd_schedule(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    qep, results = load_run(d)
    sched = compute_schedule(qep, results)
    print(dump({"run_id": d.name, "assignments": sched}), end="")
    return 0


def cmd_consolidate(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    c = consolidate_run(d, cfg, a.merge)
    if a.json:
        print(dump(c), end="")
    else:
        print(f"consolidated {d.name} revision {c['revision']}: {c['verdict']} "
              f"({len(c['findings'])} finding(s), {len(c['possible_duplicates'])} possible duplicate pair(s))")
    return 0


def cmd_report(a, root, cfg):
    d = resolve_run(root, cfg, a.run)
    c = consolidate_run(d, cfg) if (a.refresh or not (d / "consolidated.json").is_file()) else load_json(d / "consolidated.json")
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
    c = consolidate_run(d, cfg)
    qep = load_json(d / "qep.json") if (d / "qep.json").is_file() else None
    q = build_queue(c, qep, cfg, a.mode, [x.strip() for x in (a.select or "").split(",") if x.strip()])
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
