"""Tests for core/qdz.py and the deterministic parts of the QADozer workflow.

Scenario numbers refer to the behavioral evaluation scenarios in docs/validation.md.
Run: python3 -m unittest discover -s tests -v
"""
import copy
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "core"))
import qdz  # noqa: E402

EXAMPLE = REPO / "examples" / "coupon-review"


def run_cli(root, *args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = qdz.main(["--root", str(root), *args])
    return rc, out.getvalue(), err.getvalue()


def result(run_id, skill, aid, status="COMPLETED", **kw):
    r = {"schema_version": "1.0", "run_id": run_id, "skill": skill, "assignment_id": aid,
         "status": status, "summary": f"{skill} {aid}"}
    r.update(kw)
    return r


def finding(fid, skill, severity="MEDIUM", status="CONFIRMED", **kw):
    f = {"id": fid, "source_skills": [skill], "category": kw.pop("category", "logic"), "title": f"finding {fid}",
         "severity": severity, "confidence": kw.pop("confidence", "HIGH"), "status": status,
         "scope_relation": kw.pop("scope_relation", "IN_SCOPE")}
    if status in ("CONFIRMED", "POLICY_VIOLATION"):
        f["evidence"] = kw.pop("evidence", ["E1"])
    f.update(kw)
    return f


EV = [{"id": "E1", "type": "file", "ref": "src/a.py:1-5"}]


def qep(run_id, assignments, **kw):
    q = {"schema_version": "1.0", "run_id": run_id, "objective": "test objective",
         "scope": {"type": "CHANGE", "in": [{"ref": "src/a.py", "kind": "file"}]}, "assignments": assignments}
    q.update(kw)
    return q


def asg(aid, skill, action="RUN", **kw):
    a = {"id": aid, "skill": skill, "action": action, "reason": "because",
         "depth": "QUICK" if action == "RUN" else "SKIP"}
    a.update(kw)
    return a


class Workspace(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="qdz-test-"))
        self.root = self.tmp

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name, obj):
        p = self.tmp / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj))
        return p

    def new_run(self, rid, plan=None):
        rc, out, err = run_cli(self.root, "new-run", "--id", rid)
        self.assertEqual(rc, 0, err)
        if plan is not None:
            rc, out, err = run_cli(self.root, "put-qep", str(self.write(f"{rid}-qep.json", plan)), "--run", rid)
            self.assertEqual(rc, 0, err)
        return self.root / ".qadozer" / "runs" / rid

    def put(self, rid, res, *extra):
        rc, out, err = run_cli(self.root, "put-result", str(self.write(f"{rid}-{res['assignment_id']}.json", res)), "--run", rid, *extra)
        return rc, out, err

    def consolidate(self, rid):
        return qdz.consolidate_run(self.root / ".qadozer" / "runs" / rid, qdz.DEFAULT_CONFIG)


# --------------------------------------------------------------------------- schema & semantic validation


class TestValidation(unittest.TestCase):
    def test_examples_valid(self):
        self.assertEqual(qdz.validate_doc("qep", json.loads((EXAMPLE / "qep.json").read_text()))[0], [])
        for p in (EXAMPLE / "results").glob("*.json"):
            self.assertEqual(qdz.validate_doc("result", json.loads(p.read_text()))[0], [], p.name)

    def test_unknown_property_rejected(self):
        r = result("run-1", "qadozer-functional", "A1", bogus=1)
        errs, _ = qdz.validate_doc("result", r)
        self.assertTrue(any("unknown property 'bogus'" in e for e in errs))

    def test_passed_test_without_execution_evidence_rejected(self):
        r = result("run-1", "qadozer-functional", "A1", tests=[{"id": "T1", "name": "x", "status": "PASSED"}])
        errs, _ = qdz.validate_doc("result", r)
        self.assertTrue(any("needs a command or evidence" in e for e in errs))

    def test_measurement_without_evidence_rejected(self):
        r = result("run-1", "qadozer-performance", "A1",
                   measurements=[{"id": "M1", "metric": "p95", "value": 10, "unit": "ms", "environment": "local"}])
        errs, _ = qdz.validate_doc("result", r)
        self.assertTrue(any("requires evidence" in e for e in errs))

    def test_confirmed_without_evidence_rejected(self):
        f = finding("SEC-001", "qadozer-security", evidence=[])
        errs, _ = qdz.validate_doc("result", result("run-1", "qadozer-security", "A1", findings=[f]))
        self.assertTrue(any("requires at least one evidence" in e for e in errs))

    def test_closed_requires_verification(self):
        f = finding("RSP-001", "qadozer-responder", remediation_status="CLOSED")
        errs, _ = qdz.validate_doc("result", result("run-1", "qadozer-responder", "R1", findings=[f], evidence=EV))
        self.assertTrue(any("CLOSED requires verification_status PASSED" in e for e in errs))

    def test_only_responder_may_fix(self):
        f = finding("FUN-001", "qadozer-functional", remediation_status="FIX_APPLIED")
        errs, _ = qdz.validate_doc("result", result("run-1", "qadozer-functional", "A1", findings=[f], evidence=EV))
        self.assertTrue(any("may only be set by qadozer-responder" in e for e in errs))
        r = result("run-1", "qadozer-security", "A1", remediation={"mode": "FULL_REMEDIATION"})
        errs, _ = qdz.validate_doc("result", r)
        self.assertTrue(any("only qadozer-responder" in e for e in errs))

    def test_blocked_requires_blockers(self):
        errs, _ = qdz.validate_doc("result", result("run-1", "qadozer-e2e", "A1", status="BLOCKED"))
        self.assertTrue(any("requires at least one blocker" in e for e in errs))

    def test_gate_status_must_match_gate(self):
        r = result("run-1", "qadozer-functional", "A1", readiness=[{"gate": "functional", "status": "SAFE"}])
        errs, _ = qdz.validate_doc("result", r)
        self.assertTrue(any("not valid for gate functional" in e for e in errs))

    def test_secret_in_result_rejected(self):  # scenario 5 (no leak via results)
        r = result("run-1", "qadozer-security", "A1",
                   summary="found password=Sup3rSecretValue in app.log")  # qadozer:allow-secret-fixture
        errs, _ = qdz.validate_doc("result", r)
        self.assertTrue(any("possible secret" in e for e in errs))

    def test_project_scope_requires_authorization(self):
        q = qep("run-1", [asg("A1", "qadozer-security")])
        q["scope"]["type"] = "PROJECT"
        errs, _ = qdz.validate_doc("qep", q)
        self.assertTrue(any("authorized_by" in e for e in errs))
        q["scope"]["authorized_by"] = "Perform a deep security audit of the entire project."
        self.assertEqual(qdz.validate_doc("qep", q)[0], [])

    def test_dependency_cycle_rejected(self):
        q = qep("run-1", [asg("A1", "qadozer-functional", depends_on=[{"assignment": "A2"}]),
                          asg("A2", "qadozer-e2e", depends_on=[{"assignment": "A1"}])])
        errs, _ = qdz.validate_doc("qep", q)
        self.assertTrue(any("cycle" in e for e in errs))

    def test_skip_with_depth_inconsistent(self):
        q = qep("run-1", [asg("A1", "qadozer-security", action="SKIP", depth="DEEP")])
        errs, _ = qdz.validate_doc("qep", q)
        self.assertTrue(any("action SKIP but depth" in e for e in errs))

    def test_config_cannot_grant_production(self):
        errs, _ = qdz.validate_doc("config", {"safety": {"allow_production": True}})
        self.assertTrue(errs)
        self.assertEqual(qdz.validate_doc("config", {"default_depth": "FOCUSED", "remediation": {"mode": "SAFE_AUTO_FIX"}})[0], [])
        errs, _ = qdz.validate_doc("config", {"default_scope": "PROJECT"})
        self.assertTrue(errs, "PROJECT must not be a default scope")


# --------------------------------------------------------------------------- scheduling & gates


class TestSchedule(Workspace):
    def plan(self):
        return qep("run-s", [
            asg("A1", "qadozer-architecture"),
            asg("A2", "qadozer-functional", targets=["POST /a", "GET /b"]),
            asg("A3", "qadozer-security", mode="STATIC"),
            asg("A4", "qadozer-performance", mode="BENCHMARK", parallel_safe=False,
                depends_on=[{"assignment": "A2", "gate": "functional", "targets": ["POST /a", "GET /b"]}]),
            asg("A5", "qadozer-e2e", depends_on=[{"assignment": "A2", "gate": "functional"},
                                                 {"assignment": "A3", "gate": "security_safety"}]),
            asg("A6", "qadozer-performance", action="SKIP"),
            asg("A7", "qadozer-security", mode="DYNAMIC", depends_on=[{"assignment": "A6"}]),
        ])

    def states(self, rid):
        qp, res = qdz.load_run(self.root / ".qadozer" / "runs" / rid)
        return {s["id"]: s for s in qdz.compute_schedule(qp, res)}

    def test_initial_waves(self):
        self.new_run("run-s", self.plan())
        st = self.states("run-s")
        self.assertEqual({k for k, v in st.items() if v["state"] == "READY"}, {"A1", "A2", "A3", "A7"})
        self.assertEqual(st["A4"]["state"], "WAITING")
        self.assertEqual(st["A6"]["state"], "SKIPPED")  # skipped dependency counts as satisfied for A7

    def test_failed_functional_blocks_dependent_measurement(self):  # scenario 8
        self.new_run("run-s", self.plan())
        rc, out, _ = self.put("run-s", result("run-s", "qadozer-functional", "A2",
                                                readiness=[{"gate": "functional", "target": "POST /a", "status": "FAILED"},
                                                           {"gate": "functional", "target": "GET /b", "status": "FAILED"}]))
        self.assertEqual(rc, 0)
        self.assertIn("blocked: A4", out)
        st = self.states("run-s")
        self.assertEqual(st["A4"]["state"], "BLOCKED")
        self.assertEqual(st["A1"]["state"], "READY")  # independent review continues
        self.assertEqual(st["A3"]["state"], "READY")

    def test_partial_readiness_limits_targets(self):
        self.new_run("run-s", self.plan())
        self.put("run-s", result("run-s", "qadozer-functional", "A2",
                                 readiness=[{"gate": "functional", "target": "POST /a", "status": "PASSED"},
                                            {"gate": "functional", "target": "GET /b", "status": "FAILED"}]))
        st = self.states("run-s")
        self.assertEqual(st["A4"]["state"], "READY_PARTIAL")
        self.assertEqual(st["A4"]["allowed_targets"], ["POST /a"])

    def test_security_safety_gate(self):
        self.new_run("run-s", self.plan())
        self.put("run-s", result("run-s", "qadozer-functional", "A2",
                                 readiness=[{"gate": "functional", "status": "PASSED"}]))
        self.put("run-s", result("run-s", "qadozer-security", "A3",
                                 readiness=[{"gate": "security_safety", "status": "UNSAFE", "reason": "env points at prod db"}]))
        st = self.states("run-s")
        self.assertEqual(st["A5"]["state"], "BLOCKED")
        self.assertIn("security_safety", st["A5"]["reason"])
        self.assertEqual(st["A4"]["state"], "READY")  # perf only depends on functional

    def test_missing_readiness_blocks(self):
        self.new_run("run-s", self.plan())
        self.put("run-s", result("run-s", "qadozer-functional", "A2"))
        self.assertEqual(self.states("run-s")["A4"]["state"], "BLOCKED")

    def test_unplanned_result_requires_flag(self):
        self.new_run("run-s", self.plan())
        rc, _, err = self.put("run-s", result("run-s", "qadozer-security", "X9"))
        self.assertEqual(rc, 2)
        self.assertIn("not in the QEP", err)
        rc, _, _ = self.put("run-s", result("run-s", "qadozer-security", "X9"), "--allow-unplanned")
        self.assertEqual(rc, 0)
        # responder results are never planned; their authorization is enforced by the remediation contract instead
        rc, _, err = self.put("run-s", result("run-s", "qadozer-responder", "R1"))
        self.assertEqual(rc, 0, err)

    def test_wrong_skill_for_assignment_rejected(self):
        self.new_run("run-s", self.plan())
        rc, _, err = self.put("run-s", result("run-s", "qadozer-e2e", "A2"))
        self.assertEqual(rc, 2)

    def test_rerun_keeps_history(self):
        d = self.new_run("run-s", self.plan())
        self.put("run-s", result("run-s", "qadozer-architecture", "A1"))
        self.put("run-s", result("run-s", "qadozer-architecture", "A1", summary="second run"))
        self.assertTrue((d / "results" / "history" / "A1.1.json").exists())
        self.assertEqual(json.loads((d / "results" / "A1.json").read_text())["summary"], "second run")
        events = [json.loads(l) for l in (d / "events.jsonl").read_text().splitlines()]
        self.assertEqual([e["event"] for e in events].count("skill_completed"), 2)


# --------------------------------------------------------------------------- consolidation & verdicts


class TestVerdicts(Workspace):
    def test_trivial_change_passes_without_extra_work(self):  # scenario 1
        plan = qep("run-t", [asg("A1", "qadozer-architecture"),
                             asg("A2", "qadozer-functional", action="SKIP"),
                             asg("A3", "qadozer-security", action="SKIP"),
                             asg("A4", "qadozer-performance", action="SKIP"),
                             asg("A5", "qadozer-e2e", action="SKIP")])
        self.new_run("run-t", plan)
        self.put("run-t", result("run-t", "qadozer-architecture", "A1",
                                 readiness=[{"gate": "architecture", "status": "COMPATIBLE"}]))
        c = self.consolidate("run-t")
        self.assertEqual(c["verdict"], "PASS")
        self.assertEqual(sum(1 for a in c["assignments"] if a["state"] == "SKIPPED"), 4)

    def test_business_logic_failure_fails(self):  # scenario 2
        self.new_run("run-b", qep("run-b", [asg("A1", "qadozer-functional")]))
        self.put("run-b", result("run-b", "qadozer-functional", "A1", evidence=EV, tests=[
            {"id": "T1", "name": "rounding", "status": "FAILED", "failure_class": "BUSINESS_LOGIC_VIOLATION",
             "command": "pytest -k rounding", "evidence": ["E1"]}],
            readiness=[{"gate": "functional", "status": "FAILED"}]))
        c = self.consolidate("run-b")
        self.assertEqual(c["verdict"], "FAIL")

    def test_architecture_minor_gives_warning(self):  # scenario 3
        self.new_run("run-a", qep("run-a", [asg("A1", "qadozer-architecture")]))
        self.put("run-a", result("run-a", "qadozer-architecture", "A1", evidence=EV,
                                 findings=[finding("ARC-001", "qadozer-architecture", severity="LOW")],
                                 readiness=[{"gate": "architecture", "status": "MINOR_INCONSISTENCY"}]))
        self.assertEqual(self.consolidate("run-a")["verdict"], "PASS_WITH_WARNINGS")

    def test_suspected_security_issue_does_not_fail(self):  # scenario 4
        self.new_run("run-x", qep("run-x", [asg("A1", "qadozer-security")]))
        self.put("run-x", result("run-x", "qadozer-security", "A1",
                                 findings=[finding("SEC-001", "qadozer-security", severity="HIGH", status="SUSPECTED",
                                                   confidence="MEDIUM")]))
        c = self.consolidate("run-x")
        self.assertEqual(c["verdict"], "PASS_WITH_WARNINGS")
        q = qdz.build_queue(c, None, qdz.DEFAULT_CONFIG, "FULL_REMEDIATION", [])
        self.assertEqual(q["items"][0]["action"], "VALIDATE_FIRST")

    def test_policy_violation_fails_at_threshold(self):  # scenario 5
        self.new_run("run-l", qep("run-l", [asg("A1", "qadozer-security")]))
        self.put("run-l", result("run-l", "qadozer-security", "A1", evidence=EV, findings=[
            finding("SEC-001", "qadozer-security", status="POLICY_VIOLATION", category="sensitive-data-logging")]))
        self.assertEqual(self.consolidate("run-l")["verdict"], "FAIL")

    def test_threshold_configurable(self):
        plan = qep("run-h", [asg("A1", "qadozer-security")], reporting={"fail_on_severity": "HIGH"})
        self.new_run("run-h", plan)
        self.put("run-h", result("run-h", "qadozer-security", "A1", evidence=EV,
                                 findings=[finding("SEC-001", "qadozer-security", severity="MEDIUM")]))
        self.assertEqual(self.consolidate("run-h")["verdict"], "PASS_WITH_WARNINGS")

    def test_pre_existing_and_out_of_scope_do_not_fail(self):
        self.new_run("run-p", qep("run-p", [asg("A1", "qadozer-security")]))
        self.put("run-p", result("run-p", "qadozer-security", "A1", evidence=EV, findings=[
            finding("SEC-001", "qadozer-security", severity="HIGH", pre_existing=True),
            finding("SEC-002", "qadozer-security", severity="HIGH", scope_relation="OUT_OF_SCOPE")]))
        self.assertEqual(self.consolidate("run-p")["verdict"], "PASS_WITH_WARNINGS")

    def test_duplicate_queries_measured(self):  # scenario 6
        self.new_run("run-q", qep("run-q", [asg("A1", "qadozer-performance")]))
        rc, _, err = self.put("run-q", result("run-q", "qadozer-performance", "A1", evidence=EV + [
            {"id": "E2", "type": "test_output", "ref": "artifacts/query-count.txt", "summary": "n=1: 3 queries, n=10: 12 queries"}],
            measurements=[{"id": "M1", "metric": "queries_per_request", "target": "GET /orders", "value": 12, "unit": "queries",
                           "samples": 1, "environment": "local sqlite", "lab_or_field": "LAB", "evidence": ["E2"]}],
            findings=[finding("PRF-001", "qadozer-performance", category="n-plus-one", evidence=["E1", "E2"])]))
        self.assertEqual(rc, 0, err)
        c = self.consolidate("run-q")
        self.assertEqual(c["measurements"][0]["value"], 12)
        self.assertIn("## Measurements", qdz.render(c, "STANDARD"))

    def test_e2e_failure_reported(self):  # scenario 7
        self.new_run("run-e", qep("run-e", [asg("A1", "qadozer-e2e")]))
        self.put("run-e", result("run-e", "qadozer-e2e", "A1", evidence=[
            {"id": "E1", "type": "screenshot", "ref": "artifacts/e2e-01.png", "redacted": True}],
            tests=[{"id": "J1", "name": "apply coupon twice", "kind": "e2e", "status": "FAILED",
                    "failure_class": "CODE_DEFECT", "evidence": ["E1"]}],
            findings=[finding("E2E-001", "qadozer-e2e", location={"ui": "/checkout coupon button"})]))
        c = self.consolidate("run-e")
        self.assertEqual(c["verdict"], "FAIL")
        self.assertIn("/checkout coupon button", qdz.render(c, "STANDARD"))

    def test_missing_browser_is_blocked_not_pass(self):  # scenario 14
        self.new_run("run-n", qep("run-n", [asg("A1", "qadozer-e2e")]))
        rc, _, _ = self.put("run-n", result("run-n", "qadozer-e2e", "A1", status="BLOCKED", blockers=[
            {"what": "browser", "reason": "no browser automation tool available", "unblock": "enable Playwright MCP"}]))
        self.assertEqual(rc, 0)
        c = self.consolidate("run-n")
        self.assertEqual(c["verdict"], "BLOCKED")

    def test_partial_when_some_blocked(self):
        self.new_run("run-m", qep("run-m", [asg("A1", "qadozer-functional"), asg("A2", "qadozer-e2e")]))
        self.put("run-m", result("run-m", "qadozer-functional", "A1", readiness=[{"gate": "functional", "status": "PASSED"}]))
        self.put("run-m", result("run-m", "qadozer-e2e", "A2", status="BLOCKED",
                                 blockers=[{"what": "app", "reason": "not running"}]))
        c = self.consolidate("run-m")
        self.assertEqual(c["verdict"], "PARTIAL")
        self.assertIn("BLOCKED", qdz.render(c, "STANDARD"))

    def test_not_tested(self):
        self.new_run("run-z", qep("run-z", [asg("A1", "qadozer-functional")]))
        self.assertEqual(self.consolidate("run-z")["verdict"], "PARTIAL" if False else "NOT_TESTED")

    def test_fingerprint_merge_preserves_sources(self):  # scenario 11
        self.new_run("run-d", qep("run-d", [asg("A1", "qadozer-functional"), asg("A2", "qadozer-security")]))
        fp = "idempotency|src/a.py|create"
        self.put("run-d", result("run-d", "qadozer-functional", "A1", evidence=EV, findings=[
            finding("FUN-001", "qadozer-functional", severity="MEDIUM", fingerprint=fp, impact="double charge")]))
        self.put("run-d", result("run-d", "qadozer-security", "A2", evidence=EV, findings=[
            finding("SEC-001", "qadozer-security", severity="HIGH", fingerprint=fp, impact="replay abuse")]))
        c = self.consolidate("run-d")
        self.assertEqual(len(c["findings"]), 1)
        f = c["findings"][0]
        self.assertEqual(f["severity"], "HIGH")
        self.assertEqual(f["merged_from"], ["SEC-001"] if f["id"] == "FUN-001" else ["FUN-001"])
        self.assertEqual(set(f["source_skills"]), {"qadozer-functional", "qadozer-security"})
        self.assertEqual(set(f["impacts"]), {"double charge", "replay abuse"})
        self.assertEqual(len(f["evidence"]), 2)

    def test_similar_titles_not_auto_merged(self):
        self.new_run("run-d2", qep("run-d2", [asg("A1", "qadozer-functional"), asg("A2", "qadozer-security")]))
        self.put("run-d2", result("run-d2", "qadozer-functional", "A1", evidence=EV, findings=[
            finding("FUN-001", "qadozer-functional", location={"file": "src/a.py", "lines": "10-20"})]))
        self.put("run-d2", result("run-d2", "qadozer-security", "A2", evidence=EV, findings=[
            finding("SEC-001", "qadozer-security", location={"file": "src/a.py", "lines": "15"})]))
        c = self.consolidate("run-d2")
        self.assertEqual(len(c["findings"]), 2)
        self.assertEqual(c["possible_duplicates"], [["FUN-001", "SEC-001"]])
        rc, _, _ = run_cli(self.root, "consolidate", "--run", "run-d2", "--merge", "FUN-001,SEC-001")
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.consolidate("run-d2")["findings"]), 1)  # persisted judgment

    def test_id_conflict_between_skills_flagged(self):
        self.new_run("run-c", qep("run-c", [asg("A1", "qadozer-functional"), asg("A2", "qadozer-security")]))
        self.put("run-c", result("run-c", "qadozer-functional", "A1", evidence=EV, findings=[finding("FUN-001", "qadozer-functional")]))
        self.put("run-c", result("run-c", "qadozer-security", "A2", evidence=EV, findings=[finding("FUN-001", "qadozer-security")]))
        self.assertTrue(self.consolidate("run-c")["id_conflicts"])


# --------------------------------------------------------------------------- remediation


class TestRemediation(Workspace):
    def setup_findings(self, rid, rem):
        plan = qep(rid, [asg("A1", "qadozer-functional")], remediation=rem)
        plan["scope"]["in"] += [{"ref": "src/**", "kind": "glob"}, {"ref": "db/**", "kind": "glob"}, {"ref": ".env", "kind": "file"}]
        self.new_run(rid, plan)
        self.put(rid, result(rid, "qadozer-functional", "A1", evidence=EV, findings=[
            finding("FUN-001", "qadozer-functional", severity="HIGH", fix_risk="LOW", location={"file": "src/a.py"}),
            finding("FUN-002", "qadozer-functional", severity="HIGH", fix_risk="HIGH", location={"file": "src/b.py"}),
            finding("FUN-003", "qadozer-functional", severity="MEDIUM", category="database-migration",
                    fix_risk="LOW", location={"file": "db/migrations/1.sql"}),
            finding("FUN-004", "qadozer-functional", severity="LOW", fix_risk="LOW", location={"file": ".env"}),
        ]))
        return self.consolidate(rid)

    def actions(self, q):
        return {i["id"]: i["action"] for i in q["items"]}

    def test_review_only_default(self):
        c = self.setup_findings("run-r0", {})
        q = qdz.build_queue(c, None, qdz.DEFAULT_CONFIG, None, [])
        self.assertEqual(set(self.actions(q).values()), {"REPORT_ONLY"})

    def test_safe_auto_fix(self):  # scenarios 9 and 10
        c = self.setup_findings("run-r1", {"mode": "SAFE_AUTO_FIX"})
        qp = json.loads((self.root / ".qadozer/runs/run-r1/qep.json").read_text())
        a = self.actions(qdz.build_queue(c, qp, qdz.DEFAULT_CONFIG, None, []))
        self.assertEqual(a["FUN-001"], "FIX")
        self.assertEqual(a["FUN-002"], "NEEDS_APPROVAL")  # high fix risk
        self.assertEqual(a["FUN-003"], "NEEDS_APPROVAL")  # approval category
        self.assertEqual(a["FUN-004"], "NEEDS_APPROVAL")  # protected path

    def test_fix_selected_and_allowed_paths(self):
        c = self.setup_findings("run-r2", {"mode": "FIX_SELECTED", "selected": ["FUN-001"], "allowed_paths": ["src/**"]})
        qp = json.loads((self.root / ".qadozer/runs/run-r2/qep.json").read_text())
        a = self.actions(qdz.build_queue(c, qp, qdz.DEFAULT_CONFIG, None, []))
        self.assertEqual(a["FUN-001"], "FIX")
        self.assertEqual(a["FUN-003"], "NEEDS_APPROVAL")

    def test_fix_verified_closes_and_attempts_bounded(self):  # scenario 9 + bounded loop
        rid = "run-r3"
        self.setup_findings(rid, {"mode": "FULL_REMEDIATION", "max_attempts_per_finding": 2, "approved": ["FUN-002"]})
        fix = lambda attempt, status, cycle: result(rid, "qadozer-responder", f"R{cycle}", evidence=EV, remediation={
            "mode": "FULL_REMEDIATION", "cycle": cycle, "fixes": [{
                "finding_ids": ["FUN-002"], "attempt": attempt, "files": ["src/b.py"], "change_summary": "x",
                "verification": {"method": "rerun", "status": status, "evidence": ["E1"]}}]})
        self.put(rid, fix(1, "FAILED", 1), "--allow-unplanned")
        c = self.consolidate(rid)
        f2 = next(f for f in c["findings"] if f["id"] == "FUN-002")
        self.assertEqual(f2["remediation_status"], "FIX_FAILED")
        self.put(rid, fix(2, "FAILED", 2), "--allow-unplanned")
        c = self.consolidate(rid)
        a = self.actions(qdz.build_queue(c, None, qdz.DEFAULT_CONFIG, "FULL_REMEDIATION", []))
        self.assertEqual(a["FUN-002"], "EXHAUSTED")
        self.assertEqual(a["FUN-001"], "EXHAUSTED")  # cycle limit (2) reached for the workflow
        self.put(rid, fix(2, "PASSED", 2), "--allow-unplanned")
        # the rerun refreshes the automatic final report; its consolidation records the change
        auto = json.loads((self.root / f".qadozer/runs/{rid}/consolidated.json").read_text())
        self.assertTrue(any("FUN-002 remediation_status" in ch for ch in auto["changes"]))
        c = self.consolidate(rid)
        f2 = next(f for f in c["findings"] if f["id"] == "FUN-002")
        self.assertEqual((f2["remediation_status"], f2["verification_status"]), ("CLOSED", "PASSED"))

    def test_example_flow_end_to_end(self):
        d = self.new_run("qdz-example-coupon", json.loads((EXAMPLE / "qep.json").read_text()))
        for a in ("A1", "A3", "A2"):
            rc, _, err = run_cli(self.root, "put-result", str(EXAMPLE / "results" / f"{a}.json"), "--run", "qdz-example-coupon")
            self.assertEqual(rc, 0, err)
        c1 = self.consolidate("qdz-example-coupon")
        self.assertEqual(c1["verdict"], "FAIL")
        st = {s["id"]: s["state"] for s in c1["assignments"]}
        self.assertEqual(st["A5"], "BLOCKED")
        self.assertEqual(st["A4"], "SKIPPED")
        rc, _, err = run_cli(self.root, "put-result", str(EXAMPLE / "results" / "R1.json"), "--run", "qdz-example-coupon", "--allow-unplanned")
        self.assertEqual(rc, 0, err)
        auto = json.loads((self.root / ".qadozer/runs/qdz-example-coupon/consolidated.json").read_text())
        self.assertIn("FUN-001 remediation_status: VALIDATED -> CLOSED", auto["changes"])  # automatic report after remediation
        c2 = self.consolidate("qdz-example-coupon")
        fun1 = next(f for f in c2["findings"] if f["id"] == "FUN-001")
        self.assertEqual(fun1["remediation_status"], "CLOSED")
        self.assertEqual(c2["test_counts"].get("FAILED"), 1)  # T3 rerun passed; T4 still failing


# --------------------------------------------------------------------------- report export


class TestExport(Workspace):
    def make(self):
        self.new_run("run-x", qep("run-x", [asg("A1", "qadozer-functional")]))
        self.put("run-x", result("run-x", "qadozer-functional", "A1", readiness=[{"gate": "functional", "status": "PASSED"}]))

    def test_export_modes(self):  # scenario 15
        self.make()
        rc, out, err = run_cli(self.root, "report", "--run", "run-x", "--out", "docs/reports/latest.md")
        self.assertEqual(rc, 0, err)
        p = self.root / "docs/reports/latest.md"
        self.assertTrue(p.read_text().startswith("<!-- qadozer-report run=run-x"))
        rc, _, err = run_cli(self.root, "report", "--run", "run-x", "--out", "docs/reports/latest.md")
        self.assertEqual(rc, 2)
        self.assertIn("exists", err)
        rc, _, _ = run_cli(self.root, "report", "--run", "run-x", "--out", "docs/reports/latest.md", "--write-mode", "UPDATE")
        self.assertEqual(rc, 0)
        rc, _, _ = run_cli(self.root, "report", "--run", "run-x", "--out", "docs/reports/latest.md", "--write-mode", "VERSIONED")
        self.assertTrue((self.root / "docs/reports/latest-v2.md").exists())
        rc, _, _ = run_cli(self.root, "report", "--run", "run-x", "--out", "docs/reports/latest.md", "--write-mode", "APPEND")
        self.assertEqual(p.read_text().count("<!-- qadozer-report"), 2)

    def test_update_refuses_unrelated_file(self):
        self.make()
        (self.root / "NOTES.md").write_text("# my notes\n")
        rc, _, err = run_cli(self.root, "report", "--run", "run-x", "--out", "NOTES.md", "--write-mode", "UPDATE")
        self.assertEqual(rc, 2)
        self.assertEqual((self.root / "NOTES.md").read_text(), "# my notes\n")

    def test_path_safety(self):
        self.make()
        for bad in ("../outside.md", "/tmp/x.md", ".git/x.md", "docs/report.sh", "~/x.md"):
            rc, _, _ = run_cli(self.root, "report", "--run", "run-x", "--out", bad)
            self.assertEqual(rc, 2, bad)
        outside = Path(tempfile.mkdtemp())
        try:
            os.symlink(outside, self.root / "link")
            rc, _, _ = run_cli(self.root, "report", "--run", "run-x", "--out", "link/x.md")
            self.assertEqual(rc, 2)
            self.assertFalse((outside / "x.md").exists())
        finally:
            shutil.rmtree(outside)

    def test_report_redacts(self):
        self.new_run("run-y", qep("run-y", [asg("A1", "qadozer-security")]))
        d = self.root / ".qadozer/runs/run-y/results"
        r = result("run-y", "qadozer-security", "A1", summary="token=abcdef123456789 leaked")  # qadozer:allow-secret-fixture
        (d / "A1.json").write_text(json.dumps(r))  # bypass put-result validation on purpose
        rc, out, _ = run_cli(self.root, "report", "--run", "run-y", "--refresh")
        self.assertNotIn("abcdef123456789", out)
        self.assertIn("[REDACTED]", out)

    def test_quick_and_machine_modes(self):
        self.make()
        rc, out, _ = run_cli(self.root, "report", "--run", "run-x", "--mode", "QUICK")
        self.assertIn("**QADozer run-x: PASS**", out)
        rc, out, _ = run_cli(self.root, "report", "--run", "run-x", "--mode", "MACHINE_READABLE")
        self.assertEqual(json.loads(out)["verdict"], "PASS")


# --------------------------------------------------------------------------- delta & knowledge


class TestDeltaKnowledge(Workspace):
    def test_delta_selects_only_affected(self):
        qp = json.loads((EXAMPLE / "qep.json").read_text())
        cons = {"findings": [{"id": "FUN-001", "status": "CONFIRMED", "location": {"file": "src/orders/checkout.py"}},
                             {"id": "SEC-009", "status": "CONFIRMED", "location": {"file": "src/admin/x.py"}}],
                "tests": [{"id": "T1", "command": "pytest t1", "covers": ["src/orders/checkout.py"]},
                          {"id": "T9", "command": "pytest t9", "covers": ["src/billing/**"]}]}
        out = qdz.compute_delta(qp, cons, ["src/orders/checkout.py", "README.md"])
        self.assertEqual({a["id"] for a in out["rerun_assignments"]}, {"A1", "A2", "A3"})
        self.assertEqual([f["id"] for f in out["reverify_findings"]], ["FUN-001"])
        self.assertEqual([t["id"] for t in out["rerun_tests"]], ["T1"])
        self.assertEqual(out["changed_outside_scope"], ["README.md"])

    def kb(self):
        base = self.root / ".qadozer"
        (base / "knowledge").mkdir(parents=True)
        (base / "INDEX.md").write_text(
            "# QADozer knowledge index\n"
            "- K-001 | POLICY | ACTIVE | paths: * | tags: logging | knowledge/SECURITY.md#k-001 | Never log emails\n"
            "- K-002 | GOTCHA | ACTIVE | paths: src/orders/** | tags: idempotency, retry | knowledge/GOTCHAS.md#k-002 | Side effects before idempotency lookup repeat on retry\n"
            "- K-003 | WATCHPOINT | OUTDATED | paths: src/legacy/** | tags: tenancy | knowledge/WATCHPOINTS.md#k-003 | old\n")
        (base / "knowledge/SECURITY.md").write_text("### K-001 — Never log emails\n")
        (base / "knowledge/GOTCHAS.md").write_text("### K-002 — Side effects before idempotency lookup\n")
        (base / "knowledge/WATCHPOINTS.md").write_text("### K-003 — old\n")
        return base

    def test_gotcha_retrieved_for_later_task(self):  # scenarios 12 and 13
        base = self.kb()
        m = qdz.kb_match(qdz.parse_index(base / "INDEX.md"), ["src/orders/refunds.py"], [])
        self.assertEqual({e["id"] for e in m}, {"K-001", "K-002"})
        m = qdz.kb_match(qdz.parse_index(base / "INDEX.md"), ["src/billing/plan.py"], [])
        self.assertEqual({e["id"] for e in m}, {"K-001"})  # unrelated gotcha not loaded
        m = qdz.kb_match(qdz.parse_index(base / "INDEX.md"), ["src/legacy/a.py"], [])
        self.assertNotIn("K-003", {e["id"] for e in m})  # outdated excluded

    def test_kb_lint_and_next_id(self):
        base = self.kb()
        rc, out, err = run_cli(self.root, "kb", "lint")
        self.assertEqual(rc, 0, err)
        rc, out, _ = run_cli(self.root, "kb", "next-id")
        self.assertEqual(out.strip(), "K-004")
        (base / "knowledge/GOTCHAS.md").write_text("### K-002\napi_key = 'abcdefgh12345678'\n")  # qadozer:allow-secret-fixture
        rc, _, err = run_cli(self.root, "kb", "lint")
        self.assertEqual(rc, 1)
        self.assertIn("secret", err)

    def test_new_run_creates_gitignore_only_once(self):
        run_cli(self.root, "new-run", "--id", "run-1")
        gi = self.root / ".qadozer/.gitignore"
        self.assertIn("runs/", gi.read_text())
        gi.write_text("custom\n")
        run_cli(self.root, "new-run", "--id", "run-2")
        self.assertEqual(gi.read_text(), "custom\n")

    def test_clean_dry_run_by_default(self):
        for i in range(3):
            run_cli(self.root, "new-run", "--id", f"run-{i}")
        rc, out, _ = run_cli(self.root, "clean", "--keep", "1")
        self.assertIn("would remove", out)
        self.assertEqual(len(list((self.root / ".qadozer/runs").iterdir())), 3)
        run_cli(self.root, "clean", "--keep", "1", "--yes")
        self.assertEqual(len(list((self.root / ".qadozer/runs").iterdir())), 1)

    def test_config_merge_and_invalid(self):
        (self.root / ".qadozer").mkdir()
        (self.root / ".qadozer/config.json").write_text(json.dumps({"reporting": {"final_mode": "DETAILED"}}))
        cfg = qdz.load_config(self.root)
        self.assertEqual(cfg["reporting"]["final_mode"], "DETAILED")
        self.assertEqual(cfg["reporting"]["intermediate_mode"], "QUICK")
        (self.root / ".qadozer/config.json").write_text(json.dumps({"safety": {"allow_production": True}}))
        rc, _, err = run_cli(self.root, "config")
        self.assertEqual(rc, 2)

    def test_tools_detects_manifest(self):
        (self.root / "package.json").write_text(json.dumps({"devDependencies": {"@playwright/test": "1"}, "scripts": {"test": "x"}}))
        t = qdz.detect_tools(self.root)
        self.assertIn("@playwright/test", t["project"]["package.json"]["found"])

    def test_redaction_rules(self):
        cases = {
            "password=hunter2xyz": "hunter2xyz",  # qadozer:allow-secret-fixture
            "Authorization: Bearer abcdefghijklmnop1234": "abcdefghijklmnop1234",
            "postgres://user:s3cretpw@host/db": "s3cretpw",
            "AKIAABCDEFGHIJKLMNOP": "AKIAABCDEFGHIJKLMNOP",
        }
        for text, secret in cases.items():
            self.assertNotIn(secret, qdz.redact_text(text)[0], text)
        for benign in ("load testing is authorized: `permissions.x`", "basic accessibility checks", "token: ${API_TOKEN}",
                       "password = os.environ['DB_PASSWORD']"):
            self.assertEqual(qdz.redact_text(benign)[1], 0, benign)


# --------------------------------------------------------------------------- installer


class TestInstaller(unittest.TestCase):
    SCRIPT = REPO / "scripts" / "install.sh"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="qdz-install-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sh(self, *args):
        return subprocess.run(["bash", str(self.SCRIPT), *args], capture_output=True, text=True,
                              env={**os.environ, "HOME": str(self.tmp / "home")})

    def test_full_install_update_uninstall(self):
        proj = self.tmp / "proj"
        proj.mkdir()
        (proj / ".claude/skills/my-own-skill").mkdir(parents=True)
        (proj / ".claude/skills/my-own-skill/SKILL.md").write_text("---\nname: my-own-skill\ndescription: x\n---\n")
        r = self.sh("--project", str(proj))
        self.assertEqual(r.returncode, 0, r.stderr)
        skills = proj / ".claude/skills"
        self.assertEqual(len([p for p in skills.iterdir() if (p / ".qadozer-install").exists()]), 10)
        self.assertTrue(os.access(skills / "qadozer-analyzer/scripts/qdz.py", os.X_OK))
        # installed skill works standalone
        out = subprocess.run([sys.executable, str(skills / "qadozer-security/scripts/qdz.py"), "validate", "result",
                              str(EXAMPLE / "results/A3.json")], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = self.sh("--project", str(proj))  # idempotent update
        self.assertIn("10 updated", r.stdout)
        r = self.sh("--project", str(proj), "--uninstall")
        self.assertIn("uninstalled 10", r.stdout)
        self.assertTrue((skills / "my-own-skill/SKILL.md").exists())  # unrelated skill untouched

    def test_selected_and_conflict_protection(self):
        dest = self.tmp / "agent-skills"
        (dest / "qadozer-security").mkdir(parents=True)
        (dest / "qadozer-security/SKILL.md").write_text("user's own version")
        r = self.sh("--dest", str(dest), "--skills", "security,reporter")
        self.assertEqual(r.returncode, 3)
        self.assertEqual((dest / "qadozer-security/SKILL.md").read_text(), "user's own version")
        self.assertTrue((dest / "qadozer-reporter/SKILL.md").exists())
        self.assertFalse((dest / "qadozer-analyzer").exists())
        r = self.sh("--dest", str(dest), "--skills", "security", "--force")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(any(p.name.startswith("qadozer-security.bak-") for p in dest.iterdir()))
        r = self.sh("--dest", str(dest), "--uninstall")
        self.assertFalse((dest / "qadozer-reporter").exists())
        self.assertTrue(any(p.name.startswith("qadozer-security.bak-") for p in dest.iterdir()))

    def test_user_install_and_dry_run(self):
        r = self.sh("--user", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.tmp / "home/.claude/skills/qadozer").exists())
        r = self.sh("--user", "--skills", "qadozer,analyzer")
        self.assertEqual(r.returncode, 0)
        self.assertTrue((self.tmp / "home/.claude/skills/qadozer/SKILL.md").exists())
        self.assertIn("note: orchestrator installed but qadozer-security is missing", r.stdout)
        r = self.sh("--user", "--list")
        self.assertIn("qadozer-analyzer", r.stdout)

    def test_agent_targets(self):
        proj = self.tmp / "proj"
        proj.mkdir()
        for agent, sub in (("claude", ".claude"), ("codex", ".agents"), ("cursor", ".cursor")):
            r = self.sh("--agent", agent, "--project", str(proj), "--skills", "security")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue((proj / sub / "skills/qadozer-security/SKILL.md").exists(), agent)
            r = self.sh("--agent", agent, "--user", "--skills", "reporter", "--dry-run")
            self.assertIn(str(self.tmp / "home" / sub / "skills"), r.stdout)
            self.assertFalse((self.tmp / "home" / sub).exists())
        r = self.sh("--agent", "vim", "--user")
        self.assertEqual(r.returncode, 2)

    def test_update_only_refreshes_managed_skills(self):
        proj = self.tmp / "proj"
        proj.mkdir()
        self.sh("--agent", "codex", "--project", str(proj), "--skills", "security")
        skill = proj / ".agents/skills/qadozer-security"
        (skill / "stale.txt").write_text("x")
        r = self.sh("--agent", "codex", "--project", str(proj), "--update")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("0 installed, 1 updated", r.stdout)
        self.assertFalse((skill / "stale.txt").exists())
        self.assertFalse((proj / ".agents/skills/qadozer").exists())
        r = self.sh("--agent", "codex", "--project", str(proj), "--uninstall")
        self.assertIn("uninstalled 1", r.stdout)

    def test_shared_instructions_have_no_mandatory_claude_paths(self):
        for md in [REPO / "orchestrator/qadozer/SKILL.md", *sorted((REPO / "skills").glob("*/SKILL.md"))]:
            text = md.read_text()
            self.assertNotIn("`python3 ${CLAUDE_SKILL_DIR}", text, md)
            self.assertIn("<skill-dir>", text, md)

    def test_unknown_skill_rejected(self):
        r = self.sh("--dest", str(self.tmp / "x"), "--skills", "nonsense")
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
