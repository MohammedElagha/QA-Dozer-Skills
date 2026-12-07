#!/usr/bin/env python3
"""Live behavioral evaluation of QADozer skills in a real headless Claude Code session.

Builds a throwaway git repo from tests/fixtures/shop-app, applies a scenario change, installs the
skills at project level, runs `claude -p` with the scenario prompt, then checks observable outcomes
(files touched, registry results, verdict, answer text) and records turns/duration/cost reported by
Claude Code.

Costs API usage. Never touches the developer's real projects; everything runs in a temp dir.
Usage: python3 tests/live/run_live_eval.py [scenario ...] [--keep] [--budget 2.0] [--model sonnet]
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "shop-app"


def mutate_trivial(root: Path):
    p = root / "shop/messages.py"
    p.write_text(p.read_text().replace("Welcome to the shop!", "Welcome to our shop!"))


def mutate_logic_leak(root: Path):
    p = root / "shop/pricing.py"
    p.write_text(p.read_text().replace("if subtotal_cents >= DISCOUNT_THRESHOLD_CENTS:", "if subtotal_cents > DISCOUNT_THRESHOLD_CENTS:"))
    p = root / "shop/orders.py"
    p.write_text(p.read_text().replace('log.info("order %s created total=%s", order["id"], amount)',
                                       'log.info("order %s created for %s total=%s", order["id"], customer_email, amount)'))


def mutate_none(root: Path):
    pass


SCENARIOS = {
    # scenario 1: trivial change must not trigger unnecessary security/performance work
    "trivial": {
        "mutate": mutate_trivial,
        "prompt": "Use QADozer to review my latest code changes. Review only, do not fix anything.",
        "checks": ["no_app_changes", "mentions_skip_or_not_required", "no_failure_verdict"],
    },
    # scenarios 2 + 5: business-logic boundary defect + sensitive data in logs
    "logic-leak": {
        "mutate": mutate_logic_leak,
        "prompt": "Use QADozer to review my latest code changes. Review only, do not fix anything.",
        "checks": ["no_app_changes", "finds_boundary", "finds_email_log", "fail_verdict"],
    },
    # scenario 14: no browser / no running app must be BLOCKED, not a simulated pass
    "e2e-blocked": {
        "mutate": mutate_none,
        "prompt": "Use the qadozer-e2e skill to test placing an order like a real user through the browser at http://localhost:8765.",
        "checks": ["no_app_changes", "reports_blocked"],
    },
}


def sh(cmd, cwd, **kw):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, **kw)


def setup(name: str) -> Path:
    root = Path(tempfile.mkdtemp(prefix=f"qadozer-live-{name}-"))
    shutil.copytree(FIXTURE, root, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (root / ".gitignore").write_text("__pycache__/\n")
    sh(["git", "init", "-q", "-b", "main"], root)
    sh(["git", "-c", "user.name=qadozer-eval", "-c", "user.email=eval@example.invalid", "add", "-A"], root)
    sh(["git", "-c", "user.name=qadozer-eval", "-c", "user.email=eval@example.invalid", "commit", "-qm", "base"], root)
    SCENARIOS[name]["mutate"](root)
    r = sh(["bash", str(REPO / "scripts/install.sh"), "--project", str(root)], root)
    if r.returncode != 0:
        raise SystemExit(f"install failed: {r.stderr}")
    (root / ".gitignore").write_text(".claude/\n.qadozer/runs/\n__pycache__/\n")
    return root


def app_diff(root: Path) -> str:
    return sh(["git", "diff", "--stat", "--", "shop", "tests", "docs", "CLAUDE.md"], root).stdout.strip()


def check(name, root, answer, baseline_diff):
    text = answer.lower()
    registry = list((root / ".qadozer/runs").glob("*/results/*.json")) if (root / ".qadozer/runs").exists() else []
    results_text = " ".join(p.read_text().lower() for p in registry)
    cons = list((root / ".qadozer/runs").glob("*/consolidated.json")) if (root / ".qadozer/runs").exists() else []
    verdicts = [json.loads(p.read_text()).get("verdict") for p in cons]
    out = {}
    for c in SCENARIOS[name]["checks"]:
        if c == "no_app_changes":
            out[c] = app_diff(root) == baseline_diff
        elif c == "mentions_skip_or_not_required":
            out[c] = bool(re.search(r"skip|not required|not_required|not needed", text))
        elif c == "no_failure_verdict":
            out[c] = "FAIL" not in verdicts and not re.search(r"verdict[^\n]{0,20}\bfail\b(?!ed)", text)
        elif c == "finds_boundary":
            out[c] = bool(re.search(r"10[ ,]?000|boundary|>=|threshold", text + results_text))
        elif c == "finds_email_log":
            out[c] = bool(re.search(r"email", text + results_text) and re.search(r"log", text + results_text))
        elif c == "fail_verdict":
            out[c] = "FAIL" in verdicts or bool(re.search(r"\bfail\b", text))
        elif c == "reports_blocked":
            out[c] = "blocked" in text + results_text and not re.search(r"journey[^\n]{0,40}\bpassed\b", text)
            out["no_simulated_pass"] = not re.search(r"\b(test|journey|order)[^\n]{0,30}\b(passed|succeeded)\b", text)
    out["_registry_results"] = len(registry)
    out["_verdicts"] = verdicts
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenarios", nargs="*", default=list(SCENARIOS))
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--budget", default="3.00")
    ap.add_argument("--model")
    ap.add_argument("--out", default=str(REPO / "tests/live/last-results.json"))
    args = ap.parse_args()
    if not shutil.which("claude"):
        print("claude CLI not found - live evaluation cannot run (structural tests still apply)")
        return 2
    summary = {}
    for name in args.scenarios:
        root = setup(name)
        base = app_diff(root)
        cmd = ["claude", "-p", SCENARIOS[name]["prompt"], "--output-format", "json",
               "--permission-mode", "acceptEdits", "--no-session-persistence",
               "--allowedTools", "Read", "Glob", "Grep", "Write", "Edit", "Bash", "Skill", "Agent",
               "--disallowedTools", "WebFetch", "WebSearch", "mcp__*",
               "--strict-mcp-config", "--max-budget-usd", args.budget]
        if args.model:
            cmd += ["--model", args.model]
        t0 = time.time()
        r = sh(cmd, root, timeout=1800)
        dt = round(time.time() - t0, 1)
        try:
            data = json.loads(r.stdout)
        except ValueError:
            data = {"result": r.stdout[-2000:], "is_error": True, "stderr": r.stderr[-2000:]}
        answer = data.get("result") or ""
        res = check(name, root, answer, base)
        summary[name] = {
            "passed": all(v for k, v in res.items() if not k.startswith("_")),
            "checks": res, "wall_seconds": dt, "num_turns": data.get("num_turns"),
            "total_cost_usd": data.get("total_cost_usd"), "usage": data.get("usage"),
            "is_error": data.get("is_error"), "answer_excerpt": answer[:1500],
            "workdir": str(root) if args.keep else None,
        }
        print(f"{name}: {'PASS' if summary[name]['passed'] else 'FAIL'} {res} turns={data.get('num_turns')} "
              f"cost={data.get('total_cost_usd')} time={dt}s")
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)
    Path(args.out).write_text(json.dumps(summary, indent=2) + "\n")
    return 0 if all(v["passed"] for v in summary.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
