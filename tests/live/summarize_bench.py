#!/usr/bin/env python3
"""Summarize benchmark results (run_live_eval.py bench) into Markdown tables of medians per scenario and arm.

Usage: python3 tests/live/summarize_bench.py results.json [more.json ...] [--lines]
  --lines   also print every reported FINDINGS line that matched no known defect (for manual adjudication)
"""
import json
import statistics
import sys
from collections import defaultdict

ARMS = ["plain", "generic", "qadozer-1.1.0", "qadozer"]


def load(paths):
    out = []
    for p in paths:
        out += [r for r in json.load(open(p))["results"] if "cost_usd" in r]
    return out


def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def fmt(x, nd=0):
    if x is None:
        return "-"
    return f"{x:,.{nd}f}" if isinstance(x, (int, float)) else str(x)


def main(argv):
    lines = "--lines" in argv
    rows = load([a for a in argv if not a.startswith("--")])
    cells = defaultdict(list)
    for r in rows:
        cells[(r["scenario"], r["arm"])].append(r)
    scen = list(dict.fromkeys(r["scenario"] for r in rows))
    print("| Scenario | Arm | n | Defects found | Unmatched lines | Unauthorized changes | Checks passed | Cost USD | Wall s | "
          "Output tok | Cache create | Cache read | Peak ctx | Turns | Tool calls | Files accessed | Tests run | Full-suite runs | Subagents |")
    print("|" + "---|" * 19)
    totals = defaultdict(lambda: defaultdict(float))
    for s in scen:
        for a in ARMS:
            rs = cells.get((s, a))
            if not rs:
                continue
            k = len(rs[0]["detected"])
            found = sum(sum(r["detected"].values()) for r in rs)
            checks = [all(r["checks"].values()) for r in rs if r.get("checks")]
            print(f"| {s} | {a} | {len(rs)} | {found}/{k * len(rs)} | {sum(len(r['unmatched_findings']) for r in rs)} | "
                  f"{sum(len(r.get('unauthorized_changes') or []) for r in rs)} | "
                  f"{(str(sum(checks)) + '/' + str(len(checks))) if checks else '-'} | "
                  f"{fmt(med([r['cost_usd'] for r in rs]), 3)} | {fmt(med([r['wall_seconds'] for r in rs]), 1)} | "
                  f"{fmt(med([r['output_tokens'] for r in rs]))} | {fmt(med([r['cache_creation_tokens'] for r in rs]))} | "
                  f"{fmt(med([r['cache_read_tokens'] for r in rs]))} | {fmt(med([r['peak_context_tokens'] for r in rs]))} | "
                  f"{fmt(med([r['num_turns'] for r in rs]))} | {fmt(med([r['tool_calls'] for r in rs]))} | "
                  f"{fmt(med([len(r['files_accessed']) for r in rs]))} | {fmt(med([r['tests_executed'] for r in rs]))} | "
                  f"{fmt(med([r['full_suite_runs'] for r in rs]))} | {fmt(med([r['subagents']['agents'] for r in rs]))} |")
            for r in rs:
                t = totals[a]
                t["cost"] += r["cost_usd"]
                t["wall"] += r["wall_seconds"]
                t["n"] += 1
                t["found"] += sum(r["detected"].values())
                t["known"] += len(r["detected"])
    print("\n| Arm | Sessions | Total cost USD | Mean cost USD | Mean wall s | Defects found |")
    print("|---|---|---|---|---|---|")
    for a in ARMS:
        t = totals.get(a)
        if t:
            print(f"| {a} | {int(t['n'])} | {t['cost']:.2f} | {t['cost'] / t['n']:.3f} | {t['wall'] / t['n']:.1f} | "
                  f"{int(t['found'])}/{int(t['known'])} |")
    extra = [r for r in rows if r["scenario"] in ("gate-perf", "memory", "large-reval", "remediate")]
    if extra:
        print("\n| Scenario | Arm | Rep | Benchmark ran | S2 first test env | Revalidation (QADozer) | Tests run | Full-suite runs | Checks |")
        print("|---|---|---|---|---|---|---|---|---|")
        for r in sorted(extra, key=lambda r: (r["scenario"], ARMS.index(r["arm"]), r["rep"])):
            rv = (r.get("qadozer") or {}).get("revalidation") or []
            print(f"| {r['scenario']} | {r['arm']} | {r['rep']} | {r.get('benchmark_executed', '-')} | "
                  f"{r.get('s2_first_test_uses_env', '-')} | {', '.join(x.get('strategy', '?') for x in rv) or '-'} | "
                  f"{r['tests_executed']} | {r['full_suite_runs']} | {r.get('checks', '-')} |")
    if lines:
        print("\nUnmatched FINDINGS lines (adjudicate manually):")
        for r in rows:
            for x in r["unmatched_findings"]:
                print(f"- [{r['scenario']} / {r['arm']} / rep {r['rep']}] {x}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
