#!/usr/bin/env python3
"""Attribute context growth in a saved stream-json transcript (run_live_eval.py --trace) to its causes.

For each main-thread model request: context size (input + cache read + cache creation), growth since the
previous request, and the tool calls whose results caused it, with result size in characters.
Usage: python3 tests/live/attribute.py <trace.jsonl> [...]
"""
import json
import sys


def attribute(path):
    reqs, pending, results, seen = [], {}, {}, set()
    for line in open(path, encoding="utf-8"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("parent_tool_use_id"):
            continue
        if e.get("type") == "assistant":
            m = e["message"]
            u = m.get("usage") or {}
            if m.get("id") not in seen:
                seen.add(m["id"])
                reqs.append({"ctx": u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                             + u.get("cache_creation_input_tokens", 0),
                             "create": u.get("cache_creation_input_tokens", 0), "calls": []})
            for c in m.get("content", []):
                if c.get("type") == "tool_use":
                    inp = c.get("input") or {}
                    what = inp.get("command") or inp.get("file_path") or inp.get("skill") or inp.get("pattern") or ""
                    reqs[-1]["calls"].append(c["id"])
                    pending[c["id"]] = f"{c['name']}: {str(what)[:90]}"
        elif e.get("type") == "user":
            for c in (e.get("message") or {}).get("content", []) if isinstance((e.get("message") or {}).get("content"), list) else []:
                if c.get("type") == "tool_result":
                    body = c.get("content")
                    n = len(body) if isinstance(body, str) else sum(len(x.get("text", "")) for x in body or [])
                    results[c["tool_use_id"]] = results.get(c["tool_use_id"], 0) + n
            # Skill bodies arrive as extra user text blocks after the tool_result
            msg = (e.get("message") or {}).get("content")
            if isinstance(msg, list):
                extra = sum(len(x.get("text", "")) for x in msg if x.get("type") == "text")
                if extra and pending:
                    last = list(pending)[-1]
                    results[last] = results.get(last, 0) + extra
    print(f"== {path}")
    prev = None
    for i, r in enumerate(reqs):
        grow = "" if prev is None else f"+{r['ctx'] - prev}"
        print(f"req {i + 1:>2} ctx={r['ctx']:>6} {grow:>7} cache_create={r['create']:>6}")
        for cid in r["calls"]:
            print(f"        -> {pending[cid]:<100} result {results.get(cid, 0):>6} chars")
        prev = r["ctx"]


if __name__ == "__main__":
    for p in sys.argv[1:]:
        attribute(p)
