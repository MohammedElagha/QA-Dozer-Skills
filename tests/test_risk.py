"""Tests for the risk assessment stage: classification, escalation, risk-driven QEP generation, gates,
incremental reassessment and backward compatibility.  Run: python3 -m unittest discover -s tests -v"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "core"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import qdz  # noqa: E402
from test_qdz import run_cli  # noqa: E402

CFG = copy.deepcopy(qdz.DEFAULT_CONFIG)


def cat(level, state="OBSERVED", **kw):
    return dict({"level": level, "evidence_state": state, "refs": ["app/x.py"]}, **kw)


def assessment(**levels):
    cats = {n: cat("LOW") for n in qdz.RISK_CATEGORIES}
    for n, v in levels.items():
        cats[n] = v if isinstance(v, dict) else cat(v)
    return {"schema_version": "1.0", "categories": cats, "affected": {"files": ["app/x.py"], "features": [], "dependencies": []}}


def plan_of(a, selected=None, cfg=CFG):
    q = {"schema_version": "1.0", "run_id": "t-1", "objective": "test plan", "scope": {"type": "CHANGE", "in": [{"ref": "app/x.py"}]},
         "assignments": []}
    p = qdz.build_risk_plan(a, cfg, selected)
    qdz.merge_plan(q, p)
    return p, q


def runs(q):
    return {(x["skill"].replace("qadozer-", ""), x.get("mode")): x for x in q["assignments"] if x["action"] == "RUN"}


class Classification(unittest.TestCase):
    def test_overall_is_max_never_averaged(self):
        a = assessment(security="CRITICAL")  # nine other categories LOW
        self.assertEqual(qdz.build_risk_plan(a, CFG)["overall"], "CRITICAL")

    def test_factors_raise_but_never_lower_declared_level(self):
        self.assertEqual(qdz.derive_level({"level": "LOW", "factors": {"impact": "HIGH", "reversibility": "IRREVERSIBLE"}}), "CRITICAL")
        self.assertEqual(qdz.derive_level({"level": "HIGH", "factors": {"impact": "LOW", "likelihood": "LOW"}}), "HIGH")
        self.assertEqual(qdz.derive_level({"level": "LOW", "factors": {"impact": "MEDIUM", "likelihood": "LOW"}}), "LOW")

    def test_missing_evidence_raises_and_lowers_confidence(self):
        a = assessment()
        a["categories"]["security"] = cat("LOW", "MISSING")
        a["categories"]["data"] = cat("LOW", "MISSING")
        p = qdz.build_risk_plan(a, CFG)
        self.assertEqual(p["eff"]["security"]["level"], "MEDIUM")
        self.assertEqual(p["overall"], "MEDIUM")
        self.assertIn(p["confidence"], ("MEDIUM", "LOW"))
        self.assertNotEqual(p["confidence"], "HIGH")

    def test_omitted_category_is_unknown_not_safe(self):
        a = assessment()
        del a["categories"]["security"]
        self.assertEqual(qdz.build_risk_plan(a, CFG)["eff"]["security"]["level"], "MEDIUM")

    def test_project_sensitive_paths_and_rules_only_raise(self):
        cfg = copy.deepcopy(CFG)
        cfg["risk"] = {"sensitive_paths": {"security": ["app/**"]}, "rules": [
            {"category": "data", "level": "CRITICAL", "paths": ["app/x.py"], "reason": "ledger"}], "unknown_floor": "MEDIUM"}
        p = qdz.build_risk_plan(assessment(security="CRITICAL"), cfg)
        self.assertEqual(p["eff"]["security"]["level"], "CRITICAL")  # a rule never lowers
        self.assertEqual(p["eff"]["data"]["level"], "CRITICAL")
        self.assertIn("ledger", p["eff"]["data"]["triggers"])


class Planning(unittest.TestCase):
    def test_low_risk_triggers_no_checks(self):
        p, q = plan_of(assessment())
        self.assertEqual((p["overall"], p["path"]), ("LOW", "FAST"))
        self.assertEqual(runs(q), {})
        self.assertTrue(all(x["action"] == "SKIP" and x["reason"] for x in q["assignments"]))
        self.assertEqual(qdz.validate_doc("qep", q)[0], [])

    def test_high_data_risk_is_category_specific(self):
        p, q = plan_of(assessment(data="HIGH"))
        r = runs(q)
        self.assertEqual(r[("functional", None)]["depth"], "FOCUSED")
        self.assertIn(("security", "STATIC"), r)
        self.assertNotIn(("e2e", None), r)
        self.assertNotIn(("performance", "STATIC"), r)
        self.assertTrue(any(x["skill"] == "qadozer-e2e" and x["action"] == "SKIP" for x in q["assignments"]))
        self.assertEqual(p["path"], "FULL")

    def test_depth_follows_category_level(self):
        _, q = plan_of(assessment(business_logic="MEDIUM"))
        self.assertEqual(runs(q)[("functional", None)]["depth"], "QUICK")
        self.assertEqual(len(runs(q)), 1)

    def test_e2e_only_when_ui_touched(self):
        a = assessment(regression="HIGH")
        self.assertNotIn(("e2e", None), runs(plan_of(a)[1]))
        a["ui_touched"] = True
        r = runs(plan_of(a)[1])
        self.assertIn(("e2e", None), r)
        self.assertFalse(r[("e2e", None)]["parallel_safe"])
        self.assertEqual(r[("e2e", None)]["depends_on"][0]["gate"], "functional")

    def test_order_and_parallelism(self):
        a = assessment(security="CRITICAL")
        p, q = plan_of(a)
        r = runs(q)
        dyn = r[("security", "DYNAMIC")]
        self.assertEqual({d["gate"] for d in dyn["depends_on"]}, {"security_safety", "functional"})
        waves = qdz._waves(q["assignments"])
        self.assertGreater(len(waves), 1)
        self.assertGreater(len(waves[0]["parallel"]), 1)
        self.assertNotIn(dyn["id"], waves[0]["run"])


class Escalation(unittest.TestCase):
    def test_user_fast_mode_is_escalated_and_reported(self):
        p, q = plan_of(assessment(security="HIGH"), selected="FAST")
        self.assertEqual(p["path"], "FULL")
        self.assertTrue(any("FAST raised to FULL" in e for e in p["escalations"]))
        self.assertEqual(q["risk"]["selected_path"], "FAST")
        self.assertEqual(q["risk"]["path"], "FULL")
        self.assertIn(("security", "STATIC"), runs(q))

    def test_user_can_raise_but_assignments_follow_risk(self):
        p, q = plan_of(assessment(), selected="FULL")
        self.assertEqual(p["path"], "FULL")
        self.assertEqual(runs(q), {})

    def test_disabled_required_skill_is_reported(self):
        cfg = copy.deepcopy(CFG)
        cfg["enabled_skills"] = [s for s in cfg["enabled_skills"] if s != "qadozer-security"]
        p, _ = plan_of(assessment(security="HIGH"), cfg=cfg)
        self.assertTrue(any("qadozer-security is disabled" in c for c in p["conflicts"]))

    def test_disabled_gate_skill_blocks_before_execution(self):
        cfg = copy.deepcopy(CFG)
        cfg["enabled_skills"] = [x for x in cfg["enabled_skills"] if x != "qadozer-security"]
        _, q = plan_of(assessment(security="HIGH"), cfg=cfg)
        sched = qdz.compute_schedule(q, [])
        self.assertTrue(any(s["state"] == "BLOCKED" and s["skill"] == "qadozer-security" for s in sched))
        self.assertEqual(qdz.compute_verdict(sched, [], [], [], q, "MEDIUM")[0], "BLOCKED")

    def test_gates_cannot_be_removed_or_downgraded(self):
        _, q = plan_of(assessment(security="CRITICAL", data="HIGH"))
        self.assertTrue(q["risk"]["gates"])
        self.assertEqual(qdz.validate_doc("qep", q)[0], [])
        gate = q["risk"]["gates"][0]
        for tamper in ("skip", "downgrade"):
            t = copy.deepcopy(q)
            a = next(x for x in t["assignments"] if x["id"] == gate["assignment"])
            if tamper == "skip":
                a["action"], a["depth"] = "SKIP", "SKIP"
            else:
                a["depth"] = "QUICK"
            errs, _ = qdz.validate_doc("qep", t)
            self.assertTrue(any("mandatory risk gate" in e for e in errs), tamper)

    def test_unexecuted_gate_blocks_pass_verdict(self):
        _, q = plan_of(assessment(security="HIGH"))
        sched = qdz.compute_schedule(q, [])
        for s in sched:
            if s["action"] == "RUN":
                s["state"] = "READY"
        done = [dict(s, state="DONE") for s in sched if s["skill"] == "qadozer-functional" and s["action"] == "RUN"]
        pending = [s for s in sched if s["skill"] == "qadozer-security" and s["action"] == "RUN"]
        v, _ = qdz.compute_verdict(done + pending, [], [], [], q, "MEDIUM")
        self.assertNotEqual(v, "PASS")


class Reassessment(unittest.TestCase):
    def test_incremental_update_keeps_existing_and_adds_only_new(self):
        a = assessment(business_logic="MEDIUM")
        _, q = plan_of(a)
        fid = runs(q)[("functional", None)]["id"]
        a2 = copy.deepcopy(a)
        a2["categories"]["security"] = cat("CRITICAL")
        p2 = qdz.build_risk_plan(a2, CFG)
        ch = qdz.merge_plan(q, p2)
        self.assertIn(fid, ch["invalidated"])  # functional deepened: must rerun
        self.assertTrue(set(ch["added"]) >= {runs(q)[("security", "STATIC")]["id"]})
        self.assertEqual(len([x for x in q["assignments"] if x["skill"] == "qadozer-functional" and x["action"] == "RUN"]), 1)
        ch2 = qdz.merge_plan(q, p2)  # idempotent: nothing new, nothing invalidated
        self.assertEqual((ch2["added"], ch2["invalidated"]), ([], []))

    def test_reassessment_never_downgrades_planned_checks(self):
        _, q = plan_of(assessment(security="HIGH"))
        before = runs(q)[("security", "STATIC")]["depth"]
        qdz.merge_plan(q, qdz.build_risk_plan(assessment(), CFG))
        self.assertEqual(runs(q)[("security", "STATIC")]["depth"], before)
        self.assertTrue(q["risk"]["gates"])


class CliAndCompat(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        sh = lambda *c: subprocess.run(c, cwd=self.root, check=True, capture_output=True)  # noqa: E731
        sh("git", "init", "-q")
        sh("git", "config", "user.email", "t@t")
        sh("git", "config", "user.name", "t")
        (self.root / "README.md").write_text("hi\n")
        (self.root / "app").mkdir()
        (self.root / "app/util.py").write_text("x = 1\n")
        sh("git", "add", "-A")
        sh("git", "commit", "-qm", "init")

    def tearDown(self):
        self.tmp.cleanup()

    def test_seed_docs_only_is_low_and_code_with_sensitive_constructs_is_not(self):
        (self.root / "README.md").write_text("hello\n")
        rc, out, _ = run_cli(self.root, "risk", "seed")
        seed = json.loads(out)
        self.assertEqual(rc, 0)
        self.assertTrue(all(c["level"] == "LOW" for c in seed["categories"].values()))
        self.assertEqual(qdz.build_risk_plan(seed, CFG)["path"], "FAST")
        (self.root / "app/auth.py").write_text("def login(password):\n    return token\n")
        seed = json.loads(run_cli(self.root, "risk", "seed")[1])
        self.assertEqual(seed["categories"]["security"]["level"], "HIGH")
        self.assertEqual(qdz.validate_doc("risk", seed)[0], [])

    def test_destructive_migration_seeds_critical_data_risk(self):
        (self.root / "app/migration_002.sql").write_text("ALTER TABLE t DROP COLUMN c;\n")
        seed = json.loads(run_cli(self.root, "risk", "seed")[1])
        self.assertEqual(seed["categories"]["data"]["level"], "CRITICAL")

    def test_plan_then_reassess_through_a_run(self):
        (self.root / "app/auth.py").write_text("def login(password):\n    return 1\n")
        seed = self.root.parent / (self.root.name + "-seed.json")
        seed.write_text(run_cli(self.root, "risk", "seed")[1])
        rid = json.loads(run_cli(self.root, "new-run", "--objective", "risk run")[1])["run_id"]
        rc, out, err = run_cli(self.root, "risk", "plan", str(seed), "--run", rid, "--mode", "FAST")
        self.assertEqual(rc, 0, err)
        rep = json.loads(out)
        self.assertEqual(rep["path"], "FULL")
        self.assertTrue(rep["escalations"])
        run_dir = next((self.root / ".qadozer/runs").iterdir())
        self.assertTrue((run_dir / "qep.json").is_file() and (run_dir / "risk.json").is_file())
        self.assertEqual(qdz.validate_doc("qep", json.loads((run_dir / "qep.json").read_text()))[0], [])
        upd = self.root.parent / (self.root.name + "-upd.json")
        upd.write_text(json.dumps({"schema_version": "1.0", "categories": {"data": cat("CRITICAL", triggers=["new migration found"])}}))
        rc, out, err = run_cli(self.root, "risk", "reassess", str(upd), "--run", rid)
        self.assertEqual(rc, 0, err)
        rep = json.loads(out)
        self.assertEqual(rep["plan_changes"]["categories_changed"], ["data"])
        self.assertEqual(rep["overall"], "CRITICAL")
        self.assertEqual(len(list(run_dir.glob("qep.r*.json"))), 1)  # revision 1 archived by the reassessment (now revision 2)

    def test_backward_compat_minimal_qep_and_config_defaults(self):
        (self.root / "app/util.py").write_text("x = 2\n")
        rc, out, err = run_cli(self.root, "new-run", "--scope-from-diff", "--skills", "functional")
        self.assertEqual(rc, 0, err)
        qep = json.loads(next((self.root / ".qadozer/runs").iterdir()).joinpath("qep.json").read_text())
        self.assertNotIn("gates", qep.get("risk", {}))
        self.assertEqual(qdz.validate_doc("qep", qep)[0], [])
        for ex in ("config.minimal.json", "config.advanced.json"):
            self.assertEqual(qdz.validate_doc("config", json.loads((REPO / "examples" / ex).read_text()))[0], [], ex)
        cfg = {"risk": {"sensitive_paths": {"data": ["db/**"]}, "unknown_floor": "HIGH",
                        "rules": [{"category": "security", "level": "CRITICAL", "paths": ["pay/**"], "pattern": "charge\\("}]}}
        self.assertEqual(qdz.validate_doc("config", cfg)[0], [])
        cfg["risk"]["rules"][0]["category"] = "bogus"
        self.assertTrue(qdz.validate_doc("config", cfg)[0])
        rc, _, _ = run_cli(self.root, "new-run", "--scope-from-diff", "--skills", "risk-assessment,functional")
        self.assertEqual(rc, 0)  # the risk skill is never planned as an assignment

    def test_route_path_unchanged_but_prints_risk_seed(self):
        (self.root / "app/thing.py").write_text("x = 2\n")
        rc, out, _ = run_cli(self.root, "route", "--json")
        r = json.loads(out)
        self.assertEqual((rc, r["path"]), (0, "FAST"))
        self.assertEqual(r["risk"]["overall"], "MEDIUM")  # no related tests: uncertainty, not a path change
        self.assertIn("risk seed:", run_cli(self.root, "route")[1])

    def test_example_qep_still_valid(self):
        q = json.loads((REPO / "examples/coupon-review/qep.json").read_text())
        self.assertEqual(qdz.validate_doc("qep", q)[0], [])


if __name__ == "__main__":
    unittest.main()
