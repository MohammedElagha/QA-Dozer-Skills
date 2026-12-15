"""Deterministic enforcement (1.3.2): the engine, not the prompt, decides whether the FULL workflow was followed.
route -> effective path + auto-initialized run; gate / consolidate -> no PASS without risk assessment, QEP, gates,
current revision; Stop hook -> blocks premature completion; seed precision -> generic paths are not enough."""
import copy
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_efficiency import Repo  # noqa: E402
from test_hardening import git  # noqa: E402
from test_qdz import result, run_cli  # noqa: E402

import qdz  # noqa: E402

DATA_WRITE = ('def decrement(conn, pid, qty):\n    conn.execute("UPDATE stock SET q = q - ? WHERE id = ?", (qty, pid))\n'
              "    conn.commit()\n")


class Enforced(Repo):
    def risky(self):
        self.change("app/db.py", DATA_WRITE)

    def route(self, *extra):
        rc, out, err = run_cli(self.root, "route", "--json", *extra)
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    def run_dir(self, r):
        return self.root / ".qadozer/runs" / r["enforcement"]["run_id"]

    def assessed(self, r):
        """What the risk-assessment skill would store: the seed, marked as an assessment."""
        d = self.run_dir(r)
        a = json.loads((d / "risk.json").read_text())
        a["source"] = "assessment"
        p = self.write("assess.json", a)
        rc, _, err = run_cli(self.root, "risk", "plan", str(p), "--run", d.name)
        self.assertEqual(rc, 0, err)
        return d

    def finish(self, d, skip=()):
        q = json.loads((d / "qep.json").read_text())
        for x in q["assignments"]:
            if x["action"] != "RUN" or x["id"] in skip:
                continue
            kw = {"depth": x["depth"], "tests": [], "findings": []}
            if x["skill"] == "qadozer-security":
                kw["readiness"] = [{"gate": "security_safety", "status": "SAFE"}]
            if x["skill"] == "qadozer-functional":
                kw["readiness"] = [{"gate": "functional", "status": "PASSED"}]
            p = self.write(f"res-{x['id']}.json", result(d.name, x["skill"], x["id"], **kw))
            rc, _, err = run_cli(self.root, "put-result", str(p), "--run", d.name, "--quiet")
            self.assertEqual(rc, 0, err)

    def gate(self):
        rc, out, _ = run_cli(self.root, "gate", "--json")
        return rc, json.loads(out)


class MandatoryPath(Enforced):
    def test_tiny_risky_diff_is_enforced_full_and_run_is_initialized(self):
        self.risky()
        r = self.route()
        self.assertEqual((r["requested_path"], r["effective_path"], r["path"], r["enforced"]), ("FAST", "FULL", "FULL", True))
        d = self.run_dir(r)
        for f in ("risk.json", "qep.json", "enforcement.json"):
            self.assertTrue((d / f).is_file(), f)
        q = json.loads((d / "qep.json").read_text())
        self.assertTrue(q["risk"]["gates"], "mandatory data gates are planned from the seed")
        self.assertEqual(json.loads((d / "risk.json").read_text())["source"], "seed")
        self.assertEqual(self.route()["enforcement"]["run_id"], d.name)  # idempotent: reused, not duplicated

    def test_dry_run_writes_nothing(self):
        self.risky()
        r = self.route("--dry-run")
        self.assertTrue(r["enforced"])
        self.assertFalse((self.root / ".qadozer").exists())

    def test_low_risk_stays_inline_and_unenforced(self):
        self.change("app/search.py", "def search():\n    return 3\n")
        r = self.route()
        self.assertEqual((r["effective_path"], r["enforced"]), ("FAST", False))
        self.assertFalse((self.root / ".qadozer").exists())
        self.assertEqual(self.gate()[1]["gate"], "NOT_REQUIRED")
        self.assertEqual(run_cli(self.root, "gate")[0], 0)

    def test_medium_risk_is_advisory_only(self):
        (self.root / "app/thing.py").write_text("x = 2\n")  # no related tests: MEDIUM uncertainty
        r = self.route()
        self.assertEqual((r["risk"]["overall"], r["enforced"], r["path"]), ("MEDIUM", False, "FAST"))


class CompletionGate(Enforced):
    def test_no_run_at_all_is_incomplete_not_pass(self):
        self.risky()
        rc, st = self.gate()
        self.assertEqual((rc, st["gate"]), (3, "INCOMPLETE"))
        self.assertIn("mandatory", st["problems"][0])

    def test_missing_risk_assessment(self):
        self.risky()
        d = self.run_dir(self.route())
        self.finish(d)  # every planned check ran, but nobody assessed the risk
        rc, st = self.gate()
        self.assertEqual((rc, st["gate"]), (3, "INCOMPLETE"))
        self.assertTrue(any("risk assessment not performed" in p for p in st["problems"]))
        c = qdz.consolidate_run(d, qdz.load_config(self.root), root=self.root, write=False)
        self.assertEqual(c["verdict"], "INCOMPLETE")  # green checks cannot produce a PASS

    def test_missing_qep(self):
        self.risky()
        d = self.run_dir(self.route())
        (d / "qep.json").unlink()
        st = self.gate()[1]
        self.assertEqual(st["gate"], "INCOMPLETE")
        self.assertTrue(any("QEP" in p for p in st["problems"]))

    def test_bypassed_quality_gates(self):
        self.risky()
        d = self.assessed(self.route())
        q = json.loads((d / "qep.json").read_text())
        gate_ids = {g["assignment"] for g in q["risk"]["gates"]}
        self.assertTrue(gate_ids)
        self.finish(d, skip=gate_ids)
        st = self.gate()[1]
        self.assertEqual(st["gate"], "INCOMPLETE")
        self.assertTrue(any("not executed" in p or "not completed" in p for p in st["problems"]))
        self.assertNotIn(st["verdict"], ("PASS", "PASS_WITH_WARNINGS"))

    def test_shallow_gate_depth_and_unsafe_gate_are_rejected(self):
        self.risky()
        d = self.assessed(self.route())
        self.finish(d)
        sec = next(x for x in json.loads((d / "qep.json").read_text())["assignments"] if x["skill"] == "qadozer-security")
        p = self.write("unsafe.json", result(d.name, sec["skill"], sec["id"], depth=sec["depth"], tests=[], findings=[],
                                             readiness=[{"gate": "security_safety", "status": "UNSAFE"}]))
        run_cli(self.root, "put-result", str(p), "--run", d.name, "--quiet")
        st = self.gate()[1]
        self.assertNotEqual(st["gate"], "COMPLETE")
        self.assertNotIn(st["verdict"], ("PASS", "PASS_WITH_WARNINGS"))

    def test_stale_revision_is_rejected(self):
        self.risky()
        d = self.assessed(self.route())
        self.finish(d)
        self.assertEqual(self.gate()[1]["gate"], "COMPLETE")
        self.change("app/db.py", DATA_WRITE + "\n\ndef other(conn):\n    conn.execute('DELETE FROM stock')\n")
        st = self.gate()[1]
        self.assertEqual(st["gate"], "INCOMPLETE")
        self.assertTrue(any("current revision" in p for p in st["problems"]))

    def test_complete_when_every_mandatory_stage_ran(self):
        self.risky()
        d = self.assessed(self.route())
        self.finish(d)
        rc, st = self.gate()
        self.assertEqual((rc, st["gate"], st["verdict"]), (0, "COMPLETE", "PASS"))

    def test_real_failure_is_a_complete_gate_with_a_fail_verdict(self):
        self.risky()
        d = self.assessed(self.route())
        self.finish(d)
        q = json.loads((d / "qep.json").read_text())
        fun = next(x for x in q["assignments"] if x["skill"] == "qadozer-functional")
        bad = result(d.name, fun["skill"], fun["id"], depth=fun["depth"], findings=[], tests=[
            {"id": "T1", "name": "stock", "command": "pytest", "status": "FAILED", "failure_class": "CODE_DEFECT", "evidence": []}],
            readiness=[{"gate": "functional", "status": "FAILED"}])
        run_cli(self.root, "put-result", str(self.write("bad.json", bad)), "--run", d.name, "--quiet")
        rc, st = self.gate()
        self.assertEqual((rc, st["verdict"], st["gate"]), (0, "FAIL", "COMPLETE"))  # a found defect is a complete result


class StopHook(Enforced):
    def transcript(self, text):
        p = self.tmp / "t.jsonl"
        p.write_text(text)
        return str(p)

    def stop(self, tr):
        cfg = qdz.load_config(self.root)
        return qdz.hook_stop(json.dumps({"transcript_path": tr, "cwd": str(self.root)}), self.root, cfg)

    def test_premature_stop_is_blocked_then_allowed_after_the_workflow(self):
        self.risky()
        tr = self.transcript('{"name":"Skill","input":{"skill":"qadozer"}}')
        out = self.stop(tr)  # the agent never even ran `route`: the hook initializes the run and blocks
        self.assertEqual(out["decision"], "block")
        self.assertIn("mandatory", out["reason"])
        d = qdz.enforced_runs(self.root, qdz.load_config(self.root))[-1]
        a = json.loads((d / "risk.json").read_text())
        a["source"] = "assessment"
        run_cli(self.root, "risk", "plan", str(self.write("a.json", a)), "--run", d.name)
        self.assertEqual(self.stop(tr)["decision"], "block")  # assessed but gates not executed
        self.finish(d)
        self.assertIsNone(self.stop(tr))
        self.assertIsNone(self.stop(tr))  # completed revision: later turns are not blocked again

    def test_headless_session_without_transcript_is_still_gated_after_route(self):
        self.risky()
        self.route()  # `route` initialized the run; headless sessions keep no transcript file
        out = self.stop(str(self.tmp / "missing.jsonl"))
        self.assertEqual(out["decision"], "block")

    def test_gives_up_after_the_block_limit_without_blessing_the_run(self):
        self.risky()
        tr = self.transcript('qdz.py route')
        outs = [self.stop(tr) for _ in range(5)]
        self.assertEqual([o.get("decision") for o in outs[:3]], ["block"] * 3)
        self.assertIn("NOT a valid PASS", outs[3]["systemMessage"])

    def test_blocked_gate_is_reported_once_not_looped(self):
        self.risky()
        self.route()
        (self.root / ".qadozer").mkdir(exist_ok=True)
        (self.root / ".qadozer" / "config.json").write_text(json.dumps({"enabled_skills": [x for x in qdz.SKILLS if x != "qadozer-security"]}))
        d = qdz.enforced_runs(self.root, qdz.load_config(self.root))[-1]
        a = json.loads((d / "risk.json").read_text())
        a["source"] = "assessment"
        run_cli(self.root, "risk", "plan", str(self.write("a.json", a)), "--run", d.name)
        out = qdz.hook_stop(json.dumps({"transcript_path": "x", "cwd": str(self.root)}), self.root, qdz.load_config(self.root))
        self.assertNotIn("decision", out)
        self.assertIn("BLOCKED", out["systemMessage"])

    def test_sessions_that_never_used_qadozer_are_never_blocked(self):
        self.risky()
        self.assertIsNone(self.stop(self.transcript("just a normal conversation about qadozer-less things")))
        self.assertFalse((self.root / ".qadozer").exists())

    def test_low_risk_session_is_not_blocked(self):
        self.change("app/search.py", "def search():\n    return 3\n")
        self.assertIsNone(self.stop(self.transcript('qdz.py route')))

    def test_install_registers_the_hook_once(self):
        s = self.tmp / ".claude/settings.json"
        for _ in range(2):
            self.assertEqual(run_cli(self.root, "hook", "install", "--settings", str(s), "--qdz", "/x/qdz.py")[0], 0)
        self.assertEqual(len(json.loads(s.read_text())["hooks"]["Stop"]), 1)


class SeedPrecision(Repo):
    def seed(self):
        return qdz.seed_assessment(self.root, qdz.load_config(self.root))["categories"]

    def test_generic_util_filename_is_not_high_risk(self):
        self.change("app/util.py", "def slug(s):\n    return s.lower()\n")  # new helper, additive
        self.assertEqual(self.seed()["cross_module"]["level"], "LOW")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "u")
        self.change("app/util.py", "def slug(s):\n    return s.lower().strip()\n")  # logic edit, same signature
        self.assertEqual(self.seed()["cross_module"]["level"], "HIGH")  # changed logic in a shared module is real

    def test_single_query_iterated_by_a_comprehension_is_not_a_performance_risk(self):
        self.change("app/repo.py", "def page(conn):\n    return [dict(r) for r in conn.execute('SELECT id FROM t')]\n")
        self.assertNotIn("performance", {k for k, v in self.seed().items() if v["level"] != "LOW"})
        self.change("app/repo.py", "def many(conn, ids):\n    out = []\n    for i in ids:\n        out.append(conn.execute('SELECT 1 FROM t WHERE id=?', (i,)))\n    return out\n")
        self.assertEqual(self.seed()["performance"]["level"], "MEDIUM")

    def test_assessor_added_category_needs_concrete_evidence(self):
        cfg = qdz.load_config(self.root)
        bare = {"categories": {"performance": {"level": "MEDIUM"}, "security": {"level": "MEDIUM", "evidence_state": "OBSERVED"}}}
        eff = qdz.effective_risk(bare, cfg)
        self.assertEqual(eff["performance"]["level"], "LOW")  # no evidence, trigger or reference: nothing scheduled
        self.assertEqual(eff["security"]["level"], "MEDIUM")  # safety-critical categories are never discounted
        bare["categories"]["performance"]["triggers"] = ["query in loop at app/x.py:12"]
        self.assertEqual(qdz.effective_risk(bare, cfg)["performance"]["level"], "MEDIUM")

    def test_message_only_edit_in_a_sensitive_path_is_not_high(self):
        self.change("app/auth.py", 'def login(u):\n    raise ValueError("bad user")\n')
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "a")
        self.change("app/auth.py", 'def login(u):\n    raise ValueError("unknown user")\n')
        self.assertNotEqual(self.seed()["security"]["level"], "HIGH")

    def test_sensitive_construct_in_a_sensitive_path_is_high(self):
        self.change("app/auth.py", "def login(u, password):\n    return password == 'x'\n")
        self.assertEqual(self.seed()["security"]["level"], "HIGH")

    def test_configured_mandatory_path_is_high_without_diff_evidence(self):
        self.change("app/search.py", "# note\n")
        cfg = qdz.deep_merge(copy.deepcopy(qdz.DEFAULT_CONFIG), {"risk": {"sensitive_paths": {"security": ["app/search.py"]}}})
        self.assertEqual(qdz.seed_assessment(self.root, cfg)["categories"]["security"]["level"], "HIGH")

    def test_a_query_outside_a_loop_is_not_a_performance_risk(self):
        self.change("app/search.py", 'def q(conn, s):\n    return conn.execute("SELECT * FROM t WHERE s = ?", (s,))\n')
        self.assertEqual(self.seed()["performance"]["level"], "LOW")
        self.change("app/search.py", 'def q(conn, ids):\n    return [conn.execute("SELECT * FROM t WHERE id = ?", (i,)) for i in ids]\n')
        self.assertEqual(self.seed()["performance"]["level"], "MEDIUM")

    def test_string_built_sql_is_flagged(self):
        self.change("app/search.py", 'def q(conn, s):\n    return conn.execute(f"SELECT * FROM t WHERE s = \'{s}\'")\n')
        self.assertEqual(self.seed()["security"]["level"], "HIGH")


if __name__ == "__main__":
    unittest.main()
