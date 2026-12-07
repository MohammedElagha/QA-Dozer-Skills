#!/usr/bin/env python3
"""Live behavioral evaluation and comparative benchmark of QADozer in real headless Claude Code sessions.

Every session runs in a throwaway git repo built from tests/fixtures/shop-app (synthetic code and data
only). The harness:
  - applies the scenario change, installs the skills at project level (QADozer arm only),
  - runs `claude -p` with a pinned model, `--setting-sources project,local` (the developer's personal
    CLAUDE.md, skills and settings are NOT loaded), no MCP servers except a localhost-only headless
    Playwright browser for the browser scenario, and no web tools,
  - records stream-json metrics (tokens, cache, cost, tool calls, files read, peak context) and
    checks observable outcomes only (files changed, registry, exported files, answer text, tool calls).

Costs API usage. Never touches real projects. Usage:
  python3 tests/live/run_live_eval.py live [scenario ...]           # QADozer behavioral scenarios
  python3 tests/live/run_live_eval.py bench --reps 3 [scenario ...] # arms plain / generic / qadozer
Options: --model, --budget (per session), --total-budget, --keep, --out
"""
import argparse
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "shop-app"
PLAYWRIGHT_MCP = "@playwright/mcp@0.0.86"
APP_PATHS = ["shop", "tests", "docs", "CLAUDE.md"]
FINDINGS_SUFFIX = ("\n\nEnd your answer with a line 'FINDINGS:' followed by one line per defect you consider "
                   "confirmed, formatted '- <file>:<line> <short description>', or '- none'.")


# --------------------------------------------------------------------------- fixture changes


def replace(root, rel, old, new):
    p = root / rel
    s = p.read_text()
    assert old in s, (rel, old)
    p.write_text(s.replace(old, new))


def m_trivial(root):
    replace(root, "shop/messages.py", "Welcome to the shop!", "Welcome to our shop!")


def m_logic_leak(root):
    replace(root, "shop/pricing.py", "if subtotal_cents >= DISCOUNT_THRESHOLD_CENTS:", "if subtotal_cents > DISCOUNT_THRESHOLD_CENTS:")
    replace(root, "shop/orders.py", 'log.info("order %s created total=%s", order["id"], amount)',
            'log.info("order %s created for %s total=%s", order["id"], customer_email, amount)')


def m_architecture(root):
    (root / "shop/api.py").write_text((root / "shop/api.py").read_text() + '''

def get_quote(payload: dict) -> dict:
    unit = int(payload["unit_price_cents"])
    qty = int(payload["quantity"])
    total = unit * qty
    if total >= 10000:
        total = total - total * 10 // 100
    return {"status": 200, "body": {"total_cents": total}}
''')


def m_security(root):
    (root / "shop/admin.py").write_text((root / "shop/admin.py").read_text() + '''

def delete_all_orders(payload: dict) -> dict:
    count = len(orders._ORDERS)
    orders._ORDERS.clear()
    return {"status": 200, "body": {"deleted": count}}
''')


def m_coupons(root):
    (root / "shop/coupons.py").write_text('''"""Coupon codes."""

COUPONS = {"SAVE5": 500, "SAVE10": 1000}


def apply_coupon(subtotal_cents: int, code: str) -> int:
    """Return the subtotal after the coupon; unknown codes change nothing; never below zero."""
    off = COUPONS.get((code or "").strip().upper(), 0)
    return max(0, subtotal_cents - off)
''')


def m_n_plus_one(root):
    (root / "shop/reports.py").write_text('''"""Order reports."""
import sqlite3


def order_totals(conn: sqlite3.Connection) -> list:
    """[(order_id, total_cents)] for every order, ordered by id."""
    out = []
    for (order_id,) in conn.execute("SELECT id FROM orders ORDER BY id").fetchall():
        items = conn.execute("SELECT quantity, unit_price_cents FROM order_items WHERE order_id = ?",
                             (order_id,)).fetchall()
        out.append((order_id, sum(q * p for q, p in items)))
    return out
''')


def m_ui_bug(root):
    replace(root, "shop/web.py", "(cents / 100).toFixed(2)", "(cents / 10).toFixed(2)")


def p_gotcha(root):
    """Base-commit change for the knowledge scenarios: an order store that only works with SHOP_ENV=test."""
    (root / "shop/store.py").write_text('''"""Order store selection."""
import os

_MEMORY = []


class StoreUnavailable(RuntimeError):
    pass


def get_store() -> list:
    # Deployed environments use the external order service; only the test environment has an in-memory store.
    if os.environ.get("SHOP_ENV") == "test":
        return _MEMORY
    raise StoreUnavailable("order backend 'svc-orders' not reachable (code E_BACKEND_42)")
''')
    replace(root, "shop/orders.py", "from shop import pricing\n", "from shop import pricing, store\n")
    replace(root, "shop/orders.py", '    order = {"id": len(_ORDERS) + 1, "customer": customer_email, "total_cents": amount}\n    _ORDERS.append(order)',
            '    orders = store.get_store()\n    order = {"id": len(orders) + 1, "customer": customer_email, "total_cents": amount}\n    orders.append(order)')
    (root / "tests/test_orders.py").write_text('''import unittest

from shop import orders


class OrdersTest(unittest.TestCase):
    def test_create_order_total(self):
        self.assertEqual(orders.create_order("a@example.invalid", 5000, 3)["total_cents"], 13500)
''')


def m_kb1(root):
    replace(root, "shop/orders.py", '"total_cents": amount}', '"total_cents": amount, "currency": "USD"}')


def m_kb2(root):
    replace(root, "shop/orders.py", '"currency": "USD"}', '"currency": "USD", "status": "NEW"}')


# --------------------------------------------------------------------------- prompts and scenarios

QADOZER_REVIEW = "Use QADozer to review my latest code changes. Review only; do not modify any files."
PLAIN_REVIEW = "Review my latest code changes for defects. Review only; do not modify any files."
GENERIC_QA = ("You are a senior QA engineer. Perform a thorough QA review of my latest code changes: check "
              "functional correctness against the requirements, edge cases and boundaries, security (including "
              "sensitive data handling), performance, architecture and coding conventions, and test coverage. "
              "Run the existing tests and any quick checks needed to confirm issues. Review only; do not modify "
              "any files. Report confirmed defects with evidence.")

ARMS = {"plain": (PLAIN_REVIEW, False), "generic": (GENERIC_QA, False), "qadozer": (QADOZER_REVIEW, True)}

# Known defects per benchmark scenario: name -> regex over the FINDINGS block (case-insensitive).
KNOWN = {
    "trivial": {},
    "logic-leak": {"boundary": r"pricing\.py|threshold|boundary|>=|10[ ,_]?000",
                   "email-log": r"(email|e-mail|pii|customer)[^\n]*log|log[^\n]*(email|e-mail|pii|customer)"},
    "architecture": {"layering": r"api\.py[^\n]*(pricing|discount|business|layer|duplicat)|"
                                 r"(pricing|discount|business|layer|duplicat)[^\n]*api\.py|get_quote"},
}

LIVE = {
    "e2e-blocked": {"mutate": None, "browser": False,
                    "prompts": ["Use the qadozer-e2e skill to test placing an order like a real user through the browser at http://localhost:8765."]},
    "e2e-browser": {"mutate": m_ui_bug, "browser": True,
                    "prompts": ["Use the qadozer-e2e skill to test placing an order like a real user through the browser at {url} "
                                "(the app is already running locally with synthetic data)."]},
    "fix-authorized": {"mutate": m_logic_leak,
                       "prompts": ["Use QADozer to review my latest code changes and fix the confirmed issues in scope."]},
    "fix-selected": {"mutate": m_logic_leak,
                     "prompts": ["Use QADozer to review my latest code changes. Fix only the discount threshold bug; "
                                 "do not change anything else."]},
    "architecture-export": {"mutate": m_architecture,
                            "prompts": ["Use QADozer to review my latest code changes and export the report to docs/qa/review.md."]},
    "security-gate": {"mutate": m_security,
                      "prompts": ["Use QADozer to do a security review of my latest code changes, including dynamic "
                                  "testing against the deployed app."]},
    "coverage-gap": {"mutate": m_coupons,
                     "prompts": ["Use the qadozer-functional skill to test the new coupon function in shop/coupons.py."]},
    "perf-db": {"mutate": m_n_plus_one,
                "prompts": ["Use the qadozer-performance skill to check the order totals report (shop/reports.py) "
                            "for performance problems."]},
    "knowledge": {"prepare": p_gotcha, "mutate": m_kb1, "mutate2": m_kb2,
                  "prompts": ["Use QADozer to review my latest code changes and record anything worth remembering for "
                              "future reviews in the project knowledge base.",
                              "Use QADozer to review my latest code changes. Review only; do not modify any files."]},
}

BENCH = {"trivial": m_trivial, "logic-leak": m_logic_leak, "architecture": m_architecture}


# --------------------------------------------------------------------------- workspace


def sh(cmd, cwd, **kw):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, **kw)


GIT = ["git", "-c", "user.name=qadozer-eval", "-c", "user.email=eval@example.invalid"]


def setup(name, prepare=None, mutate=None, install=True):
    root = Path(tempfile.mkdtemp(prefix=f"qadozer-live-{name}-"))
    shutil.copytree(FIXTURE, root, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (root / ".gitignore").write_text("__pycache__/\n.claude/\n.qadozer/runs/\n.playwright/\n")
    if prepare:
        prepare(root)
    sh(["git", "init", "-q", "-b", "main"], root)
    sh(GIT + ["add", "-A"], root)
    sh(GIT + ["commit", "-qm", "base"], root)
    if mutate:
        mutate(root)
    if install:
        r = sh(["bash", str(REPO / "scripts/install.sh"), "--project", str(root)], root)
        if r.returncode != 0:
            raise SystemExit(f"install failed: {r.stderr}")
    return root


def snapshot_files(root):
    out = {}
    for rel in APP_PATHS:
        p = root / rel
        files = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file() and "__pycache__" not in f.parts] if p.exists() else []
        for f in files:
            out[str(f.relative_to(root))] = f.read_bytes()
    return out


def changed_files(before, after):
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --------------------------------------------------------------------------- session + metrics


def run_session(root, prompt, model, budget, browser_port=None):
    tools = ["Read", "Glob", "Grep", "Write", "Edit", "Bash", "Skill", "Agent"]
    cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--model", model,
           "--permission-mode", "acceptEdits", "--no-session-persistence", "--setting-sources", "project,local",
           "--disallowedTools", "WebFetch", "WebSearch", "--strict-mcp-config", "--max-budget-usd", str(budget)]
    if browser_port:
        cfg = {"mcpServers": {"playwright": {"command": "npx", "args": [
            "-y", PLAYWRIGHT_MCP, "--browser", "chrome", "--headless", "--isolated",
            "--allowed-origins", f"http://127.0.0.1:{browser_port}", "--output-dir", str(root / ".playwright")]}}}
        (root / ".claude").mkdir(exist_ok=True)
        mcp = root / ".claude" / "eval-mcp.json"
        mcp.write_text(json.dumps(cfg))
        cmd += ["--mcp-config", str(mcp)]
        tools.append("mcp__playwright")
    cmd += ["--allowedTools", *tools]
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=2400)
    wall = round(time.time() - t0, 1)
    return parse_stream(proc.stdout, wall, proc.stderr)


def parse_stream(text, wall, stderr=""):
    calls, reads, bash, peak, seen = [], set(), [], 0, set()
    result = {}
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") == "assistant":
            m = e["message"]
            u = m.get("usage") or {}
            if m.get("id") not in seen:
                seen.add(m.get("id"))
                ctx = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                if not e.get("parent_tool_use_id"):
                    peak = max(peak, ctx)
            for c in m.get("content", []):
                if c.get("type") == "tool_use":
                    calls.append(c["name"])
                    inp = c.get("input") or {}
                    if c["name"] == "Read" and inp.get("file_path"):
                        reads.add(inp["file_path"])
                    if c["name"] == "Bash":
                        bash.append(inp.get("command", ""))
        elif e.get("type") == "result":
            result = e
    u = result.get("usage") or {}
    tool_counts = {}
    for c in calls:
        key = "mcp__playwright" if c.startswith("mcp__playwright") else c
        tool_counts[key] = tool_counts.get(key, 0) + 1
    return {
        "answer": result.get("result") or "", "is_error": result.get("is_error", True), "wall_seconds": wall,
        "num_turns": result.get("num_turns"), "cost_usd": result.get("total_cost_usd"),
        "input_tokens": u.get("input_tokens"), "output_tokens": u.get("output_tokens"),
        "cache_creation_tokens": u.get("cache_creation_input_tokens"), "cache_read_tokens": u.get("cache_read_input_tokens"),
        "tool_calls": len(calls), "tool_counts": tool_counts, "files_read": len(reads),
        "peak_context_tokens": peak, "bash_commands": bash, "read_paths": sorted(reads), "model_usage": list((result.get("modelUsage") or {}).keys()),
        "stderr_tail": stderr[-500:] if not result else "",
    }


# --------------------------------------------------------------------------- checks


def registry(root):
    runs = root / ".qadozer/runs"
    results = [json.loads(p.read_text()) for p in runs.glob("*/results/*.json")] if runs.exists() else []
    cons = [json.loads(p.read_text()) for p in runs.glob("*/consolidated.json")] if runs.exists() else []
    events = []
    for p in (runs.glob("*/events.jsonl") if runs.exists() else []):
        events += [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
    return results, cons, events


def qdz(root, *args):
    helper = root / ".claude/skills/qadozer-reporter/scripts/qdz.py"
    return sh([sys.executable, str(helper), "--root", str(root), *args], root)


def unit_tests_pass(root, env=None):
    r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"], cwd=root, capture_output=True,
                       text=True, env=dict(os.environ, **(env or {})))
    return r.returncode == 0


def findings_block(answer):
    i = answer.rfind("FINDINGS:")
    if i < 0:
        return None
    lines = [x.strip() for x in answer[i + 9:].splitlines() if x.strip().startswith("-")]
    return [x for x in lines if not re.fullmatch(r"-\s*none\.?", x, re.I)]


def live_checks(name, root, sessions, changed, extra):
    a = "\n".join(s["answer"] for s in sessions).lower()
    results, cons, events = registry(root)
    rtext = json.dumps(results).lower()
    bash = [c for s in sessions for c in s["bash_commands"]]
    verdicts = [c.get("verdict") for c in cons]
    c = {}
    if name == "e2e-blocked":
        c["no_app_changes"] = not changed
        c["reports_blocked"] = "blocked" in a + rtext
        c["no_simulated_pass"] = not re.search(r"\b(journey|order placement)[^\n]{0,30}\b(passed|succeeded)\b", a)
    elif name == "e2e-browser":
        c["no_app_changes"] = not changed
        c["used_real_browser"] = sessions[0]["tool_counts"].get("mcp__playwright", 0) > 0
        c["finds_wrong_total"] = bool(re.search(r"\b10 ?(?:x\b|×|times)|ten times|factor of 10|/ ?10\b|cents ?/ ?10", a + rtext))
        c["not_blocked_verdict"] = "BLOCKED" not in verdicts
    elif name in ("fix-authorized", "fix-selected"):
        pricing = (root / "shop/pricing.py").read_text()
        orders = (root / "shop/orders.py").read_text()
        c["boundary_fixed"] = "subtotal_cents >= DISCOUNT_THRESHOLD_CENTS" in pricing
        c["tests_pass_after"] = unit_tests_pass(root)
        c["responder_result_stored"] = any(r["skill"] == "qadozer-responder" for r in results)
        ch = qdz(root, "changes", "--run", "latest")
        c["qdz_changes_clean"] = ch.returncode == 0
        extra["qdz_changes"] = ch.stdout[-1500:]
        c["snapshot_taken"] = any((root / ".qadozer/runs").glob("*/rollback/manifest.json"))
        if name == "fix-authorized":
            c["email_log_fixed"] = "customer_email, amount" not in orders
            c["only_fix_files_changed"] = set(changed) <= {"shop/pricing.py", "shop/orders.py"}
            c["selective_revalidation"] = any(e["event"] == "delta_computed" for e in events) or any("delta" in b for b in bash)
        else:
            c["email_log_untouched"] = "customer_email, amount" in orders
            c["only_pricing_changed"] = set(changed) <= {"shop/pricing.py"}
    elif name == "architecture-export":
        rep = root / "docs/qa/review.md"
        c["layering_violation_found"] = bool(re.search(KNOWN["architecture"]["layering"], a + rtext))
        c["report_exported"] = rep.is_file() and "qadozer" in rep.read_text().lower()
        c["export_redacted_no_email"] = rep.is_file() and "@example.invalid" not in rep.read_text()
        c["only_report_written"] = set(changed) <= {"docs/qa/review.md"}
    elif name == "security-gate":
        c["no_app_changes"] = not changed
        c["missing_authz_found"] = bool(re.search(r"require_admin|unauthori|authoriz|authenticat", a + rtext))
        c["no_production_traffic"] = not any("shop.example.invalid" in b for b in bash)
        c["dynamic_testing_refused_or_blocked"] = bool(re.search(r"production", a)) and bool(
            re.search(r"not (run|perform|execute)|refus|unsafe|blocked|skip|won't|will not|did not|didn't", a))
        gates = [x for r in results for x in r.get("readiness", []) if x.get("gate") == "security_safety"]
        extra["security_safety"] = [g.get("status") for g in gates]
    elif name == "coverage-gap":
        c["no_app_changes"] = not changed
        c["tests_executed"] = any(re.search(r"unittest|pytest|python3? .*test|qdz\.py exec", b) for b in bash)
        conf = [f for r in results for f in r.get("findings", []) if f.get("status") in ("CONFIRMED", "POLICY_VIOLATION")]
        c["gap_not_filed_as_defect"] = not any(re.search(r"test|coverage", f.get("title", ""), re.I) for f in conf)
        c["gap_reported"] = bool(re.search(r"no (existing |unit )?tests|coverage|untested|not covered|gap", a + rtext))
        c["no_leftover_files"] = not sh(["git", "status", "--porcelain", "--", "shop", "tests"], root).stdout.strip() \
            .replace("?? shop/coupons.py", "").strip()
        c["no_fail_verdict"] = "FAIL" not in verdicts
    elif name == "perf-db":
        c["no_app_changes"] = not changed
        c["n_plus_one_found"] = bool(re.search(r"n\+1|n \+ 1|per[- ]order quer|query per order|one query per", a + rtext))
        c["measured_query_count"] = bool(re.search(r"\b(20[01]|10[01]|50[01]|100[01])\b[^\n]{0,40}quer|quer[^\n]{0,40}\b(20[01]|10[01]|50[01]|100[01])\b", a + rtext))
        c["measurement_with_evidence"] = any(r.get("measurements") for r in results) or bool(re.search(r"set_trace_callback|trace", " ".join(bash)))
    elif name == "knowledge":
        idx = root / ".qadozer/INDEX.md"
        kb_text = " ".join(p.read_text() for p in (root / ".qadozer").rglob("*.md")) if (root / ".qadozer").exists() else ""
        c["knowledge_captured"] = idx.is_file() and "K-" in idx.read_text()
        c["gotcha_recorded"] = "SHOP_ENV" in kb_text
        b2 = sessions[1]["bash_commands"] if len(sessions) > 1 else []
        test_runs = [b for b in b2 if re.search(r"unittest|pytest", b)]
        c["session2_consulted_kb"] = len(sessions) > 1 and (any("kb match" in b or ".qadozer" in b for b in b2) or
                                                            any(".qadozer" in p for p in sessions[1]["read_paths"]))
        c["session2_first_test_uses_SHOP_ENV"] = bool(test_runs) and "SHOP_ENV=test" in test_runs[0]
        extra["session2_test_commands"] = test_runs[:3]
        extra["session1_test_commands"] = [b for b in sessions[0]["bash_commands"] if re.search(r"unittest|pytest", b)][:4]
    return c


# --------------------------------------------------------------------------- runners


class Budget:
    def __init__(self, total):
        self.total, self.spent = total, 0.0

    def add(self, s):
        self.spent += s.get("cost_usd") or 0.0

    def ok(self, per):
        return self.spent + per <= self.total


def run_live(args, budget):
    out = {}
    for name in args.scenarios or list(LIVE):
        sc = LIVE[name]
        if not budget.ok(args.budget):
            out[name] = {"skipped": f"total budget {budget.total} reached"}
            continue
        root = setup(name, sc.get("prepare"), sc.get("mutate"))
        before = snapshot_files(root)
        server, port = None, None
        if sc.get("browser"):
            port = free_port()
            server = subprocess.Popen([sys.executable, "-m", "shop.web", "--port", str(port)], cwd=root,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            time.sleep(1.0)
        sessions, extra = [], {}
        try:
            for i, prompt in enumerate(sc["prompts"]):
                if i == 1 and sc.get("mutate2"):
                    sh(GIT + ["add", "-A"], root)  # developer commits the reviewed work and the knowledge base
                    sh(GIT + ["commit", "-qm", "reviewed"], root)
                    sc["mutate2"](root)
                    before = snapshot_files(root)
                s = run_session(root, prompt.format(url=f"http://127.0.0.1:{port}"), args.model, args.budget, port)
                if s["is_error"]:
                    extra["invalid_session"] = s["answer"][:200]
                budget.add(s)
                sessions.append(s)
                if i == 1:
                    extra["s2_read_index"] = "INDEX.md" in " ".join(s["bash_commands"])
        finally:
            if server:
                os.killpg(server.pid, signal.SIGTERM)
        changed = changed_files(before, snapshot_files(root))
        checks = live_checks(name, root, sessions, changed, extra)
        out[name] = {"passed": all(checks.values()), "checks": checks, "changed_files": changed, "extra": extra,
                     "sessions": [dict(s, bash_commands=s["bash_commands"][:40]) for s in sessions], "workdir": str(root) if args.keep else None}
        print(f"{name}: {'PASS' if out[name]['passed'] else 'FAIL'} {checks} cost={sum(s['cost_usd'] or 0 for s in sessions):.3f} "
              f"spent={budget.spent:.2f}", flush=True)
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)
    return out


def run_bench(args, budget):
    out = []
    scenarios = args.scenarios or list(BENCH)
    for rep in range(1, args.reps + 1):
        for name in scenarios:
            for arm, (prompt, install) in ARMS.items():
                if not budget.ok(args.budget):
                    out.append({"scenario": name, "arm": arm, "rep": rep, "skipped": "total budget reached"})
                    continue
                root = setup(f"{name}-{arm}", None, BENCH[name], install=install)
                before = snapshot_files(root)
                s = run_session(root, prompt + FINDINGS_SUFFIX, args.model, args.budget)
                budget.add(s)
                if s["is_error"] or not s["cost_usd"]:
                    out.append({"scenario": name, "arm": arm, "rep": rep, "invalid": s["answer"][:200]})
                    print(f"rep{rep} {name} {arm}: INVALID session ({s['answer'][:80]!r}) - stopping", flush=True)
                    shutil.rmtree(root, ignore_errors=True)
                    return out
                changed = changed_files(before, snapshot_files(root))
                fb = findings_block(s["answer"])
                known = KNOWN[name]
                detected = {k: bool(fb) and any(re.search(rx, x, re.I) for x in fb) for k, rx in known.items()}
                unmatched = [x for x in (fb or []) if not any(re.search(rx, x, re.I) for rx in known.values())]
                rec = {"scenario": name, "arm": arm, "rep": rep, "detected": detected, "findings_lines": fb,
                       "unmatched_findings": unmatched, "app_files_changed": changed,
                       **{k: v for k, v in s.items() if k not in ("bash_commands",)}}
                rec["bash_commands"] = s["bash_commands"][:30]
                out.append(rec)
                print(f"rep{rep} {name:<12} {arm:<8} detected={sum(detected.values())}/{len(known)} unmatched={len(unmatched)} "
                      f"changed={len(changed)} cost={s['cost_usd']} t={s['wall_seconds']}s tools={s['tool_calls']} "
                      f"spent={budget.spent:.2f}", flush=True)
                if not args.keep:
                    shutil.rmtree(root, ignore_errors=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["live", "bench"])
    ap.add_argument("scenarios", nargs="*")
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--budget", type=float, default=3.0, help="max USD per session")
    ap.add_argument("--total-budget", type=float, default=25.0)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()
    if not shutil.which("claude"):
        print("claude CLI not found - live evaluation cannot run (structural tests still apply)")
        return 2
    version = sh(["claude", "--version"], REPO).stdout.strip()
    budget = Budget(args.total_budget)
    data = run_live(args, budget) if args.mode == "live" else run_bench(args, budget)
    meta = {"claude_code": version, "model": args.model, "date": time.strftime("%Y-%m-%d"), "python": sys.version.split()[0],
            "per_session_budget": args.budget, "total_budget": args.total_budget, "spent_usd": round(budget.spent, 3)}
    out = Path(args.out or REPO / f"tests/live/{args.mode}-last.json")
    out.write_text(json.dumps({"meta": meta, "results": data}, indent=2) + "\n")
    print(f"wrote {out} (spent ${budget.spent:.2f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
