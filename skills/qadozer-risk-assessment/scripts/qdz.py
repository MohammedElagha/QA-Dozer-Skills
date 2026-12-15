#!/usr/bin/env python3
"""qdz.py - QADozer mechanical helper (stdlib only, Python 3.8+).

Deterministic bookkeeping for QADozer skills so that agents spend reasoning on
engineering judgment, not on file shuffling:

  template     minimal valid result skeleton for a skill (fill it in instead of reading the contracts)
  route        FAST/STANDARD/FULL suggestion, related tests and matching knowledge (writes nothing)
  new-run      create a run registry under <knowledge_dir>/runs/<run_id>
  put-qep      validate and store the QADozer Execution Plan (QEP)
  put-result   validate and atomically store one assignment result (+ quick summary)
  validate     validate a qep / result / config JSON file (schema + semantic rules)
  schedule     dependency- and gate-aware execution state of every assignment
  consolidate  merge results: dedupe findings, apply remediation, compute verdict
  report       render QUICK/STANDARD/DETAILED/MACHINE_READABLE; safe Markdown export
  queue        prioritized remediation queue for the authorized mode
  delta        what must be revalidated after files changed, and the cheapest sufficient test strategy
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
import copy
import datetime as _dt
import fnmatch
import json
import os
import re
import secrets
import shutil
import subprocess
import time
import sys
from pathlib import Path

VERSION = "1.3.4"
SCHEMA_VERSION = "1.0"
HERE = Path(__file__).resolve().parent

SKILLS = [
    "qadozer-analyzer", "qadozer-architecture", "qadozer-functional", "qadozer-security",
    "qadozer-performance", "qadozer-e2e", "qadozer-reporter", "qadozer-responder", "qadozer-docs",
    "qadozer-risk-assessment",
]
SEV_ORDER = {"CRITICAL": 5, "HIGH": 4, "MEDIUM": 3, "LOW": 2, "INFO": 1}
CONF_ORDER = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
CLOSED_REMEDIATION = {"CLOSED", "DISMISSED"}
ACTIONABLE_STATUS = {"CONFIRMED", "POLICY_VIOLATION"}
DEFECT_FAILURES = {"CODE_DEFECT", "BUSINESS_LOGIC_VIOLATION", "REGRESSION"}
# A failure in one of these classes means verification is incomplete, not that the change is clean.
UNRESOLVED_FAILURES = {"TEST_DEFECT", "ENVIRONMENT_FAILURE", "DEPENDENCY_FAILURE", "REQUIREMENT_AMBIGUITY", "FLAKY_TEST"}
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
    "risk": {"sensitive_paths": {}, "rules": [], "unknown_floor": "MEDIUM"},
    "routing": {"fast_max_files": 3, "fast_max_lines": 80, "full_min_files": 15, "full_min_lines": 800,
                "sensitive_paths": [], "full_suite_max_seconds": 10, "small_suite_files": 5},
    "artifacts": {"keep_runs": 10},
    "enforcement": {"max_stop_blocks": 3},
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


SECRET_FLAG = re.compile(r"(?i)^-{1,2}[A-Za-z0-9_.-]*(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|"
                         r"private[_-]?key|credential|cookie|session|auth)[A-Za-z0-9_.-]*$")


def redact_argv(argv: list, extra: list | None = None) -> list:
    """Redact secrets in command arguments before they are stored: `--password=x`, `--token x`,
    `-u user:pass`, `KEY=value` assignments, URL credentials and known token formats."""
    out, hide_next = [], False
    for arg in argv:
        if hide_next:
            out.append("[REDACTED]")
            hide_next = False
            continue
        flag, eq, _ = arg.partition("=")
        if SECRET_FLAG.match(flag):
            if eq:
                out.append(f"{flag}=[REDACTED]")
            else:
                out.append(arg)
                hide_next = True
            continue
        if out and out[-1] in ("-u", "--user") and ":" in arg:
            out.append(arg.split(":", 1)[0] + ":[REDACTED]")
            continue
        out.append(redact_text(arg, extra=extra)[0])
    return out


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
    byid = {a["id"]: a for a in q.get("assignments", [])}
    for g in (q.get("risk") or {}).get("gates", []):  # mandatory risk gates cannot be removed or downgraded
        a = byid.get(g.get("assignment"))
        if (not a or a["action"] != "RUN" or a["skill"] != g["skill"]
                or DEPTH_RANK.get(a.get("depth") or "QUICK", 1) < DEPTH_RANK[g["min_depth"]]):
            errs.append(f"mandatory risk gate {g['id']} ({g['category']}: {g['skill']} >= {g['min_depth']}) "
                        "is missing, skipped or downgraded in the assignments")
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
            warns.append(f"test {t['id']}: FAILED without failure_class (the verdict treats it as a defect)")
        expect = t.get("expected_exit_code", 0)
        if t["status"] == "PASSED" and "exit_code" in t and t["exit_code"] != expect:
            errs.append(f"test {t['id']}: PASSED with exit_code {t['exit_code']} but expected_exit_code is {expect}"
                        + (" (declare expected_exit_code only for an intentional negative test)" if expect == 0 else ""))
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
        if r["remediation"].get("fixes") and not r["remediation"].get("revalidation"):
            warns.append("remediation applied fixes without revalidation{strategy, reason} (see `qdz delta`)")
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
    "risk": ("risk.schema.json", lambda doc: ([], [])),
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
    # a mandatory risk gate whose skill is disabled in config can never run: blocked before execution
    off = {m.group(1): c for c in ((qep or {}).get("risk") or {}).get("conflicts", [])
           for m in [re.match(r"(qadozer-[\w-]+) is disabled in config", c)] if m}
    gated = {by_id[g["assignment"]]["id"] for g in ((qep or {}).get("risk") or {}).get("gates", [])
             if g.get("assignment") in by_id and by_id[g["assignment"]]["skill"] in off}
    out = []
    for a in assignments:
        st = {"id": a["id"], "skill": a["skill"], "action": a["action"], "depth": a.get("depth"),
              "parallel_safe": a.get("parallel_safe", True)}
        if a["id"] in gated and a["id"] not in latest and a["action"] == "RUN":
            st.update(state="BLOCKED", gate_blocked=True, reason=off[a["skill"]])
        elif a["action"] == "SKIP":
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
    gate = None
    if (run_dir / ENFORCE_FILE).is_file():  # risk-enforced run: a PASS needs the mandatory stages, not just green checks
        struct, outc, blocked = gate_problems(run_dir, root, qep, results, schedule, readiness)
        probs = struct + outc
        # A FAIL verdict stands if the mandatory stages ran; anything else needs every stage and gate to be clean.
        complete = not struct if verdict == "FAIL" else not probs
        gate = {"enforced": True, "complete": complete, "problems": struct if verdict == "FAIL" else probs}
        if probs and verdict in ("PASS", "PASS_WITH_WARNINGS"):
            verdict, reasons = ("BLOCKED" if blocked else "INCOMPLETE"), probs
        elif probs and verdict != "FAIL":
            reasons = reasons + [p for p in probs if p not in reasons]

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
        "verdict": verdict, "verdict_reasons": reasons, "gate": gate, "fail_on_severity": threshold,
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
        elif t["status"] == "FAILED" and not t.get("failure_class"):
            reasons.append(f"test {t['id']} failed (unclassified - treated as a defect until classified)")
    latest_ready = {}
    for x in readiness:
        latest_ready[(x["gate"], x.get("target") or "*", x["assignment"])] = x
    for (gate, target, aid), x in latest_ready.items():
        if (gate == "functional" and x["status"] == "FAILED") or (gate == "architecture" and x["status"] == "BLOCKING_VIOLATION"):
            reasons.append(f"{gate} readiness {x['status']} for {target} ({aid})")
    if reasons:
        return "FAIL", reasons
    gate_blocked = [s for s in run if s.get("gate_blocked")]
    if gate_blocked:  # a mandatory risk gate cannot run (skill disabled): never PARTIAL/PASS, say why
        return "BLOCKED", [f"{s['id']} blocked: {s.get('reason', '')}" for s in gate_blocked]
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
        elif t["status"] == "FAILED" and t.get("failure_class") in UNRESOLVED_FAILURES:
            partial.append(f"test {t['id']} FAILED ({t['failure_class']}) - unresolved, verification incomplete")
    for x in latest_ready.values():
        if x["status"] in ("PARTIALLY_PASSED", "BLOCKED"):
            partial.append(f"{x['gate']} readiness {x['status']} for {x.get('target') or 'scope'}")
    if partial:
        return "PARTIAL", partial
    warn = [f"{f['id']} {f['severity']} {f['status']}: {f['title']}" for f in findings if _open(f)]
    warn += [f"test {t['id']} PASSED per agent report only (no evidence artifact located)" for t in tests
             if t["status"] == "PASSED" and t.get("evidence_level") == "AGENT_REPORTED"]
    warn += [f"test {t['id']} FAILED before this change (PRE_EXISTING_FAILURE)" for t in tests
             if t["status"] == "FAILED" and t.get("failure_class") == "PRE_EXISTING_FAILURE"]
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


# --------------------------------------------------------------------------- routing & cost-aware revalidation

TEST_FILE = re.compile(r"(^|/)(test_[^/]+\.py|[^/]+_test\.(py|go)|[^/]+\.(test|spec)\.[cm]?[jt]sx?|[^/]+Tests?\.(java|kt|cs|php)"
                       r"|[^/]+_spec\.rb)$")
SENSITIVE_PATH = re.compile(r"(?i)(auth|login|passw|secret|token|crypt|permission|acl\b|role|admin|session|payment|billing"
                            r"|checkout|migration|security|credential|oauth|jwt|\.env\b|settings|config)")
SENSITIVE_CODE = re.compile(r"(?i)\b(password|secret|api[_-]?key|private[_-]?key|token)\b|subprocess|os\.system|\beval\(|\bexec\("
                            r"|pickle\.loads|yaml\.load\(|execute\(\s*f[\"']|\.raw\(|innerHTML|dangerouslySetInnerHTML"
                            r"|require_\w+|authori[sz]|permission|csrf|cors")
FULL_SUITE_CMD = re.compile(r"unittest(\s+-\w+)*\s+discover|(^|\s)pytest(\s+-[\w-]+(=\S+)?)*\s*$|(npm|pnpm|yarn)( run)? test\s*$"
                            r"|go test \./\.\.\.|cargo test\s*$|(mvn|gradle|\./gradlew) test\s*$|phpunit\s*$|rspec\s*$")
SKIP_DIRS = {".git", "node_modules", ".qadozer", ".venv", "venv", "__pycache__", "dist", "build", ".tox", "vendor", ".claude"}


def list_files(root: Path) -> list:
    try:
        out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=root,
                             capture_output=True, text=True, timeout=30)
        if out.returncode == 0:
            return [x for x in out.stdout.splitlines() if x and not x.startswith(".qadozer/")]
    except (OSError, subprocess.SubprocessError):
        pass
    files = []
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        files += [str((Path(d) / n).relative_to(root)) for n in names]
    return files


CODE_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".rb", ".php", ".java", ".kt", ".cs", ".rs"}
IMPORT_LINE = re.compile(r"\s*(import|from|require|use|using|#include|mod)\b|.*\brequire\(|.*\bfrom\s+['\"]")


def _import_words(path: Path) -> set:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            head = fh.read(200_000)
    except OSError:
        return set()
    words = set()
    for line in head.splitlines():
        if IMPORT_LINE.match(line):
            words.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", line))
    return words


def related_tests(root: Path, changed: list, test_files: list, all_files: list | None = None, depth: int = 3) -> list:
    """Test files that exercise the changed files: changed tests themselves, and tests named after or importing a
    changed module or a module that (transitively, up to `depth` levels) imports one. A heuristic that errs
    toward more tests; callers fall back to the full suite when it finds nothing."""
    stems = set()
    for c in changed:
        p = Path(c)
        if not TEST_FILE.search(c) and p.stem not in ("__init__", "index", "main", "mod"):
            stems.add(p.stem)
    rel = set(c for c in changed if TEST_FILE.search(c))
    if not stems:
        return sorted(rel)
    src = [f for f in (all_files or []) if Path(f).suffix in CODE_EXT and not TEST_FILE.search(f)][:3000]
    imports = {f: _import_words(root / f) for f in src}
    for _ in range(depth):  # reverse-dependency closure: modules that import a changed module
        new = {Path(f).stem for f, w in imports.items() if w & stems and Path(f).stem not in ("__init__",)} - stems
        if not new:
            break
        stems |= new
    word = re.compile(r"\b(" + "|".join(re.escape(x) for x in sorted(stems)) + r")\b")
    for t in test_files:
        if any(re.search(rf"(^|[_/.]){re.escape(st)}([_.]|$)", Path(t).name.replace("test_", "", 1)) for st in stems):
            rel.add(t)
            continue
        if any(word.fullmatch(w) for w in _import_words(root / t)):
            rel.add(t)
    return sorted(rel)


def last_full_suite_ms(run_dirs: list) -> int | None:
    best = None
    for d in run_dirs:
        for rec in load_execs(d).values():
            if rec.get("exit_code") in (0, 1) and FULL_SUITE_CMD.search(" ".join(rec.get("argv", []))):
                best = rec["duration_ms"]
    return best


def revalidation_plan(root: Path, cfg: dict, changed: list, run_dirs: list, sensitive: bool = False) -> dict:
    r = cfg["routing"]
    files = list_files(root)
    tests_all = [f for f in files if TEST_FILE.search(f)]
    related = related_tests(root, changed, tests_all, files)
    src = [c for c in changed if not TEST_FILE.search(c)]
    full_ms = last_full_suite_ms(run_dirs)
    n, k = len(tests_all), len(related)
    if not tests_all:
        st, why = "NO_TESTS", "no test files found: verify with a focused reproduction and report the gap"
    elif full_ms is not None and full_ms <= r["full_suite_max_seconds"] * 1000:
        st, why = "FULL_SUITE", f"the full suite last ran in {full_ms / 1000:.1f}s (<= {r['full_suite_max_seconds']}s): as cheap as selecting, and broader"
    elif n <= r["small_suite_files"]:
        st, why = "FULL_SUITE", f"small suite ({n} test files): selecting would not save anything"
    elif src and not related:
        st, why = "FULL_SUITE", "no test file maps to the changed code: selection would be unreliable"
    elif 2 * k > n:
        st, why = "FULL_SUITE", f"the changed code is exercised by most test files ({k} of {n})"
    elif sensitive:
        st, why = "BROADER", f"targeted tests first ({k} of {n} files), then the full suite: the change is security-sensitive"
    else:
        st, why = "TARGETED", f"{k} of {n} test files exercise the changed code" + (
            f"; the full suite last took {full_ms / 1000:.0f}s" if full_ms else "")
    return {"strategy": st, "reason": why, "related_tests": related, "test_files_total": n,
            "last_full_suite_ms": full_ms}


def diff_stats(root: Path, base: str | None) -> list:
    """[(path, added, removed)] for tracked changes against base (default HEAD) plus untracked files."""
    stats = {}
    out = subprocess.run(["git", "diff", "--numstat", base or "HEAD"], cwd=root, capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise QdzError(f"git diff failed: {out.stderr.strip()[:200]}")
    for line in out.stdout.splitlines():
        a, d, f = line.split("\t", 2)
        stats[f] = (int(a) if a.isdigit() else 0, int(d) if d.isdigit() else 0)
    un = subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=root, capture_output=True, text=True, timeout=30)
    for f in un.stdout.splitlines():
        if f and not f.startswith(".qadozer/") and f not in stats:
            try:
                with open(root / f, "rb") as fh:
                    stats[f] = (sum(1 for _ in fh), 0)
            except OSError:
                stats[f] = (0, 0)
    return [(f, a, d) for f, (a, d) in sorted(stats.items())]


def compute_route(root: Path, cfg: dict, base: str | None = None) -> dict:
    """Deterministic FAST / STANDARD / FULL suggestion from the change itself. The request can only raise it
    (a fix, a report, 'deep' or 'full audit'); it never lowers what the change requires."""
    r = cfg["routing"]
    stats = diff_stats(root, base)
    files = [f for f, _, _ in stats]
    lines = sum(a + d for _, a, d in stats)
    added = subprocess.run(["git", "diff", "-U0", base or "HEAD"], cwd=root, capture_output=True, text=True, timeout=30).stdout
    added = "\n".join(x for x in added.splitlines() if x.startswith("+") and not x.startswith("+++"))
    sens_paths = [f for f in files if SENSITIVE_PATH.search(f) or any(path_matches(f, g) for g in r["sensitive_paths"])]
    sens_code = sorted({m.group(0).lower() for m in SENSITIVE_CODE.finditer(added)})
    untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=root, capture_output=True,
                               text=True, timeout=30).stdout.split()
    for f in untracked:  # untracked files are not in `git diff`
        if f in files:
            try:
                txt = (root / f).read_text(encoding="utf-8", errors="replace")[:200_000]
                sens_code = sorted(set(sens_code) | {m.group(0).lower() for m in SENSITIVE_CODE.finditer(txt)})
            except OSError:
                pass
    sensitive = bool(sens_paths or sens_code)
    reasons = []
    if not files:
        path, reasons = "FAST", ["no changes against " + (base or "HEAD")]
    elif len(files) >= r["full_min_files"] or lines >= r["full_min_lines"]:
        path = "FULL"
        reasons.append(f"large change ({len(files)} files, {lines} lines)")
    elif len(files) > r["fast_max_files"] or lines > r["fast_max_lines"] or sensitive:
        path = "STANDARD"
        if len(files) > r["fast_max_files"] or lines > r["fast_max_lines"]:
            reasons.append(f"{len(files)} files, {lines} lines (FAST limit {r['fast_max_files']} files / {r['fast_max_lines']} lines)")
    else:
        path = "FAST"
        reasons.append(f"small change ({len(files)} file(s), {lines} lines), nothing security-sensitive")
    if sens_paths:
        reasons.append("sensitive paths: " + ", ".join(sens_paths[:5]))
    if sens_code:
        reasons.append("sensitive constructs: " + ", ".join(sens_code[:6]))
    if sensitive and path == "STANDARD" and len(files) > r["fast_max_files"]:
        path = "FULL"
    plan = revalidation_plan(root, cfg, files, sorted(runs_dir(root, cfg).glob("*")) if runs_dir(root, cfg).is_dir() else [],
                             sensitive)
    kb = None
    idx = kb_dir(root, cfg) / "INDEX.md"
    if idx.is_file():
        kb = kb_match(parse_index(idx), files, [], False)
        try:  # entry docs are relative to the knowledge dir; print them relative to the project so they can be opened
            pre = idx.parent.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            pre = idx.parent.as_posix()
        kb = [dict(k, doc=f"{pre}/{k['doc']}" if k.get("doc") else "") for k in kb]
    return {"path": path, "reasons": reasons, "files": [{"path": f, "added": a, "removed": d} for f, a, d in stats],
            "lines_changed": lines, "sensitive": sensitive, "related_tests": plan["related_tests"],
            "test_files_total": plan["test_files_total"], "knowledge": kb}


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
        if t["status"] == "PASSED" and linked:
            # The latest cited execution decides; expected_exit_code marks an intentional negative test.
            order = list(execs)
            latest = max(linked, key=lambda x: order.index(x["exec_id"]))
            expect = t.get("expected_exit_code", 0)
            if latest["exit_code"] != expect:
                errs.append(f"test {t['id']} PASSED but its execution {latest['exec_id']} exited {latest['exit_code']} "
                            f"(expected {expect}; set expected_exit_code only for an intentional negative test, "
                            f"otherwise report FAILED or ERROR)")
            for x in linked:
                if x is not latest and x["exit_code"] != expect:
                    warns.append(f"test {t['id']}: earlier execution {x['exec_id']} exited {x['exit_code']} "
                                 f"(cite only the run that reflects the reported status, or classify FLAKY_TEST)")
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
        # stored results (reruns included), so a delta rerun after remediation refreshes the final report
        n_stored = len(results) + len(list((run_dir / "results" / "history").glob("*.json")))
        fire.append((f"review:r{qep.get('revision', 1)}:c{n_resp}:n{n_stored}", "STANDARD", True))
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
    q = None
    if a.scope_from_diff or a.skills or a.remediation:  # build and validate the plan before creating anything
        q = minimal_qep(root, rid, a)
        errs, _ = validate_doc("qep", q)
        if errs:
            raise QdzError("minimal QEP invalid: " + "; ".join(errs[:3]))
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
    out = {"run_id": rid, "run_dir": str(d.relative_to(root)),
           "baseline": "git" if dirty is not None else "none (not a git workspace)"}
    if q:
        q["revision"], q["created_at"] = 1, now_iso()
        atomic_write(d / "qep.json", dump(q))
        append_event(d, {"event": "analysis_completed", "revision": 1, "minimal": True})
        st = _state(d)
        st["wave"] = [x["id"] for x in compute_schedule(q, []) if x["state"] in ("READY", "READY_PARTIAL")]
        _save_state(d, st)
        out["qep"] = {"scope_in": [x["ref"] for x in q["scope"]["in"]],
                      "assignments": [f"{x['id']} {x['skill']}" for x in q["assignments"]],
                      "remediation": q.get("remediation")}
    print(dump(out), end="")
    return 0


RUNTIME_SKILLS = {"qadozer-e2e", "qadozer-performance"}


UNPLANNED_SKILLS = ("qadozer-responder", "qadozer-reporter", "qadozer-docs", "qadozer-analyzer", "qadozer-risk-assessment")


def minimal_qep(root: Path, rid: str, a) -> dict:
    """A deterministic minimal QEP (scope contract) for the STANDARD path and for inline reviews that lead to a fix:
    scope = the changed files, one RUN assignment per named skill, runtime skills gated on functional readiness,
    and only the remediation the developer stated. The analyzer is still used when scope or risk is unclear."""
    changed = [c for c in git_changed(root, a.base) if not c.startswith(".qadozer/")] if a.scope_from_diff else []
    extra = [x.strip() for x in (a.scope or "").split(",") if x.strip()]
    refs = list(dict.fromkeys(changed + extra))
    if not refs:
        raise QdzError("minimal QEP needs a scope: --scope-from-diff (with changes present) or --scope a,b")
    skills = [x.strip() if x.strip().startswith("qadozer-") else "qadozer-" + x.strip()
              for x in (a.skills or "").split(",") if x.strip()]
    unknown = [x for x in skills if x not in SKILLS]
    if unknown:
        raise QdzError(f"unknown skill(s): {', '.join(unknown)}")
    # coordination skills are never planned: the responder works from --remediation, the reporter and docs from results
    skipped = [x for x in skills if x in UNPLANNED_SKILLS]
    skills = list(dict.fromkeys(x for x in skills if x not in UNPLANNED_SKILLS))
    if skipped:
        print(f"[qadozer] not planned as assignments: {', '.join(skipped)} (the responder acts through --remediation)",
              file=sys.stderr)
    asgs, fun = [], None
    for i, sk in enumerate(skills, 1):
        x = {"id": f"A{i}", "skill": sk, "action": "RUN", "reason": "selected for this change (minimal plan)",
             "depth": a.depth, "scope_refs": refs}
        if sk == "qadozer-functional":
            fun = x["id"]
        asgs.append(x)
    for x in asgs:
        if x["skill"] in RUNTIME_SKILLS and fun:
            x["depends_on"] = [{"assignment": fun, "gate": "functional"}]
            x["parallel_safe"] = False
    q = {"schema_version": SCHEMA_VERSION, "run_id": rid, "objective": a.objective or "review of the current change",
         "scope": {"type": "CHANGE", "authorized_by": "developer request",
                   "in": [{"ref": r, "kind": "file"} for r in refs]},
         "risk": {"level": a.risk}, "assignments": asgs}
    if a.base:
        q["base_ref"] = a.base
    if a.remediation:
        q["remediation"] = {"mode": a.remediation}
        if a.select:
            q["remediation"]["selected"] = [x.strip() for x in a.select.split(",") if x.strip()]
    return q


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
    store_qep_revision(d, q)
    print(f"stored qep revision {q['revision']} -> {(d / 'qep.json').relative_to(root)}")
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
        # responder results are never planned assignments; check_remediation enforces their authorization
        if asg is None and not a.allow_unplanned and r["skill"] != "qadozer-responder":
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
    if a.json:
        print(dump({"run_id": d.name, "assignments": sched}), end="")
        return 0
    for x in sched:
        extra = (x.get("reason") or ("waiting for " + ",".join(x["waiting_for"]) if x.get("waiting_for") else "")
                 or ("targets " + ",".join(x["allowed_targets"]) if x.get("allowed_targets") else ""))
        print(f"{x['id']} {x['skill'].replace('qadozer-', '')} {x['state']}"
              + (" parallel-safe" if x.get("parallel_safe") and x["state"] in ("READY", "READY_PARTIAL") else "")
              + (f" - {extra}" if extra else ""))
    return 0


PREFIX = {"qadozer-functional": "FUN", "qadozer-security": "SEC", "qadozer-architecture": "ARC",
          "qadozer-performance": "PRF", "qadozer-e2e": "E2E", "qadozer-responder": "RSP"}
GATE_OF = {"qadozer-functional": ("functional", "PASSED"), "qadozer-architecture": ("architecture", "COMPATIBLE")}


def result_template(skill: str, run_id: str, aid: str) -> dict:
    """A minimal valid result skeleton: fill the <...> values, delete what you did not do."""
    ev = {"id": "E1", "type": "test_output", "ref": "<log path printed by qdz exec>", "exec_id": "<X001-xxxx>",
          "summary": "<what it shows>"}
    r = {"schema_version": SCHEMA_VERSION, "run_id": run_id, "skill": skill, "assignment_id": aid,
         "status": "COMPLETED", "summary": "<one line>",
         "tests": [{"id": "T1", "name": "<what was checked>", "command": "<command>", "status": "PASSED", "exit_code": 0,
                    "evidence": ["E1"]}],
         "evidence": [ev], "files_written": []}
    if skill != "qadozer-responder":
        r["findings"] = [{"id": f"{PREFIX.get(skill, 'FUN')}-001", "source_skills": [skill], "category": "<logic|security|...>",
                          "title": "<title>", "severity": "HIGH", "confidence": "HIGH", "status": "CONFIRMED",
                          "scope_relation": "IN_SCOPE", "location": {"file": "<path>", "lines": "10-12"},
                          "expected": "<requirement>", "actual": "<observed>", "evidence": ["E1"]}]
    if skill in GATE_OF:
        r["readiness"] = [{"gate": GATE_OF[skill][0], "status": GATE_OF[skill][1]}]
    if skill == "qadozer-responder":
        r["files_written"] = [{"path": "<file>", "purpose": "APPLICATION_FIX", "kept": True}]
        r["remediation"] = {"mode": "<the authorized mode>", "cycle": 1, "fixes": [
            {"finding_ids": ["<FUN-001>"], "root_cause": "<cause>", "attempt": 1, "files": ["<file>"],
             "change_summary": "<what changed>", "verification": {"method": "<check>", "status": "PASSED", "evidence": ["E1"]}}],
            "revalidation": {"strategy": "<TARGETED|FULL_SUITE|BROADER|NO_TESTS from qdz delta>", "reason": "<why>",
                             "tests_run": 0},
            "rollback": "qdz rollback --run <id> --finding <FUN-001> --yes"}
    return r


TEMPLATE_NOTES = [
    "# enums: test status PASSED|FAILED|ERROR|SKIPPED|BLOCKED|NOT_RUN (FAILED needs failure_class); finding status "
    "CONFIRMED|SUSPECTED|POLICY_VIOLATION|HARDENING|FALSE_POSITIVE|NOT_VERIFIED; severity CRITICAL|HIGH|MEDIUM|LOW|INFO",
    "# failure_class CODE_DEFECT|BUSINESS_LOGIC_VIOLATION|REGRESSION|TEST_DEFECT|ENVIRONMENT_FAILURE|DEPENDENCY_FAILURE|"
    "REQUIREMENT_AMBIGUITY|PRE_EXISTING_FAILURE|FLAKY_TEST; scope_relation IN_SCOPE|DEPENDENCY|IMPACTED|OUT_OF_SCOPE",
    "# evidence without exec_id: {\"id\", \"type\": file|diff|log_excerpt|..., \"ref\": \"path:line\"}. "
    "More fields (measurements, blockers, skipped, limitations, knowledge_candidates): contracts.md section 3.",
]


def cmd_template(a, root, cfg):
    if a.kind == "result":
        skill = a.skill if a.skill.startswith("qadozer-") else "qadozer-" + a.skill
        if skill not in SKILLS:
            raise QdzError(f"unknown skill {a.skill}")
        run_id, planned = a.run or "<run_id>", []
        if a.run:
            d = resolve_run(root, cfg, a.run)
            run_id = d.name
            if (d / "qep.json").is_file():
                planned = [x["id"] for x in load_json(d / "qep.json").get("assignments", []) if x.get("skill") == skill]
        if a.assignment and planned and a.assignment not in planned:
            raise QdzError(f"assignment {a.assignment} is not {skill}'s in this run; planned: {', '.join(planned)}")
        aid = a.assignment or ("R1" if skill == "qadozer-responder" else
                               planned[0] if len(planned) == 1 else "<assignment id from the QEP>")
        print(json.dumps(result_template(skill, run_id, aid), ensure_ascii=False))
        for line in TEMPLATE_NOTES:
            print(line)
    return 0


def cmd_route(a, root, cfg):
    r = compute_route(root, cfg, a.base)
    seed = seed_assessment(root, cfg, a.base) if r["files"] else None
    r["requested_path"] = r["path"]  # what the size of the change alone asks for
    r["enforced"] = False
    if seed:
        lv = {n: c["level"] for n, c in seed["categories"].items() if _rl(c["level"]) >= 2}
        ov = _max_level("LOW", *lv.values())
        r["risk"] = {"overall": ov, "categories": lv, "required_path": required_path(ov),
                     "assess": _rl(ov) >= 3 or (_rl(ov) >= 2 and PATH_RANK[r["path"]] >= 2)}
        if r["risk"]["required_path"] == "FULL":  # only HIGH/CRITICAL is mandatory; MEDIUM stays advisory
            r["path"] = "FULL"  # authoritative: risk can raise the path, never lower it
            r["enforced"] = True
    r["effective_path"] = r["path"]
    if r["enforced"]:
        if a.dry_run:
            r["enforcement"] = {"run_id": None, "note": "dry run: no run initialized"}
        else:
            r["enforcement"] = ensure_enforced_run(root, cfg, seed, r, a.base)
    if a.json:
        print(dump(r), end="")
        return 0
    lines = f"+{sum(f['added'] for f in r['files'])}/-{sum(f['removed'] for f in r['files'])}"
    print(f"[qadozer] route {r['path']}"
          + (f" (ENFORCED; the change size alone asked for {r['requested_path']})" if r["enforced"] and r["requested_path"] != "FULL" else
             " (ENFORCED)" if r["enforced"] else "") + f": {'; '.join(r['reasons'])}")
    print("changed: " + (", ".join(f"{f['path']} (+{f['added']}/-{f['removed']})" for f in r["files"][:12]) or "none")
          + (f" ... {len(r['files']) - 12} more" if len(r["files"]) > 12 else "") + f" [{lines}]")
    if seed:
        rk = r["risk"]
        print(f"risk seed: {rk['overall']} ({', '.join(f'{n} {v}' for n, v in rk['categories'].items()) or 'no category above LOW'})"
              + (f"; risk requires {rk['required_path']}" + (" - run qadozer-risk-assessment" if rk["assess"] else "")
                 if rk["assess"] or r["enforced"] else ""))
    if r["enforced"]:
        e = r["enforcement"]
        print("MANDATORY: this is not a suggestion. The inline FAST/STANDARD path will not be accepted for this change."
              + (f" Run {e['run_id']} is initialized ({e['state']}) with the risk seed and a seed QEP "
                 f"({len(e['assignments'])} assignment(s); gates: {', '.join(e['gates']) or 'none yet'})." if e.get("run_id") else ""))
        print("next: run qadozer-risk-assessment, then `qdz risk plan <assessment.json> --run " + (e.get("run_id") or "<run>")
              + "`, execute the planned assignments, then `qdz gate`. Only a COMPLETE gate allows a PASS verdict.")
    print(f"related tests: {', '.join(r['related_tests'][:10]) or 'none found'} "
          f"({len(r['related_tests'])} of {r['test_files_total']} test files)")
    if r["knowledge"] is None:
        print("knowledge: no index")
    else:
        print("knowledge: " + ("; ".join(f"{k['id']} {k['type']} {k['summary'][:90]} -> {k['doc'] or 'the index'}"
                                         for k in r["knowledge"][:5]) or "no entry matches the changed paths"))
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
    changed = [x.strip() for c in (a.changed or []) for x in c.split(",") if x.strip()] or git_changed(root, a.base)
    out = compute_delta(qep, cons, changed)
    sens = any(f.get("category") == "security" or "qadozer-security" in f.get("source_skills", [])
               for f in (cons or {}).get("findings", []) if f["id"] in {x["id"] for x in out["reverify_findings"]})
    plan = revalidation_plan(root, cfg, changed, [d], sens)
    out["revalidation"] = {k: plan[k] for k in ("strategy", "reason", "related_tests", "test_files_total", "last_full_suite_ms")}
    out["note"] = ("Rerun only these assignments. Verify with the revalidation strategy (escalate if risk requires); "
                   "record it in remediation.revalidation. Changes outside scope need analyzer review before expanding scope.")
    append_event(d, {"event": "delta_computed", "changed": len(changed), "strategy": plan["strategy"]})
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
    shown = redact_argv(argv, cfg["safety"].get("redact_patterns"))
    header = f"$ {' '.join(shown)}\n[qadozer] exec {xid} exit={code} duration_ms={dur}\n\n"
    log = d / "artifacts" / f"exec-{xid}.log"
    private_write(log, (header + text).encode("utf-8"))
    rec = {"exec_id": xid, "argv": shown, "exit_code": code, "started_at": start.replace(microsecond=0).isoformat(),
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


# --------------------------------------------------------------------------- risk assessment (analysis -> risk -> QEP)

RISK_ORDER = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
RISK_CATEGORIES = ["change_scope", "cross_module", "business_logic", "security", "data", "api_contract",
                   "performance", "concurrency", "regression", "infrastructure"]
RISK_DEPTH = {"MEDIUM": "QUICK", "HIGH": "FOCUSED", "CRITICAL": "DEEP"}
DEPTH_RANK = {"SKIP": 0, "QUICK": 1, "FOCUSED": 2, "DEEP": 3}
PATH_RANK = {"FAST": 1, "STANDARD": 2, "FULL": 3}
# Categories whose missing evidence is raised to risk.unknown_floor (unknown is not safe).
FLOOR_ON_MISSING = {"security", "data", "business_logic", "api_contract"}
# category -> [(skill, mode, minimum category level)]. Depth comes from the category's own level.
CATEGORY_CHECKS = {
    "security": [("qadozer-security", "STATIC", "MEDIUM"), ("qadozer-functional", None, "HIGH"),
                 ("qadozer-security", "DYNAMIC", "CRITICAL")],
    "data": [("qadozer-functional", None, "MEDIUM"), ("qadozer-security", "STATIC", "HIGH"),
             ("qadozer-architecture", None, "HIGH")],
    "business_logic": [("qadozer-functional", None, "MEDIUM")],
    "api_contract": [("qadozer-functional", None, "MEDIUM"), ("qadozer-architecture", None, "MEDIUM")],
    "cross_module": [("qadozer-architecture", None, "MEDIUM"), ("qadozer-functional", None, "HIGH")],
    "regression": [("qadozer-functional", None, "MEDIUM"), ("qadozer-e2e", None, "HIGH")],
    "performance": [("qadozer-performance", "STATIC", "MEDIUM"), ("qadozer-performance", "BENCHMARK", "CRITICAL")],
    "concurrency": [("qadozer-functional", None, "MEDIUM"), ("qadozer-performance", "STATIC", "HIGH")],
    "infrastructure": [("qadozer-security", "STATIC", "MEDIUM"), ("qadozer-architecture", None, "HIGH")],
    "change_scope": [("qadozer-architecture", None, "HIGH")],
}
CATEGORY_FOCUS = {
    "security": ["authn/authz on every entry point touched", "input validation and injection", "secrets/PII in logs and responses"],
    "data": ["transaction rollback on partial failure", "null/boundary values and constraints", "concurrent updates; migration reversibility"],
    "business_logic": ["rule boundaries and rounding", "error and empty-input paths"],
    "api_contract": ["response shape/status codes unchanged for existing clients", "required vs optional fields"],
    "cross_module": ["callers of the shared component", "layering and import direction"],
    "regression": ["existing behavior next to the change", "tests that cover the touched code"],
    "performance": ["queries or calls inside loops", "unbounded result sets and payloads"],
    "concurrency": ["shared mutable state", "ordering and idempotency of retries"],
    "infrastructure": ["config/secret handling", "deploy and rollback impact"],
    "change_scope": ["size and complexity of the change"],
}
GATE_RULES = [  # (category, minimum level, skill, mode, minimum depth by level)
    ("security", "HIGH", "qadozer-security", "STATIC", {"HIGH": "FOCUSED", "CRITICAL": "DEEP"}),
    ("data", "HIGH", "qadozer-functional", None, {"HIGH": "FOCUSED", "CRITICAL": "DEEP"}),
    ("data", "HIGH", "qadozer-security", "STATIC", {"HIGH": "QUICK", "CRITICAL": "FOCUSED"}),
]
RISK_PATH = {
    "security": re.compile(r"(?i)(auth|login|passw|secret|token|crypt|permission|\bacl\b|role|session|credential|oauth|jwt|csrf|cors|sanitiz)"),
    "data": re.compile(r"(?i)(migrat|schema|\.sql$|(^|/)(db|database|models?|repo|repositor\w*)(/|\.|_)|transaction|ledger)"),
    "api_contract": re.compile(r"(?i)(api|route|controller|endpoint|openapi|swagger|graphql|\.proto$|serializ)"),
    "business_logic": re.compile(r"(?i)(payment|billing|checkout|order|pricing|price|invoice|coupon|discount|cart|\btax|money|refund|ledger|inventory)"),
    "infrastructure": re.compile(r"(?i)(dockerfile|docker-compose|\.github/|\.gitlab|terraform|\.tf$|k8s|helm|nginx|\.env|deploy|\.ya?ml$"
                                 r"|jenkins|ansible|requirements\.txt|package(-lock)?\.json|pyproject|composer\.(json|lock)|go\.(mod|sum)|cargo\.)"),
    "cross_module": re.compile(r"(?i)(^|/)(common|shared|core|utils?|lib|base|middleware|kernel)(/|\.)"),
}
RISK_CODE = {
    "data": re.compile(r"(?i)\b(drop|truncate|alter)\s+(table|column|index|database)|delete\s+from|\bupdate\s+\w+\s+set\b"
                       r"|\.commit\(|rollback|begin\s+transaction|executemany|bulk_"),
    "destructive": re.compile(r"(?i)\b(drop\s+(table|column|database)|truncate\b)"),
    "performance": re.compile(r"(?i)(select\s.+\sfrom|\.query\(|\.execute\(|requests\.(get|post)|fetch\(|sleep\(|while\s+true|\.all\(\))"),
    "concurrency": re.compile(r"(?i)\b(thread|threading|lock|mutex|asyncio|async\s+def|await|atomic|multiprocessing|worker|celery|queue)\b"),
}
UI_PATH = re.compile(r"(?i)(\.(jsx|tsx|vue|svelte|html|css|scss)$|(^|/)(templates?|views?|components?|pages?|public|static)/)")
DOC_EXT = {".md", ".txt", ".rst", ".adoc"}


def _rl(level: str) -> int:
    return RISK_ORDER[level]


def _max_level(*levels) -> str:
    return max(levels, key=_rl)


def derive_level(c: dict) -> str:
    """Declared level, raised (never lowered below the declared level) by impact/likelihood/blast/reversibility factors."""
    declared = c.get("level") or "LOW"
    f = c.get("factors")
    if not f:
        return declared
    lvl = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}.get(f.get("impact", "LOW"), 1)
    if lvl >= 3 and (f.get("reversibility") == "IRREVERSIBLE" or f.get("blast_radius") == "SYSTEM"):
        lvl += 1
    if f.get("likelihood") == "LOW" and lvl <= 2:  # low likelihood only softens low-impact risks
        lvl -= 1
    names = {1: "LOW", 2: "MEDIUM", 3: "HIGH", 4: "CRITICAL"}
    return _max_level(declared, names[max(1, min(4, lvl))])


def _rule_floors(files: list, cfg: dict) -> dict:
    """Project rules and sensitive paths: {category: (level, reason)} floors from changed files (path rules only)."""
    out = {}
    rk = cfg.get("risk", {})
    for cat, globs in (rk.get("sensitive_paths") or {}).items():
        hit = [f for f in files if any(path_matches(f, g) for g in globs)]
        if hit:
            out[cat] = (_max_level("HIGH", out.get(cat, ("LOW", ""))[0]), f"sensitive path {hit[0]}")
    for r in rk.get("rules") or []:
        if r.get("paths") and not r.get("pattern"):
            hit = [f for f in files if any(path_matches(f, g) for g in r["paths"])]
            if hit:
                cur = out.get(r["category"], ("LOW", ""))
                if _rl(r["level"]) > _rl(cur[0]):
                    out[r["category"]] = (r["level"], r.get("reason") or f"project rule on {hit[0]}")
    return out


def effective_risk(assess: dict, cfg: dict) -> dict:
    """Per-category effective levels. Evidence gaps and project rules can only raise a level, never lower it."""
    cats = assess.get("categories") or {}
    files = (assess.get("affected") or {}).get("files") or []
    floors = _rule_floors(files, cfg)
    unk_floor = cfg.get("risk", {}).get("unknown_floor", "MEDIUM")
    eff = {}
    for name in RISK_CATEGORIES:
        c = cats.get(name)
        if c is None:
            c = {"level": "LOW", "evidence_state": "MISSING"}
        lvl, why = derive_level(c), []
        state = c.get("evidence_state") or "INFERRED"
        # A category the assessor raises with no evidence, trigger or file reference schedules nothing. Safety-critical
        # categories (FLOOR_ON_MISSING) and project rule floors are exempt: unknown is never treated as safe.
        if (_rl(lvl) >= 2 and name not in FLOOR_ON_MISSING and name not in floors
                and not (c.get("evidence") or c.get("triggers") or c.get("refs"))):
            lvl = "LOW"
            why.append(f"declared {c.get('level')} without evidence, trigger or reference: not scheduled")
        if state == "MISSING" and name in FLOOR_ON_MISSING and _rl(lvl) < _rl(unk_floor):
            lvl = unk_floor
            why.append("no evidence: raised to " + unk_floor)
        if name in floors and _rl(floors[name][0]) > _rl(lvl):
            lvl = floors[name][0]
            why.append(floors[name][1])
        eff[name] = {"level": lvl, "declared": c.get("level") or "LOW", "evidence_state": state, "raised_by": why,
                     "triggers": list(c.get("triggers") or []) + why, "evidence": c.get("evidence") or [],
                     "refs": c.get("refs") or [], "scenarios": c.get("scenarios") or []}
    return eff


def risk_confidence(eff: dict) -> str:
    missing = [n for n, e in eff.items() if e["evidence_state"] == "MISSING"]
    inferred = [n for n, e in eff.items() if e["evidence_state"] == "INFERRED"]
    if len(missing) > 2 or any(_rl(eff[n]["level"]) >= 3 for n in missing):
        return "LOW"
    if missing or len(inferred) > 2:
        return "MEDIUM"
    return "HIGH"


def required_path(overall: str) -> str:
    return {"LOW": "FAST", "MEDIUM": "STANDARD"}.get(overall, "FULL")


def _check_key(skill, mode):
    return (skill, mode)


def build_risk_plan(assess: dict, cfg: dict, selected: str | None = None) -> dict:
    """Pure function: assessment -> required path, checks, mandatory gates, skips, conflicts. No I/O."""
    eff = effective_risk(assess, cfg)
    overall = _max_level(*[e["level"] for e in eff.values()])  # max: low categories can never dilute a high one
    req = required_path(overall)
    path = req if not selected or PATH_RANK[selected] < PATH_RANK[req] else selected
    escalations, conflicts = [], []
    if selected and PATH_RANK[selected] < PATH_RANK[req]:
        top = [f"{n} {e['level']}" for n, e in eff.items() if _rl(e["level"]) >= _rl(overall) and _rl(overall) >= 3] or [overall]
        escalations.append(f"selected mode {selected} raised to {req}: overall risk {overall} ({', '.join(top[:4])})")
    need, skipped = {}, {}
    ui = bool(assess.get("ui_touched"))
    files = (assess.get("affected") or {}).get("files") or []
    for cat, checks in CATEGORY_CHECKS.items():
        e = eff[cat]
        for skill, mode, minlvl in checks:
            k = _check_key(skill, mode)
            if _rl(e["level"]) < _rl(minlvl) or (skill == "qadozer-e2e" and not ui):
                why = "no UI in scope" if skill == "qadozer-e2e" and _rl(e["level"]) >= _rl(minlvl) else f"{cat} is {e['level']} (needs {minlvl}+)"
                skipped.setdefault(k, why)
                continue
            n = need.setdefault(k, {"depth": "QUICK", "cats": [], "refs": [], "focus": []})
            if DEPTH_RANK[RISK_DEPTH[e["level"]]] > DEPTH_RANK[n["depth"]]:
                n["depth"] = RISK_DEPTH[e["level"]]
            n["cats"].append(cat)
            n["refs"] += e["refs"] or files
            n["focus"] += CATEGORY_FOCUS.get(cat, []) + e["scenarios"]
    gates = []
    for cat, minlvl, skill, mode, depths in GATE_RULES:
        lvl = eff[cat]["level"]
        if _rl(lvl) < _rl(minlvl):
            continue
        k = _check_key(skill, mode)
        n = need.setdefault(k, {"depth": "QUICK", "cats": [], "refs": list(eff[cat]["refs"] or files), "focus": []})
        if cat not in n["cats"]:
            n["cats"].append(cat)
        if DEPTH_RANK[depths[lvl]] > DEPTH_RANK[n["depth"]]:
            n["depth"] = depths[lvl]
        skipped.pop(k, None)
        g = {"category": cat, "skill": skill, "min_depth": depths[lvl],
             "reason": f"{cat} risk {lvl} requires {skill.replace('qadozer-', '')}"
                       f"{' ' + mode if mode else ''} at {depths[lvl]}+ (cannot be skipped or downgraded)"}
        if mode:
            g["mode"] = mode
        gates.append(g)
    enabled = set(cfg.get("enabled_skills") or SKILLS)
    for g in gates:
        if g["skill"] not in enabled:
            conflicts.append(f"{g['skill']} is disabled in config but mandatory gate '{g['category']}' requires it: "
                             "gate stays unmet and the verdict cannot PASS")
    if path != req and PATH_RANK[path] > PATH_RANK[req]:
        escalations.append(f"mode {path} chosen above risk-required {req}: assignments still follow category risk")
    order = [("qadozer-architecture", None), ("qadozer-functional", None), ("qadozer-security", "STATIC"),
             ("qadozer-performance", "STATIC"), ("qadozer-security", "DYNAMIC"), ("qadozer-performance", "BENCHMARK"),
             ("qadozer-e2e", None)]
    plan = []
    for k in order:
        if k not in need:
            continue
        n = need[k]
        x = {"_key": k, "skill": k[0], "action": "RUN", "depth": n["depth"],
             "reason": "risk: " + ", ".join(f"{c} {eff[c]['level']}" for c in dict.fromkeys(n["cats"])),
             "scope_refs": list(dict.fromkeys(n["refs"])), "focus": list(dict.fromkeys(n["focus"])),
             "risk_categories": list(dict.fromkeys(n["cats"])),
             "parallel_safe": not (k[0] == "qadozer-e2e" or k[1] in ("DYNAMIC", "BENCHMARK"))}
        if k[1]:
            x["mode"] = k[1]
        deps = []
        if k[0] in ("qadozer-e2e",) or k[1] == "BENCHMARK":
            deps.append(("qadozer-functional", None, "functional"))
        if k[1] == "DYNAMIC":
            deps += [("qadozer-security", "STATIC", "security_safety"), ("qadozer-functional", None, "functional")]
        x["_deps"] = [d for d in deps if (d[0], d[1]) in need]
        plan.append(x)
    return {"eff": eff, "overall": overall, "confidence": risk_confidence(eff), "required_path": req, "selected_path": selected,
            "path": path, "escalations": escalations, "conflicts": conflicts, "gates": gates, "assignments": plan,
            "skipped": {f"{k[0]}{':' + k[1] if k[1] else ''}": v for k, v in skipped.items()
                        if k not in need}}


def merge_plan(q: dict, plan: dict) -> dict:
    """Merge the risk plan into the QEP incrementally. Existing assignments keep their ids; those whose depth or
    scope grew are 'invalidated' (rerun); nothing already planned is ever dropped or downgraded."""
    asg = q.setdefault("assignments", [])
    runs = {(x["skill"], x.get("mode")): x for x in asg if x["action"] == "RUN"}
    used = {x["id"] for x in asg}

    def new_id():
        n = 1
        while f"A{n}" in used:
            n += 1
        used.add(f"A{n}")
        return f"A{n}"
    out = {"added": [], "invalidated": [], "unchanged": []}
    ids = {}
    for p in plan["assignments"]:
        k, cur = p["_key"], runs.get(p["_key"])
        if cur is None:
            x = {kk: v for kk, v in p.items() if not kk.startswith("_")}
            x["id"] = new_id()
            asg.append(x)
            runs[k] = x
            out["added"].append(x["id"])
        else:
            deeper = DEPTH_RANK[p["depth"]] > DEPTH_RANK.get(cur.get("depth") or "QUICK", 1)
            wider = bool(set(p["scope_refs"]) - set(cur.get("scope_refs") or []))
            if deeper or wider:
                cur["depth"] = p["depth"] if deeper else cur.get("depth", p["depth"])
                cur["scope_refs"] = list(dict.fromkeys((cur.get("scope_refs") or []) + p["scope_refs"]))
                cur["focus"] = list(dict.fromkeys((cur.get("focus") or []) + p["focus"]))
                cur["reason"] = p["reason"]
                out["invalidated"].append(cur["id"])
            else:
                out["unchanged"].append(cur["id"])
            cur["risk_categories"] = list(dict.fromkeys((cur.get("risk_categories") or []) + p["risk_categories"]))
        ids[k] = runs[k]["id"]
    for p in plan["assignments"]:
        x = runs[p["_key"]]
        deps = [{"assignment": ids[(s, m)], "gate": g} for s, m, g in p["_deps"]]
        have = {d["assignment"] for d in x.get("depends_on", [])}
        add = [d for d in deps if d["assignment"] not in have and d["assignment"] != x["id"]]
        if add:
            x["depends_on"] = x.get("depends_on", []) + add
        if not p["parallel_safe"]:
            x["parallel_safe"] = False
    ran = {s for s, _ in runs}
    asg[:] = [x for x in asg if not (x["action"] == "SKIP" and x["skill"] in ran and x.get("risk_categories") is not None)]
    have_skip = {x["skill"] for x in asg}
    for sk in ("qadozer-architecture", "qadozer-functional", "qadozer-security", "qadozer-performance", "qadozer-e2e"):
        if sk in have_skip:
            continue
        why = [v for k2, v in plan["skipped"].items() if k2.split(":")[0] == sk]
        asg.append({"id": new_id(), "skill": sk, "action": "SKIP", "depth": "SKIP", "risk_categories": [],
                    "reason": "risk assessment: " + (why[0] if why else "no category requires it")})
    old = {g["id"]: g for g in (q.get("risk") or {}).get("gates", [])}
    gates = list(old.values())
    for g in plan["gates"]:
        key = (g["category"], g["skill"], g.get("mode"))
        cur = next((o for o in gates if (o["category"], o["skill"], o.get("mode")) == key), None)
        tgt = runs[(g["skill"], g.get("mode"))]
        if cur:
            if DEPTH_RANK[g["min_depth"]] > DEPTH_RANK[cur["min_depth"]]:
                cur["min_depth"] = g["min_depth"]
            cur["assignment"] = tgt["id"]
        else:
            g = dict(g, assignment=tgt["id"], id=f"G{len(gates) + 1}")
            gates.append(g)
        if DEPTH_RANK[tgt.get("depth") or "QUICK"] < DEPTH_RANK[(cur or g)["min_depth"]]:
            tgt["depth"] = (cur or g)["min_depth"]
    skips = [f"{k}: {v}" for k, v in plan["skipped"].items()]
    eff = plan["eff"]
    q["risk"] = {"level": plan["overall"], "confidence": plan["confidence"], "path": plan["path"],
                 "selected_path": plan["selected_path"] or plan["path"],
                 "factors": [f"{n}: {t}" for n, e in eff.items() if _rl(e["level"]) >= 2 for t in e["triggers"][:2]][:10],
                 "categories": {n: e["level"] for n, e in eff.items()}, "gates": gates, "skipped": skips,
                 "escalations": plan["escalations"], "conflicts": plan["conflicts"]}
    return out


def _waves(asg: list) -> list:
    run = [x for x in asg if x["action"] == "RUN"]
    level, left = {}, list(run)
    for _ in range(len(run) + 1):
        for x in list(left):
            deps = [d["assignment"] for d in x.get("depends_on", []) if d["assignment"] in {r["id"] for r in run}]
            if all(d in level for d in deps):
                level[x["id"]] = 1 + max([level[d] for d in deps], default=0)
                left.remove(x)
    waves = {}
    for x in run:
        waves.setdefault(level.get(x["id"], 1), []).append(x)
    return [{"wave": n, "run": [x["id"] for x in v], "parallel": [x["id"] for x in v if x.get("parallel_safe", True)]
             if len(v) > 1 else []} for n, v in sorted(waves.items())]


def risk_report(assess: dict, plan: dict, q: dict, changes: dict | None = None) -> dict:
    eff, risk = plan["eff"], q["risk"]
    out = {"overall": plan["overall"], "confidence": plan["confidence"], "categories": risk["categories"],
           "path": plan["path"], "required_path": plan["required_path"], "escalations": plan["escalations"],
           "conflicts": plan["conflicts"],
           "evidence": {n: {"triggers": e["triggers"][:4], "evidence": e["evidence"][:4]} for n, e in eff.items() if _rl(e["level"]) >= 2},
           "affected": assess.get("affected") or {},
           "required": [{"id": x["id"], "skill": x["skill"].replace("qadozer-", ""), "mode": x.get("mode"), "depth": x.get("depth"),
                         "categories": x.get("risk_categories", [])} for x in q["assignments"] if x["action"] == "RUN"],
           "gates": risk["gates"], "skipped": risk["skipped"], "order": _waves(q["assignments"]),
           "unknowns": list(dict.fromkeys((assess.get("unknowns") or []) +
                                          [f"{n}: no evidence" for n, e in eff.items() if e["evidence_state"] == "MISSING"])),
           "limitations": assess.get("limitations") or []}
    if changes:
        out["plan_changes"] = changes
    return out


def _added_by_file(root: Path, base: str | None, removed: dict | None = None) -> dict:
    """Added text per file (untracked files count as fully added). When `removed` is given, it is filled with the
    removed text per file, which the seed uses to tell a logic change from an additive one."""
    out = subprocess.run(["git", "diff", "-U0", base or "HEAD"], cwd=root, capture_output=True, text=True, timeout=30).stdout
    cur, text = None, {}
    for line in out.splitlines():
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("--- "):
            continue
        elif cur and line.startswith("+"):
            text[cur] = text.get(cur, "") + line[1:] + "\n"
        elif cur and line.startswith("-") and removed is not None:
            removed[cur] = removed.get(cur, "") + line[1:] + "\n"
    for f in subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=root, capture_output=True,
                            text=True, timeout=30).stdout.split():
        try:
            text[f] = (root / f).read_text(encoding="utf-8", errors="replace")[:200_000]
        except OSError:
            pass
    return text


LOOP_LINE = re.compile(r"(?m)^\s*(for|while)\b|\.(map|forEach)\(|\bfor\s+\w+\s+in\b")
PERF_ALONE = re.compile(r"(?i)(sleep\(|while\s+true)")  # costly on their own; queries and calls only matter inside loops

LOOP_STMT = re.compile(r"^(\s*)(for|while)\b")
COMP_FOR = re.compile(r"\bfor\s+\w+(\s*,\s*\w+)*\s+in\b")


def _perf_in_loop(txt: str) -> bool:
    """A query/call counts only when repeated: inside a for/while body, or in a comprehension's element expression.
    A comprehension that merely iterates one query's result (`[x for x in conn.execute(..)]`) runs it once."""
    if PERF_ALONE.search(txt):
        return True
    loops = []  # indents of open loop statements
    for ln in txt.splitlines():
        if not ln.strip():
            continue
        ind = len(ln) - len(ln.lstrip())
        loops = [i for i in loops if i < ind]
        m = LOOP_STMT.match(ln)
        if m:
            loops.append(ind)
            ln = ln[m.end():]
        if RISK_CODE["performance"].search(ln) and (loops and not m or _elem_in_comp(ln)):
            return True
    return False


def _elem_in_comp(ln: str) -> bool:
    m = COMP_FOR.search(ln) or re.search(r"\.(map|forEach)\(", ln)
    return bool(m) and bool(RISK_CODE["performance"].search(ln[:m.start()] if COMP_FOR.search(ln) else ln[m.start():]))
INJECTION = re.compile(r"""(?i)(\bsql\b|\bselect\b|\bwhere\b|execute\()[^\n]*(\bf["']|\.format\(|\+=?\s*f?["'])|\bf["'][^\n]*\b(select|insert|update|delete|where|and)\b[^\n]*\{""")
SIGNATURE_LINE = re.compile(r"(?m)^\s*(def |class |func |function |export |public |private |protected |interface |type \w+ =)")


MSG_LINE = re.compile(r"^\s*(raise|throw|print|echo|log\w*\.\w+|logging\.\w+|logger\.\w+|warn\w*|console\.\w+)\b")


def _strip_msg(line: str) -> str:
    """Message-only edits (error text, log text) are not logic: compare such lines with string contents blanked."""
    return re.sub(r"(\"[^\"]*\"|'[^']*')", '""', line) if MSG_LINE.match(line) else line


def _logic_lines(text: str) -> list:
    """Changed lines that carry logic: not blank, not a comment, not an import."""
    return [x for x in text.splitlines()
            if x.strip() and not re.match(r"\s*(#|//|/\*|\*|--|import\b|from\s+\S+\s+import\b|\"\"\")", x)]


def seed_assessment(root: Path, cfg: dict, base: str | None = None) -> dict:
    """Cheap deterministic first pass from the diff only (paths, constructs, size). The risk-assessment skill refines it
    with analyzer findings; it never replaces the analyzer and never scans the codebase."""
    stats = diff_stats(root, base)
    stats = [s for s in stats if not s[0].startswith(".qadozer/")]
    files = [f for f, _, _ in stats]
    removed = {f: d for f, _, d in stats}
    lines = sum(a + d for _, a, d in stats)
    gone = {}
    text = _added_by_file(root, base, gone)
    code = [f for f in files if Path(f).suffix in CODE_EXT and not TEST_FILE.search(f)]
    nontest = [f for f in files if Path(f).suffix not in DOC_EXT and not TEST_FILE.search(f)]
    r = cfg["routing"]
    cats = {n: {"level": "LOW", "evidence_state": "OBSERVED" if files else "MISSING", "evidence": [], "triggers": [], "refs": []}
            for n in RISK_CATEGORIES}

    def raise_(cat, level, trigger, refs=()):
        c = cats[cat]
        if _rl(level) > _rl(c["level"]):
            c["level"] = level
        c["triggers"].append(trigger)
        c["refs"] = list(dict.fromkeys(c["refs"] + list(refs)))
        c["evidence"] += [f"diff: {x}" for x in refs][:3]

    def corroborated(f, cat):
        """A path match alone is a weak signal. It becomes strong with evidence from the diff of that file: a risky
        construct in the added lines, logic removed or rewritten, or a changed definition/signature."""
        add, rem = text.get(f, ""), gone.get(f, "")
        if cat == "security" and SENSITIVE_CODE.search(add) or cat == "data" and RISK_CODE["data"].search(add + rem):
            return True
        if SIGNATURE_LINE.search(add) and SIGNATURE_LINE.search(rem):
            return True
        a_l, r_l = _logic_lines(add), _logic_lines(rem)
        return bool(r_l) and not (len(a_l) == len(r_l) and [_strip_msg(x) for x in a_l] == [_strip_msg(x) for x in r_l])
    if not nontest:
        pass  # docs/tests only: every category stays LOW
    else:
        for cat in ("security", "data", "api_contract", "business_logic", "infrastructure", "cross_module"):
            ph = [f for f in (nontest if cat in ("infrastructure", "data") else code) if RISK_PATH[cat].search(f)]
            weak = [f for f in ph if not corroborated(f, cat)] if cat in ("security", "cross_module", "business_logic", "api_contract") else []
            strong = [f for f in ph if f not in weak]
            if cat == "security":
                ch = [f for f in code if SENSITIVE_CODE.search(text.get(f, ""))]
            elif cat == "data":
                ch = [f for f in nontest if RISK_CODE["data"].search(text.get(f, ""))]
            else:
                ch = []
            if cat == "security":  # string-built SQL is a security construct wherever it appears
                inj = [f for f in code if INJECTION.search(text.get(f, ""))]
                if inj:
                    raise_(cat, "HIGH", "string-built query (possible injection) in " + inj[0], inj)
            if cat == "security" and (ph or ch):
                lvl = "HIGH" if strong else "MEDIUM"  # path-only match: MEDIUM until the diff corroborates it
                raise_(cat, lvl, "sensitive " + (("path " + (strong or ph)[0] + ("" if strong else " (path only, diff not corroborating)"))
                                                 if ph else "construct in " + ch[0]), ph or ch)
            elif cat == "data" and (ph or ch):
                lvl = "HIGH" if ph and ch else "MEDIUM"
                bad = [f for f in files if RISK_CODE["destructive"].search(text.get(f, ""))]
                if bad:
                    lvl = "CRITICAL" if any(RISK_PATH["data"].search(f) for f in bad) else "HIGH"
                raise_(cat, lvl, "destructive schema/data operation in " + bad[0] if bad else "data path/operation " + (ph or ch)[0], ph or ch)
            elif cat == "api_contract" and ph:
                # HIGH only when an existing definition/route signature was removed or rewritten (clients may break)
                raise_(cat, "HIGH" if any(SIGNATURE_LINE.search(gone.get(f, "")) for f in strong) else "MEDIUM",
                       "API surface change " + ph[0], ph)
            elif cat == "business_logic" and ph:
                # a money/order path with a small logic edit is MEDIUM (the assessment may raise it); HIGH needs a data-integrity
                # construct (writes, commits, rollbacks) or a large rewrite on top of the path
                big = [f for f in strong if RISK_CODE["data"].search(text.get(f, "") + gone.get(f, ""))
                       or sum(a + d for f2, a, d in stats if f2 == f) >= 30]
                if big or strong:
                    raise_(cat, "HIGH" if big else "MEDIUM",
                           ("money/order/pricing logic with data writes or a large rewrite " if big else "money/order/pricing logic changed ") + ph[0], ph)
            elif cat == "infrastructure" and ph:
                raise_(cat, "HIGH" if any(re.search(r"(?i)prod", f) for f in ph) else "MEDIUM", "infra/deploy/dependency file " + ph[0], ph)
            elif cat == "cross_module" and ph:
                # generic names (util.py, common/, base.py) say little: only a changed definition or rewritten logic counts
                if strong:
                    raise_(cat, "HIGH", "shared component with changed logic or signature " + strong[0], strong)
                elif sum(a + d for f2, a, d in stats if f2 in ph) >= 40:
                    raise_(cat, "MEDIUM", "large change in shared-named file " + ph[0], ph)
        tops = {f.split("/")[0] if "/" in f else "." for f in code}
        if len(tops) >= 3:
            raise_("cross_module", "MEDIUM", f"change spans {len(tops)} top-level modules", code[:3])
        for cat in ("performance", "concurrency"):
            ch = [f for f in code if RISK_CODE[cat].search(text.get(f, ""))
                  and (cat != "performance" or _perf_in_loop(text.get(f, "")))]
            if ch:
                lvl = "HIGH" if cat == "concurrency" and cats["data"]["level"] != "LOW" else "MEDIUM"
                raise_(cat, lvl, f"{cat} construct in {ch[0]}", ch)
        if code and cats["business_logic"]["level"] == "LOW" and lines:
            cats["business_logic"]["evidence_state"] = "INFERRED"  # semantics need the analyzer's reading
        if code:
            rt = revalidation_plan(root, cfg, files, [], False)["related_tests"]
            if not rt:
                raise_("regression", "MEDIUM", "no related tests found for the changed code", code[:2])
                cats["regression"]["evidence_state"] = "INFERRED"
    if len(files) >= r["full_min_files"] or lines >= r["full_min_lines"]:
        raise_("change_scope", "HIGH", f"large change ({len(files)} files, {lines} lines)")
    elif len(files) > r["fast_max_files"] or lines > r["fast_max_lines"]:
        raise_("change_scope", "MEDIUM", f"{len(files)} files, {lines} lines")
    for rule in cfg.get("risk", {}).get("rules") or []:  # pattern rules need the diff text
        if rule.get("pattern"):
            pat = re.compile(rule["pattern"])
            hit = [f for f in files if (not rule.get("paths") or any(path_matches(f, g) for g in rule["paths"])) and pat.search(text.get(f, ""))]
            if hit:
                raise_(rule["category"], rule["level"], rule.get("reason") or f"project rule /{rule['pattern']}/ in {hit[0]}", hit)
    for cat, (lvl, why) in _rule_floors(files, cfg).items():
        raise_(cat, lvl, why, [f for f in files if any(path_matches(f, g) for g in
                                                       (cfg["risk"].get("sensitive_paths", {}).get(cat, []) +
                                                        [g2 for rl in cfg["risk"].get("rules", []) if rl["category"] == cat for g2 in rl.get("paths", [])]))][:3])
    return {"schema_version": SCHEMA_VERSION, "source": "seed", "categories": cats,
            "affected": {"files": files, "features": [], "dependencies": []},
            "ui_touched": any(UI_PATH.search(f) for f in files),
            "unknowns": ([] if files else ["no changes found: nothing to assess"]) +
                        ["business semantics, callers and dependencies not yet reviewed (seed is diff-only)"],
            "limitations": ["seed derived from paths, constructs and size only"]}


def store_qep_revision(d: Path, q: dict, event: dict | None = None) -> int:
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
    append_event(d, dict({"event": "analysis_completed", "revision": q["revision"]}, **(event or {})))
    st = _state(d)
    st["wave"] = [x["id"] for x in compute_schedule(q, load_run(d)[1]) if x["state"] in ("READY", "READY_PARTIAL")]
    _save_state(d, st)
    return q["revision"]


def _overlay(stored: dict, upd: dict) -> dict:
    """Reassessment input carries only the categories that changed; everything else is kept."""
    out = copy.deepcopy(stored)
    out["categories"] = dict(out.get("categories") or {})
    out["categories"].update(upd.get("categories") or {})
    aff = out.setdefault("affected", {"files": [], "features": [], "dependencies": []})
    for k, v in (upd.get("affected") or {}).items():
        aff[k] = list(dict.fromkeys((aff.get(k) or []) + v))
    for k in ("unknowns", "limitations"):
        out[k] = list(dict.fromkeys((out.get(k) or []) + (upd.get(k) or [])))
    if upd.get("ui_touched"):
        out["ui_touched"] = True
    out["source"] = "reassessment"
    return out


def cmd_risk(a, root, cfg):
    if a.risk_cmd == "seed":
        print(dump(seed_assessment(root, cfg, a.base)), end="")
        return 0
    assess = load_json(a.file)
    errs, warns = validate_doc("risk", assess)
    _print_issues(errs, warns, "risk")
    if errs:
        return 1
    d = resolve_run(root, cfg, a.run) if a.run else None
    q = load_json(d / "qep.json") if d and (d / "qep.json").is_file() else None
    reassess = a.risk_cmd == "reassess"
    if reassess:
        if not d or not (d / "risk.json").is_file():
            raise QdzError("reassess needs a run with a stored risk assessment (use 'risk plan' first)")
        before = {n: e["level"] for n, e in effective_risk(load_json(d / "risk.json"), cfg).items()}
        assess = _overlay(load_json(d / "risk.json"), assess)
    plan = build_risk_plan(assess, cfg, a.mode)
    changed = sorted(n for n, e in plan["eff"].items() if reassess and before.get(n) != e["level"])
    if q is None:
        files = (assess.get("affected") or {}).get("files") or []
        if d and not files:
            raise QdzError("risk plan needs a QEP (analyzer draft) or affected.files to build the scope")
        q = {"schema_version": SCHEMA_VERSION, "run_id": d.name if d else "preview", "objective": a.objective or "risk-driven review",
             "scope": {"type": "CHANGE", "in": [{"ref": f, "kind": "file"} for f in files]}, "assignments": []}
    deps = (assess.get("affected") or {}).get("dependencies") or []
    have = {x["ref"] for x in q["scope"].get("in", []) + q["scope"].get("dependencies", [])}
    newdeps = [{"ref": x, "kind": "file"} for x in deps if x not in have]
    if newdeps:
        q["scope"].setdefault("dependencies", []).extend(newdeps)
    stale = []
    changes = merge_plan(q, plan)
    if d:
        for aid in changes["invalidated"]:  # an invalidated check must rerun: its old result moves to history
            res = d / "results" / f"{aid}.json"
            if res.exists():
                n = 1
                while (d / "results" / "history" / f"{aid}.{n}.json").exists():
                    n += 1
                (d / "results" / "history").mkdir(exist_ok=True)
                os.replace(res, d / "results" / "history" / f"{aid}.{n}.json")
                stale.append(aid)
    errs, warns = validate_doc("qep", q)
    _print_issues(errs, warns, "qep")
    if errs:
        return 1
    if d:
        atomic_write(d / "risk.json", dump(assess))
        store_qep_revision(d, q, {"risk": plan["overall"], "reassessed": changed} if reassess else {"risk": plan["overall"]})
    out = risk_report(assess, plan, q, dict(changes, categories_changed=changed, results_archived=stale) if reassess else None)
    print(dump(out), end="")
    return 0


# --------------------------------------------------------------------------- deterministic enforcement
# The agent executes; the engine enforces. When the risk seed makes FULL mandatory, `route` initializes the run, and
# `gate` / the Stop hook refuse a PASS until the risk assessment, the QEP, the mandatory gates and a current review exist.

ENFORCE_FILE = "enforcement.json"


def _scope_hashes(root: Path, files: list) -> dict:
    out = {}
    for f in files:
        p = root / f
        out[f] = sha256_file(p) if p.is_file() else None
    return out


def _current_hashes(root: Path, base: str | None) -> dict:
    return _scope_hashes(root, [f for f, _, _ in diff_stats(root, base) if not f.startswith((".qadozer/", ".claude/"))])


def enforced_runs(root: Path, cfg: dict) -> list:
    base = runs_dir(root, cfg)
    cands = [p for p in base.glob("*") if (p / ENFORCE_FILE).is_file()] if base.is_dir() else []
    return sorted(cands, key=lambda p: p.stat().st_mtime)


def find_enforced_run(root: Path, cfg: dict, current: dict):
    """The run that already covers this change: an open run (any state of the files, the gate judges staleness) or a
    completed run whose accepted revision equals the current one."""
    for d in reversed(enforced_runs(root, cfg)):
        enf = load_json(d / ENFORCE_FILE)
        if enf.get("status") == "open" or (enf.get("status") == "complete" and enf.get("accepted") == current):
            return d, enf
    return None, None


def ensure_enforced_run(root: Path, cfg: dict, seed: dict, route: dict, base: str | None) -> dict:
    """Initialize (or reuse) the run the risk seed makes mandatory: seed risk state + seed QEP with the mandatory
    gates already planned. The risk-assessment skill refines it; it cannot be skipped."""
    current = _current_hashes(root, base)
    d, enf = find_enforced_run(root, cfg, current)
    reused = d is not None
    if not reused:
        for old in enforced_runs(root, cfg):  # an older open run is superseded by the new revision
            e = load_json(old / ENFORCE_FILE)
            if e.get("status") == "open":
                e["status"] = "superseded"
                atomic_write(old / ENFORCE_FILE, dump(e))
        rid = f"qdz-{_dt.datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
        d = runs_dir(root, cfg) / rid
        (d / "results").mkdir(parents=True)
        kb = kb_dir(root, cfg)
        if not (kb / ".gitignore").exists():
            atomic_write(kb / ".gitignore", "# QADozer transient run state\nruns/\n")
        os.chmod(runs_dir(root, cfg), 0o700)
        os.chmod(d, 0o700)
        dirty = git_dirty(root, cfg["knowledge_dir"])
        if dirty is not None:
            atomic_write(d / "baseline.json", dump({"head": git_head(root), "dirty": dirty, "taken_at": now_iso()}))
        append_event(d, {"event": "run_started", "objective": "risk-enforced review", "enforced": True})
        plan = build_risk_plan(seed, cfg, "FULL")
        q = {"schema_version": SCHEMA_VERSION, "run_id": rid, "objective": "risk-enforced review of the current change",
             "scope": {"type": "CHANGE", "authorized_by": "developer request",
                       "in": [{"ref": f, "kind": "file"} for f in current]}, "assignments": []}
        if base:
            q["base_ref"] = base
        merge_plan(q, plan)
        errs, _ = validate_doc("qep", q)
        if errs:
            raise QdzError("seed QEP invalid: " + "; ".join(errs[:3]))
        atomic_write(d / "risk.json", dump(seed))
        store_qep_revision(d, q, {"risk": plan["overall"], "seed": True})
        enf = {"run_id": rid, "status": "open", "effective_path": "FULL", "requested_path": route.get("requested_path"),
               "created_at": now_iso(), "created_ts": time.time(), "base": base, "files": current, "seed_overall": plan["overall"],
               "mandatory_gates": [{k: g.get(k) for k in ("category", "skill", "mode", "min_depth")} for g in plan["gates"]],
               "blocks": 0}
        atomic_write(d / ENFORCE_FILE, dump(enf))
        append_event(d, {"event": "enforcement_initialized", "overall": plan["overall"]})
    q = load_json(d / "qep.json")
    return {"run_id": d.name, "state": "reused" if reused else "initialized", "status": enf["status"],
            "assignments": [f"{x['id']} {x['skill'].replace('qadozer-', '')}{'/' + x['mode'] if x.get('mode') else ''} {x.get('depth', '')}"
                            for x in q["assignments"] if x["action"] == "RUN"],
            "gates": [f"{g['category']}->{g['skill'].replace('qadozer-', '')} {g['min_depth']}+"
                      for g in (q.get("risk") or {}).get("gates", [])]}


def gate_problems(run_dir: Path, root: Path, qep, results: list, schedule: list, readiness: list) -> tuple:
    """Why a PASS is not allowed for an enforced run. Returns (structural, outcome, blocked). Structural problems mean a
    mandatory stage was skipped or is stale (the verdict cannot be trusted whatever it says); outcome problems mean the
    stages ran but a gate or check did not pass (a FAIL verdict is then a legitimate, complete result). Cheap: reads
    stored state only."""
    enf = load_json(run_dir / ENFORCE_FILE)
    problems, outcome, blocked = [], [], False
    rf = run_dir / "risk.json"
    if not rf.is_file():
        problems.append("no risk assessment stored for this run")
    elif load_json(rf).get("source", "seed") == "seed":
        problems.append("risk assessment not performed: only the automatic seed exists "
                        "(run qadozer-risk-assessment, then `qdz risk plan <file> --run " + run_dir.name + "`)")
    if qep is None:
        problems.append("no QEP stored for this run")
        return problems, outcome, blocked
    runs = [x for x in qep.get("assignments", []) if x["action"] == "RUN"]
    if not runs:
        problems.append("the QEP plans no checks")
    if (qep.get("risk") or {}).get("conflicts"):
        blocked = True
        problems += [f"blocked: {c}" for c in qep["risk"]["conflicts"]]
    gates = list((qep.get("risk") or {}).get("gates") or [])
    for mg in enf.get("mandatory_gates", []):  # gates the seed made mandatory can never be dropped by a later assessment
        if not any(g["skill"] == mg["skill"] and g.get("mode") == mg.get("mode") for g in gates):
            problems.append(f"mandatory gate missing from the QEP: {mg['category']} -> {mg['skill']} {mg.get('mode') or ''}".strip())
    by_id = {r["assignment_id"]: r for r in results}
    for g in gates:
        r = by_id.get(g.get("assignment"))
        name = f"{g['category']} gate ({g['skill'].replace('qadozer-', '')}{'/' + g['mode'] if g.get('mode') else ''})"
        if r is None:
            problems.append(f"{name}: not executed ({g.get('assignment')} has no result)")
            continue
        if r.get("status") != "COMPLETED":
            problems.append(f"{name}: {g.get('assignment')} finished {r.get('status')}")
        if r.get("depth") and DEPTH_RANK[r["depth"]] < DEPTH_RANK[g["min_depth"]]:
            problems.append(f"{name}: ran at {r['depth']}, requires {g['min_depth']}+")
        gname = "security_safety" if g["skill"] == "qadozer-security" else "functional"
        mine = [x for x in readiness if x["assignment"] == g.get("assignment") and x["gate"] == gname]
        if not mine:
            problems.append(f"{name}: no {gname} readiness recorded")
        elif mine[-1]["status"] not in GATE_PASS[gname]:
            outcome.append(f"{name}: {gname} is {mine[-1]['status']}")
    for s in schedule:
        if s["action"] == "RUN" and s["state"] != "DONE":
            outcome.append(f"planned check not completed: {s['id']} {s['skill'].replace('qadozer-', '')} {s['state']}")
            blocked = blocked or s["state"] == "BLOCKED"
    stale = {f: h for f, h in enf.get("files", {}).items() if _scope_hashes(root, [f])[f] != h}
    if stale:
        decl = declared_changes(run_dir)
        bad = [f for f in stale if not any(p == "APPLICATION_FIX" for _, p in decl.get(f, []))]
        if bad:
            problems.append("results do not match the current revision: " + ", ".join(bad[:4])
                            + " changed after the review started (start a new review of the current change)")
    return problems, outcome, blocked


def gate_status(run_dir: Path, root: Path, cfg: dict) -> dict:
    c = consolidate_run(run_dir, cfg, root=root, write=False)
    g = c.get("gate") or {"enforced": False, "complete": True, "problems": []}
    v = c["verdict"]
    state = "COMPLETE" if g["complete"] and v in ("PASS", "PASS_WITH_WARNINGS", "FAIL") else \
        "BLOCKED" if v == "BLOCKED" else "INCOMPLETE"
    problems = g["problems"] or ([] if state == "COMPLETE" else c["verdict_reasons"])
    return {"gate": state, "verdict": v, "run_id": run_dir.name, "problems": problems[:12]}


def _no_run_status(root: Path, cfg: dict, base: str | None) -> dict:
    """No run covers the change: judge from the seed alone (writes nothing)."""
    if not diff_stats(root, base):
        return {"gate": "NOT_REQUIRED", "verdict": None, "problems": []}
    route = compute_route(root, cfg, base)
    seed = seed_assessment(root, cfg, base)
    ov = _max_level("LOW", *[c["level"] for c in seed["categories"].values()])
    if required_path(ov) == "FULL" or route["path"] == "FULL":
        return {"gate": "INCOMPLETE", "verdict": "INCOMPLETE", "run_id": None,
                "problems": [f"risk seed is {ov}: the FULL workflow is mandatory but no QADozer run, risk assessment or QEP exists "
                             "(run `qdz route`, then qadozer-risk-assessment)"]}
    return {"gate": "NOT_REQUIRED", "verdict": None, "problems": []}


def cmd_gate(a, root, cfg):
    d = None
    if a.run != "latest":
        d = resolve_run(root, cfg, a.run)
    else:
        cur, _ = find_enforced_run(root, cfg, _current_hashes(root, a.base)) if diff_stats(root, a.base) else (None, None)
        d = cur or (enforced_runs(root, cfg) or [None])[-1]
    st = gate_status(d, root, cfg) if d and (d / ENFORCE_FILE).is_file() else _no_run_status(root, cfg, a.base)
    if st["gate"] == "NOT_REQUIRED" and d and not (d / ENFORCE_FILE).is_file():
        st["note"] = "this run is not risk-enforced"
    if a.json:
        print(dump(st), end="")
    else:
        print(f"[qadozer] gate {st['gate']}" + (f" (verdict {st['verdict']})" if st.get("verdict") else ""))
        for p in st["problems"]:
            print(f"  - {p}")
    return 0 if st["gate"] in ("COMPLETE", "NOT_REQUIRED") else 3


def _engaged(transcript: str | None) -> bool:
    """Did this session actually use QADozer? Looks only at tool calls, not at the skill listing."""
    if not transcript or not os.path.isfile(transcript):
        return False
    try:
        with open(transcript, encoding="utf-8", errors="replace") as fh:
            txt = fh.read(20_000_000)
    except OSError:
        return False
    return bool(re.search(r"qdz\.py\\?\"?\s+(route|new-run|risk|gate)|\"skill\"\s*:\s*\"[^\"]*qadozer", txt))


def hook_stop(raw: str, root: Path, cfg: dict) -> dict | None:
    """Claude Code Stop hook. Returns a hook decision to block the stop, or None to allow it."""
    try:
        ev = json.loads(raw or "{}")
    except ValueError:
        return None
    base = None
    cur_files = _current_hashes(root, base) if diff_stats(root, base) else {}
    d, enf = find_enforced_run(root, cfg, cur_files)
    # Engaged = this session used QADozer (transcript tool calls, or the last answer names it), or a fresh open
    # enforced run exists for a change that is still uncommitted (headless sessions keep no transcript).
    fresh_open = bool(d and enf["status"] == "open" and cur_files and
                      time.time() - enf.get("created_ts", 0) < 3600)
    if not (_engaged(ev.get("transcript_path")) or re.search(r"(?i)qadozer", ev.get("last_assistant_message") or "") or fresh_open):
        return None
    if d is None:
        if not cur_files:
            return None
        route = compute_route(root, cfg, base)
        seed = seed_assessment(root, cfg, base)
        ov = _max_level("LOW", *[c["level"] for c in seed["categories"].values()])
        if required_path(ov) != "FULL":
            return None
        route["requested_path"] = route["path"]
        ensure_enforced_run(root, cfg, seed, route, base)
        d, enf = find_enforced_run(root, cfg, cur_files)
        if d is None:
            return None
    if enf["status"] == "complete":
        return None
    st = gate_status(d, root, cfg)
    if st["gate"] == "COMPLETE":
        enf["status"], enf["accepted"] = "complete", _current_hashes(root, enf.get("base"))
        atomic_write(d / ENFORCE_FILE, dump(enf))
        append_event(d, {"event": "gate_complete", "verdict": st["verdict"]})
        return None
    qd = load_json(d / "qep.json") if (d / "qep.json").is_file() else {}
    if st["gate"] == "BLOCKED" and (qd.get("risk") or {}).get("conflicts"):
        # a mandatory skill disabled in config: more agent work cannot clear it, so no reminder cycles
        enf["status"] = "abandoned"
        atomic_write(d / ENFORCE_FILE, dump(enf))
        append_event(d, {"event": "gate_blocked", "problems": st["problems"]})
        return {"systemMessage": f"QADozer gate BLOCKED for run {d.name}; it is NOT a valid PASS: " + "; ".join(st["problems"][:3])}
    limit = cfg.get("enforcement", {}).get("max_stop_blocks", 3)
    enf["blocks"] = enf.get("blocks", 0) + 1
    if enf["blocks"] > limit:
        enf["status"] = "abandoned"
        atomic_write(d / ENFORCE_FILE, dump(enf))
        append_event(d, {"event": "gate_abandoned", "problems": st["problems"]})
        return {"systemMessage": f"QADozer gate still {st['gate']} after {limit} reminders; run {d.name} is NOT a valid PASS: "
                                 + "; ".join(st["problems"][:3])}
    atomic_write(d / ENFORCE_FILE, dump(enf))
    left = "; ".join(st["problems"][:6])
    return {"decision": "block",
            "reason": f"QADozer gate {st['gate']} for run {d.name} ({enf['blocks']}/{limit}). Risk requires the FULL workflow and "
                      f"it is mandatory; an inline review cannot be accepted. Remaining: {left}. Do the remaining stages "
                      f"(risk assessment -> `qdz risk plan <file> --run {d.name}` -> planned assignments -> `qdz report`), "
                      "then answer. Do not report PASS until `qdz gate` says COMPLETE."}


def cmd_hook(a, root, cfg):
    if a.hook_cmd == "install":
        sp = Path(a.settings)
        data = load_json(sp) if sp.is_file() else {}
        cmd = f'python3 "{a.qdz}" hook stop'
        stops = data.setdefault("hooks", {}).setdefault("Stop", [])
        if not any("hook stop" in h.get("command", "") and "qdz.py" in h.get("command", "") for e in stops for h in e.get("hooks", [])):
            stops.append({"hooks": [{"type": "command", "command": cmd, "timeout": 30}]})
        sp.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(sp, json.dumps(data, indent=2) + "\n")
        print(f"[qadozer] Stop hook registered in {sp}")
        return 0
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    try:
        cwd = json.loads(raw or "{}").get("cwd")
    except ValueError:
        cwd = None
    try:
        if cwd:
            root = workspace_root(cwd)
            cfg = load_config(root)
        out = hook_stop(raw, root, cfg)
    except (QdzError, OSError, subprocess.SubprocessError):
        return 0  # a hook must never break the session; failing open is reported by `qdz gate`, not here
    if out:
        print(json.dumps(out))
    return 0



def build_parser():
    p = argparse.ArgumentParser(prog="qdz.py", description="QADozer mechanical helper")
    p.add_argument("--root", help="workspace root (default: git toplevel or cwd)")
    p.add_argument("--version", action="version", version=f"qdz {VERSION}")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("new-run"); s.add_argument("--objective"); s.add_argument("--id")
    s.add_argument("--scope-from-diff", action="store_true", help="also store a minimal QEP scoped to the changed files")
    s.add_argument("--scope", help="comma-separated extra in-scope refs for the minimal QEP")
    s.add_argument("--skills", help="comma-separated skills to plan (e.g. functional,security)")
    s.add_argument("--depth", default="QUICK", choices=["QUICK", "FOCUSED", "DEEP"])
    s.add_argument("--risk", default="MEDIUM", choices=["LOW", "MEDIUM", "HIGH", "CRITICAL"])
    s.add_argument("--remediation", choices=["REVIEW_ONLY", "SUGGEST_FIXES", "FIX_SELECTED", "SAFE_AUTO_FIX", "FULL_REMEDIATION"],
                   help="only the mode the developer stated")
    s.add_argument("--select", help="finding ids the developer named (FIX_SELECTED)")
    s.add_argument("--base", help="git base ref for the diff")
    s.set_defaults(fn=cmd_new_run)
    s = sub.add_parser("validate"); s.add_argument("kind", choices=sorted(KINDS)); s.add_argument("file")
    s.add_argument("--quiet", action="store_true"); s.set_defaults(fn=cmd_validate)
    s = sub.add_parser("put-qep"); s.add_argument("file"); s.add_argument("--run", required=True); s.set_defaults(fn=cmd_put_qep)
    s = sub.add_parser("put-result"); s.add_argument("file"); s.add_argument("--run", required=True)
    s.add_argument("--allow-unplanned", action="store_true"); s.add_argument("--quiet", action="store_true")
    s.set_defaults(fn=cmd_put_result)
    s = sub.add_parser("schedule"); s.add_argument("--run", default="latest"); s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_schedule)
    s = sub.add_parser("template", help="print a minimal valid result skeleton for a skill (one JSON line + enum notes)")
    s.add_argument("kind", choices=["result"]); s.add_argument("--skill", required=True)
    s.add_argument("--run"); s.add_argument("--assignment"); s.set_defaults(fn=cmd_template)
    s = sub.add_parser("route", help="FAST/STANDARD/FULL suggestion, related tests and matching knowledge (writes nothing)")
    s.add_argument("--base", help="git base ref (default HEAD)"); s.add_argument("--json", action="store_true")
    s.add_argument("--dry-run", action="store_true", help="never initialize an enforced run (report only)")
    s.set_defaults(fn=cmd_route)
    s = sub.add_parser("gate", help="completion gate: is a QADozer PASS allowed? exit 0 only when mandatory stages are complete")
    s.add_argument("--run", default="latest"); s.add_argument("--base"); s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_gate)
    s = sub.add_parser("hook", help="agent lifecycle hook entry points (Claude Code Stop hook; installer)")
    hs = s.add_subparsers(dest="hook_cmd", required=True)
    hs.add_parser("stop", help="read the hook JSON on stdin; block the stop while a risk-enforced run is incomplete")
    m = hs.add_parser("install", help="register the Stop hook in a Claude Code settings file")
    m.add_argument("--settings", required=True); m.add_argument("--qdz", required=True, help="absolute path of the installed qdz.py")
    s.set_defaults(fn=cmd_hook)
    s = sub.add_parser("risk", help="risk assessment: seed from the diff, plan the QEP from risk, reassess changed categories")
    rs = s.add_subparsers(dest="risk_cmd", required=True)
    m = rs.add_parser("seed"); m.add_argument("--base")
    for nm in ("plan", "reassess"):
        m = rs.add_parser(nm); m.add_argument("file"); m.add_argument("--run"); m.add_argument("--objective")
        m.add_argument("--mode", choices=["FAST", "STANDARD", "FULL"], help="path the user selected (risk can only raise it)")
    s.set_defaults(fn=cmd_risk)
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
