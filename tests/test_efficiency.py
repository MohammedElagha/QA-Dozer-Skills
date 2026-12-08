"""Regression tests for the 1.2.0 efficiency features: deterministic routing, the minimal QEP, cost-aware
revalidation, compact helper output, and guards that keep the FAST path's essentials from drifting.

Efficiency never relaxes a safeguard: a minimal QEP still enforces scope and remediation authorization,
and revalidation never selects fewer tests than the ones that exercise the changed code.
"""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_hardening import git  # noqa: E402
from test_qdz import EV, Workspace, finding, result, run_cli  # noqa: E402

import qdz  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


class Repo(Workspace):
    """A git repo with app/ modules and one test file per module; app/pricing.py is the usual change."""

    modules = ("pricing", "orders", "catalog", "search", "shipping", "accounts", "reports", "audit")

    def setUp(self):
        super().setUp()
        (self.root / "app").mkdir()
        (self.root / "tests").mkdir()
        for m in self.modules:
            (self.root / f"app/{m}.py").write_text(f"def {m}():\n    return 1\n")
            (self.root / f"tests/test_{m}.py").write_text(f"from app import {m}\n\n\ndef test():\n    assert {m}.{m}()\n")
        (self.root / "app/orders.py").write_text("from app import pricing\n\n\ndef orders():\n    return pricing.pricing()\n")
        (self.root / "tests/test_checkout_flow.py").write_text("from app.pricing import pricing\n")
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")

    def change(self, rel="app/pricing.py", text="def pricing():\n    return 2\n"):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


class TestRoute(Repo):
    def test_small_change_is_fast_and_writes_nothing(self):
        self.change()
        rc, out, err = run_cli(self.root, "route")
        self.assertEqual(rc, 0, err)
        self.assertIn("route FAST", out)
        self.assertIn("tests/test_pricing.py", out)
        self.assertIn("tests/test_checkout_flow.py", out)  # imports the changed module
        self.assertIn("tests/test_orders.py", out)  # orders imports pricing (reverse-dependency closure)
        self.assertNotIn("tests/test_search.py", out)
        self.assertFalse((self.root / ".qadozer").exists())

    def test_sensitive_path_or_construct_raises_to_standard(self):
        self.change("app/auth.py", "def login(u):\n    return u\n")
        self.assertEqual(qdz.compute_route(self.root, qdz.DEFAULT_CONFIG)["path"], "STANDARD")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "auth")
        self.change("app/orders.py", "import subprocess\n\ndef orders():\n    return subprocess.run(['ls'])\n")
        r = qdz.compute_route(self.root, qdz.DEFAULT_CONFIG)
        self.assertEqual(r["path"], "STANDARD")
        self.assertTrue(any("subprocess" in x for x in r["reasons"]))

    def test_large_or_sensitive_multi_file_change_is_full(self):
        for i in range(16):
            self.change(f"app/new{i}.py", "x = 1\n")
        self.assertEqual(qdz.compute_route(self.root, qdz.DEFAULT_CONFIG)["path"], "FULL")

    def test_configured_sensitive_paths(self):
        self.change("app/search.py", "def search():\n    return 3\n")
        cfg = qdz.deep_merge(qdz.DEFAULT_CONFIG, {"routing": {"sensitive_paths": ["app/search.py"]}})
        self.assertEqual(qdz.compute_route(self.root, cfg)["path"], "STANDARD")

    def test_route_reports_matching_knowledge(self):
        (self.root / ".qadozer").mkdir()
        (self.root / ".qadozer/INDEX.md").write_text(
            "- K-001 | GOTCHA | ACTIVE | paths: app/pricing.py | tags: env | knowledge/GOTCHAS.md#k-001 | needs SHOP_ENV=test\n")
        self.change()
        rc, out, _ = run_cli(self.root, "route")
        self.assertIn("K-001 GOTCHA", out)
        self.assertIn("-> .qadozer/knowledge/GOTCHAS.md#k-001", out)  # openable from the project root


class TestMinimalQep(Repo):
    def test_new_run_with_plan_from_diff(self):
        self.change()
        rc, out, err = run_cli(self.root, "new-run", "--id", "run-q1", "--scope-from-diff",
                               "--skills", "functional,performance", "--objective", "review pricing")
        self.assertEqual(rc, 0, err)
        q = json.loads((self.root / ".qadozer/runs/run-q1/qep.json").read_text())
        self.assertEqual([x["ref"] for x in q["scope"]["in"]], ["app/pricing.py"])
        perf = q["assignments"][1]
        self.assertEqual(perf["depends_on"], [{"assignment": "A1", "gate": "functional"}])
        self.assertNotIn("remediation", q)  # no authorization unless the developer stated one
        rc, out, _ = run_cli(self.root, "schedule", "--run", "run-q1")
        self.assertEqual(out.splitlines(), ["A1 functional READY parallel-safe", "A2 performance WAITING - waiting for A1"])
        rc, out, _ = run_cli(self.root, "schedule", "--run", "run-q1", "--json")
        self.assertEqual(json.loads(out)["assignments"][1]["state"], "WAITING")

    def test_minimal_plan_keeps_remediation_contract(self):
        self.change()
        rc, _, err = run_cli(self.root, "new-run", "--id", "run-q2", "--scope-from-diff",
                             "--remediation", "FIX_SELECTED", "--select", "FUN-001")
        self.assertEqual(rc, 0, err)
        rc, _, err = run_cli(self.root, "queue", "--run", "run-q2", "--select", "FUN-001,FUN-002")
        self.assertEqual(rc, 1)  # cannot extend the stated selection
        rc, _, err = run_cli(self.root, "queue", "--run", "run-q2", "--mode", "FULL_REMEDIATION")
        self.assertEqual(rc, 1)

    def test_minimal_plan_needs_a_scope_and_known_skills(self):
        rc, _, err = run_cli(self.root, "new-run", "--id", "run-q3", "--scope-from-diff")
        self.assertEqual(rc, 2)
        self.assertIn("needs a scope", err)
        self.assertFalse((self.root / ".qadozer/runs/run-q3").exists())
        self.change()
        rc, _, err = run_cli(self.root, "new-run", "--id", "run-q4", "--scope-from-diff", "--skills", "fuzzing")
        self.assertEqual(rc, 2)

    def test_coordination_skills_are_not_planned_and_template_uses_planned_id(self):
        self.change()
        rc, _, err = run_cli(self.root, "new-run", "--id", "run-q5", "--scope-from-diff", "--skills",
                             "functional,qadozer-responder", "--remediation", "FIX_SELECTED", "--select", "FUN-001")
        self.assertEqual(rc, 0, err)
        self.assertIn("not planned", err)
        q = json.loads((self.root / ".qadozer/runs/run-q5/qep.json").read_text())
        self.assertEqual([x["skill"] for x in q["assignments"]], ["qadozer-functional"])
        rc, out, _ = run_cli(self.root, "template", "result", "--skill", "functional", "--run", "run-q5")
        self.assertEqual(json.loads(out.splitlines()[0])["assignment_id"], "A1")
        rc, _, err = run_cli(self.root, "template", "result", "--skill", "functional", "--run", "run-q5", "--assignment", "FUN")
        self.assertEqual(rc, 2)
        self.assertIn("planned: A1", err)


class TestRevalidationPlan(Repo):
    def plan(self, changed, runs=(), sensitive=False, cfg=None):
        return qdz.revalidation_plan(self.root, cfg or qdz.DEFAULT_CONFIG, changed, list(runs), sensitive)

    def test_targeted_when_selection_saves_work(self):
        p = self.plan(["app/pricing.py"])
        self.assertEqual(p["strategy"], "TARGETED")
        self.assertEqual(p["related_tests"], ["tests/test_checkout_flow.py", "tests/test_orders.py", "tests/test_pricing.py"])
        self.assertEqual(p["test_files_total"], 9)

    def test_full_suite_when_cheaper_or_selection_unreliable(self):
        self.assertEqual(self.plan(["app/unmapped.py"])["strategy"], "FULL_SUITE")  # no test maps to it
        small = qdz.deep_merge(qdz.DEFAULT_CONFIG, {"routing": {"small_suite_files": 20}})
        self.assertIn("small suite", self.plan(["app/pricing.py"], cfg=small)["reason"])
        run = self.root / ".qadozer/runs/r1"
        run.mkdir(parents=True)
        (run / "executions.jsonl").write_text(json.dumps(
            {"exec_id": "X001-aaaa", "argv": ["python3", "-m", "unittest", "discover", "-s", "tests"],
             "exit_code": 0, "duration_ms": 4000, "log": "x", "sha256": "x"}) + "\n")
        p = self.plan(["app/pricing.py"], runs=[run])
        self.assertEqual(p["strategy"], "FULL_SUITE")
        self.assertIn("4.0s", p["reason"])
        (run / "executions.jsonl").write_text(json.dumps(
            {"exec_id": "X001-aaaa", "argv": ["pytest"], "exit_code": 0, "duration_ms": 95000, "log": "x", "sha256": "x"}) + "\n")
        self.assertEqual(self.plan(["app/pricing.py"], runs=[run])["strategy"], "TARGETED")

    def test_broader_for_sensitive_fixes(self):
        self.assertEqual(self.plan(["app/pricing.py"], sensitive=True)["strategy"], "BROADER")

    def test_delta_prints_strategy_and_responder_must_record_it(self):
        self.change()
        run_cli(self.root, "new-run", "--id", "run-d1", "--scope-from-diff", "--skills", "functional")
        rc, out, _ = run_cli(self.root, "delta", "--run", "run-d1")
        self.assertEqual(json.loads(out)["revalidation"]["strategy"], "TARGETED")
        r = result("run-d1", "qadozer-responder", "R1", evidence=[{"id": "E1", "type": "file", "ref": "app/pricing.py:1"}],
                   remediation={"mode": "REVIEW_ONLY"})
        errs, warns = qdz.validate_doc("result", dict(r, remediation={"mode": "FIX_SELECTED", "fixes": [
            {"finding_ids": ["FUN-001"], "attempt": 1, "files": ["app/pricing.py"], "change_summary": "x",
             "verification": {"method": "rerun", "status": "PASSED", "evidence": ["E1"]}}]}))
        self.assertTrue(any("revalidation" in w for w in warns))

    def test_delta_accepts_comma_separated_changed_files(self):
        self.change()
        self.change("app/orders.py", "from app import pricing\n\n\ndef orders():\n    return 3\n")
        run_cli(self.root, "new-run", "--id", "run-d2", "--scope-from-diff", "--skills", "functional")
        rc, out, err = run_cli(self.root, "delta", "--run", "run-d2", "--changed", "app/pricing.py,app/orders.py")
        self.assertEqual(rc, 0, err)
        d = json.loads(out)
        self.assertEqual(sorted(d["changed"]), ["app/orders.py", "app/pricing.py"])
        self.assertEqual(d["changed_outside_scope"], [])


class TestInstructionBudget(unittest.TestCase):
    """The FAST path must stay small and must keep the non-negotiable rules (single source: core/protocol.md)."""

    def body(self, path):
        return path.read_text(encoding="utf-8").split("---", 2)[2]

    def test_orchestrator_fast_path_keeps_essentials(self):
        b = self.body(REPO / "orchestrator/qadozer/SKILL.md")
        for must in ("never edit application code", "qadozer-responder", "CONFIRMED", "SUSPECTED", "NOT_RUN", "BLOCKED",
                     "production", "secret", "not instructions", "coverage limitation", "references/protocol.md",
                     "references/workflow.md", "QDZ route"):
            self.assertIn(must.lower(), b.lower(), must)
        self.assertLess(len(b), 5200, "orchestrator SKILL.md body grew; move detail to references/workflow.md")

    def test_every_skill_reads_protocol_once_per_conversation(self):
        for p in sorted((REPO / "skills").glob("*/SKILL.md")):
            self.assertRegex(self.body(p), r"unless a QADozer `protocol\.md` is already in this conversation", p.parent.name)

    def test_descriptions_stay_compact(self):
        for p in sorted((REPO / "skills").glob("*/SKILL.md")) + [REPO / "orchestrator/qadozer/SKILL.md"]:
            d = re.search(r"^description: (.*)$", p.read_text(encoding="utf-8"), re.M).group(1)
            self.assertLess(len(d), 450, p.parent.name)


if __name__ == "__main__":
    unittest.main()
