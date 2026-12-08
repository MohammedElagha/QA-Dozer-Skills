"""Regression tests for scope enforcement, evidence provenance, remediation authorization,
workspace change detection, rollback artifacts and automatic reporting.

These checks validate what agents *report* and what changed on disk. They are not a sandbox:
an agent with shell access can still act outside the contract; QADozer detects and rejects it.
"""
import json
import os
import stat
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_qdz import EV, Workspace, asg, finding, qep, result, run_cli  # noqa: E402

import qdz  # noqa: E402

GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, env=GIT_ENV)


class Scoped(Workspace):
    """Scope: in = src/a.py, dependency = src/dep.py, out = src/admin/**."""

    def plan(self, rid, **kw):
        q = qep(rid, [asg("A1", "qadozer-functional"), asg("R1", "qadozer-responder", action="SKIP")], **kw)
        q["scope"]["dependencies"] = [{"ref": "src/dep.py", "kind": "file", "reason": "called by a.py"}]
        q["scope"]["out"] = [{"ref": "src/admin/**", "kind": "glob", "reason": "untouched"}]
        return q

    def setUp(self):
        super().setUp()
        (self.root / "src").mkdir()
        for n in ("a.py", "dep.py", "other.py", "b.py"):
            (self.root / "src" / n).write_text("x = 1\n" * 10)


# --------------------------------------------------------------------------- 1. scope enforcement


class TestScope(Scoped):
    def put_finding(self, rid, **floc):
        self.new_run(rid, self.plan(rid))
        f = finding("FUN-001", "qadozer-functional", **floc)
        return self.put(rid, result(rid, "qadozer-functional", "A1", evidence=EV, findings=[f]))

    def test_in_scope_claim_outside_contract_rejected(self):
        rc, _, err = self.put_finding("run-s1", location={"file": "src/other.py"})
        self.assertEqual(rc, 1)
        self.assertIn("claims IN_SCOPE but 'src/other.py' is outside the scope contract", err)

    def test_authorized_dependency_is_not_scope_expansion(self):
        rc, _, err = self.put_finding("run-s2", location={"file": "src/dep.py"}, scope_relation="DEPENDENCY")
        self.assertEqual(rc, 0, err)
        rc, _, err = self.put_finding("run-s3", location={"file": "src/dep.py"})
        self.assertEqual(rc, 0, err)
        self.assertIn("authorized dependency - scope_relation should be DEPENDENCY", err)

    def test_unauthorized_dependency_rejected_unless_recorded(self):
        rc, _, err = self.put_finding("run-s4", location={"file": "src/other.py"}, scope_relation="DEPENDENCY")
        self.assertEqual(rc, 1)
        self.assertIn("not an authorized dependency", err)
        self.new_run("run-s5", self.plan("run-s5"))
        r = result("run-s5", "qadozer-functional", "A1", evidence=EV,
                   scope_reviewed={"refs": ["src/a.py"], "expanded": [{"ref": "src/other.py", "reason": "a.py imports it"}]},
                   findings=[finding("FUN-001", "qadozer-functional", location={"file": "src/other.py"},
                                     scope_relation="DEPENDENCY")])
        rc, _, err = self.put("run-s5", r)
        self.assertEqual(rc, 0, err)
        self.assertIn("scope expansion beyond the authorized dependencies (recorded)", err)

    def test_out_of_scope_report_is_allowed(self):
        rc, _, err = self.put_finding("run-s6", location={"file": "src/admin/x.py"}, scope_relation="OUT_OF_SCOPE")
        self.assertEqual(rc, 0, err)

    def test_reviewed_refs_must_be_in_contract(self):
        self.new_run("run-s7", self.plan("run-s7"))
        rc, _, err = self.put("run-s7", result("run-s7", "qadozer-functional", "A1", scope_reviewed={"refs": ["src/b.py"]}))
        self.assertEqual(rc, 1)
        self.assertIn("outside the scope contract", err)

    def test_path_traversal_and_absolute_rejected(self):
        for i, bad in enumerate(["../etc/passwd", "/etc/passwd", "src/../../x.py", "~/x.py"]):
            rc, _, err = self.put_finding(f"run-t{i}", location={"file": bad}, scope_relation="OUT_OF_SCOPE")
            self.assertEqual(rc, 1, bad)
            self.assertIn("absolute or parent-relative path", err)

    def test_symlink_escape_rejected(self):
        outside = self.root.parent / (self.root.name + "-outside")
        outside.mkdir()
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        (outside / "secret.py").write_text("x")
        os.symlink(outside, self.root / "src" / "link")
        rc, _, err = self.put_finding("run-s8", location={"file": "src/link/secret.py"}, scope_relation="OUT_OF_SCOPE")
        self.assertEqual(rc, 1)
        self.assertIn("symlink escape", err)

    def test_only_responder_writes_application_code(self):
        self.new_run("run-s9", self.plan("run-s9"))
        r = result("run-s9", "qadozer-functional", "A1", files_written=[{"path": "src/a.py", "purpose": "APPLICATION_FIX"}])
        rc, _, err = self.put("run-s9", r)
        self.assertEqual(rc, 1)
        self.assertIn("only qadozer-responder may modify application code", err)

    def test_reuse_only_forbids_new_tests(self):
        self.new_run("run-s10", self.plan("run-s10", permissions={"test_persistence": "REUSE_ONLY"}))
        r = result("run-s10", "qadozer-functional", "A1", files_written=[{"path": "tests/test_new.py", "purpose": "TEST"}])
        rc, _, err = self.put("run-s10", r)
        self.assertEqual(rc, 1)
        self.assertIn("REUSE_ONLY", err)


# --------------------------------------------------------------------------- 2. evidence integrity


class TestEvidence(Scoped):
    def exec_(self, rid, *argv):
        rc, out, err = run_cli(self.root, "exec", "--run", rid, "--", *argv)
        self.assertEqual(rc, 0, err)
        line = [x for x in out.splitlines() if x.startswith("[qadozer] exec ")][0]
        xid = line.split()[2]
        log = line.split("log=")[1]
        return xid, log, int(line.split("exit=")[1].split()[0])

    def passing(self, rid, ev, **t):
        test = dict({"id": "T1", "name": "unit", "command": "python3 -c pass", "status": "PASSED", "evidence": ["E1"]}, **t)
        return result(rid, "qadozer-functional", "A1", tests=[test], evidence=ev,
                      readiness=[{"gate": "functional", "status": "PASSED"}])

    def test_exec_records_real_exit_code_and_private_log(self):
        self.new_run("run-e1", self.plan("run-e1"))
        xid, log, code = self.exec_("run-e1", sys.executable, "-c", "import sys; print('ran'); sys.exit(3)")
        self.assertEqual(code, 3)
        p = self.root / log
        self.assertIn("ran", p.read_text())
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        rec = json.loads((self.root / ".qadozer/runs/run-e1/executions.jsonl").read_text().splitlines()[0])
        self.assertEqual((rec["exec_id"], rec["exit_code"]), (xid, 3))

    def test_mechanical_evidence_gives_clean_pass(self):
        self.new_run("run-e2", self.plan("run-e2"))
        xid, log, _ = self.exec_("run-e2", sys.executable, "-c", "print('1 passed')")
        rc, _, err = self.put("run-e2", self.passing("run-e2", [{"id": "E1", "type": "test_output", "ref": log, "exec_id": xid}], exit_code=0))
        self.assertEqual(rc, 0, err)
        c = qdz.consolidate_run(self.root / ".qadozer/runs/run-e2", qdz.DEFAULT_CONFIG, root=self.root)
        self.assertEqual(c["tests"][0]["evidence_level"], "MECHANICAL")
        self.assertEqual(c["verdict"], "PASS")

    def test_command_string_alone_is_not_a_verified_pass(self):
        self.new_run("run-e3", self.plan("run-e3"))
        r = self.passing("run-e3", [])
        r["tests"][0].pop("evidence")
        rc, _, err = self.put("run-e3", r)
        self.assertEqual(rc, 0, err)
        c = qdz.consolidate_run(self.root / ".qadozer/runs/run-e3", qdz.DEFAULT_CONFIG, root=self.root)
        self.assertEqual(c["tests"][0]["evidence_level"], "AGENT_REPORTED")
        self.assertEqual(c["verdict"], "PASS_WITH_WARNINGS")
        self.assertIn("agent report only", " ".join(c["verdict_reasons"]))

    def test_missing_artifact_warns_and_strict_rejects(self):
        ev = [{"id": "E1", "type": "test_output", "ref": ".qadozer/runs/run-e4/artifacts/never-written.txt"}]
        self.new_run("run-e4", self.plan("run-e4"))
        rc, _, err = self.put("run-e4", self.passing("run-e4", ev))
        self.assertEqual(rc, 0)
        self.assertIn("agent-reported only", err)
        self.new_run("run-e5", self.plan("run-e5"))
        (self.root / ".qadozer/config.json").write_text(json.dumps({"evidence": {"policy": "STRICT"}}))
        rc, _, err = self.put("run-e5", self.passing("run-e5", [dict(ev[0], ref=".qadozer/runs/run-e5/artifacts/none.txt")]))
        self.assertEqual(rc, 1)

    def test_tampered_log_rejected(self):
        self.new_run("run-e6", self.plan("run-e6"))
        xid, log, _ = self.exec_("run-e6", sys.executable, "-c", "print('3 failed')")
        (self.root / log).write_text("3 passed\n")
        rc, _, err = self.put("run-e6", self.passing("run-e6", [{"id": "E1", "type": "test_output", "ref": log, "exec_id": xid}]))
        self.assertEqual(rc, 1)
        self.assertIn("TAMPERED", err)

    def test_exit_code_contradiction_rejected(self):
        self.new_run("run-e7", self.plan("run-e7"))
        xid, log, _ = self.exec_("run-e7", sys.executable, "-c", "raise SystemExit(1)")
        rc, _, err = self.put("run-e7", self.passing("run-e7", [{"id": "E1", "type": "test_output", "ref": log, "exec_id": xid}], exit_code=0))
        self.assertEqual(rc, 1)
        self.assertIn("contradicts the recorded execution", err)

    def test_unknown_exec_id_and_bad_line_rejected(self):
        self.new_run("run-e8", self.plan("run-e8"))
        rc, _, err = self.put("run-e8", self.passing("run-e8", [{"id": "E1", "type": "test_output", "ref": "src/a.py", "exec_id": "X999-ffff"}]))
        self.assertEqual(rc, 1)
        self.assertIn("unknown exec_id", err)
        r = result("run-e8", "qadozer-functional", "A1", evidence=[{"id": "E1", "type": "file", "ref": "src/a.py:500"}],
                   findings=[finding("FUN-001", "qadozer-functional", location={"file": "src/a.py"})])
        rc, _, err = self.put("run-e8", r)
        self.assertEqual(rc, 1)
        self.assertIn("beyond end of file", err)

    def _verdict(self, rid):
        return qdz.consolidate_run(self.root / f".qadozer/runs/{rid}", qdz.DEFAULT_CONFIG, root=self.root, write=False)

    def _failed(self, rid, **t):
        self.new_run(rid, self.plan(rid))
        xid, log, _ = self.exec_(rid, sys.executable, "-c", "raise SystemExit(1)")
        r = self.passing(rid, [{"id": "E1", "type": "test_output", "ref": log, "exec_id": xid}],
                         status="FAILED", exit_code=1, **t)
        r["readiness"] = []
        rc, _, err = self.put(rid, r)
        self.assertEqual(rc, 0, err)
        return self._verdict(rid)

    def test_unresolved_failed_test_never_gives_clean_pass(self):
        self.assertEqual(self._failed("run-v1")["verdict"], "FAIL")  # unclassified = defect until classified
        for i, fc in enumerate(("ENVIRONMENT_FAILURE", "FLAKY_TEST", "TEST_DEFECT", "DEPENDENCY_FAILURE")):
            c = self._failed(f"run-v2{i}", failure_class=fc)
            self.assertEqual(c["verdict"], "PARTIAL", fc)
            self.assertIn("unresolved", " ".join(c["verdict_reasons"]))
        self.assertEqual(self._failed("run-v3", failure_class="PRE_EXISTING_FAILURE")["verdict"], "PASS_WITH_WARNINGS")
        self.assertEqual(self._failed("run-v4", failure_class="CODE_DEFECT")["verdict"], "FAIL")

    def test_passed_test_with_failing_execution_rejected(self):
        self.new_run("run-x1", self.plan("run-x1"))
        xid, log, _ = self.exec_("run-x1", sys.executable, "-c", "raise SystemExit(2)")
        ev = [{"id": "E1", "type": "test_output", "ref": log, "exec_id": xid}]
        rc, _, err = self.put("run-x1", self.passing("run-x1", ev))
        self.assertEqual(rc, 1)
        self.assertIn("PASSED but its execution", err)
        rc, _, err = self.put("run-x1", self.passing("run-x1", [], exit_code=2, evidence=[]))
        self.assertEqual(rc, 1)
        self.assertIn("expected_exit_code is 0", err)

    def test_latest_of_several_executions_decides(self):
        self.new_run("run-x2", self.plan("run-x2"))
        x1, l1, _ = self.exec_("run-x2", sys.executable, "-c", "raise SystemExit(0)")
        x2, l2, _ = self.exec_("run-x2", sys.executable, "-c", "raise SystemExit(1)")
        ev = [{"id": "E1", "type": "test_output", "ref": l1, "exec_id": x1},
              {"id": "E2", "type": "test_output", "ref": l2, "exec_id": x2}]
        rc, _, err = self.put("run-x2", self.passing("run-x2", ev, evidence=["E1", "E2"]))
        self.assertEqual(rc, 1)
        self.assertIn(f"execution {x2} exited 1", err)

    def test_intentional_negative_test_accepted(self):
        self.new_run("run-x3", self.plan("run-x3"))
        xid, log, _ = self.exec_("run-x3", sys.executable, "-c", "raise SystemExit(2)")
        ev = [{"id": "E1", "type": "test_output", "ref": log, "exec_id": xid}]
        rc, _, err = self.put("run-x3", self.passing("run-x3", ev, exit_code=2, expected_exit_code=2))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self._verdict("run-x3")["verdict"], "PASS")
        rc, _, err = self.put("run-x3", self.passing("run-x3", ev, expected_exit_code=3))
        self.assertEqual(rc, 1)

    def test_exec_redacts_sensitive_arguments(self):
        self.new_run("run-x4", self.plan("run-x4"))
        secrets_ = ["hunter2secret9", "ghp_" + "a1" * 20, "pw1234", "s3cr3tvalue"]  # qadozer:allow-secret-fixture
        _, log, _ = self.exec_("run-x4", sys.executable, "-u", "-c", "pass", f"--password={secrets_[0]}",  # qadozer:allow-secret-fixture
                               "--token", secrets_[1], f"DATABASE_URL=postgres://u:{secrets_[2]}@h/db",  # qadozer:allow-secret-fixture
                               "-u", f"admin:{secrets_[3]}")
        stored = (self.root / ".qadozer/runs/run-x4/executions.jsonl").read_text() + (self.root / log).read_text()
        for s in secrets_:
            self.assertNotIn(s, stored)
        rec = json.loads((self.root / ".qadozer/runs/run-x4/executions.jsonl").read_text())
        self.assertEqual(rec["argv"][1:4], ["-u", "-c", "pass"])  # harmless arguments kept for evidence
        self.assertIn("--token", rec["argv"])

    def test_agent_cannot_set_provenance(self):
        errs, _ = qdz.validate_doc("result", result("x", "qadozer-functional", "A1", evidence=[
            {"id": "E1", "type": "file", "ref": "src/a.py", "provenance": "MECHANICAL"}]))
        self.assertTrue(any("provenance" in e for e in errs))


# --------------------------------------------------------------------------- 3. remediation authorization + artifacts


class TestRemediationAuth(Scoped):
    def setup_run(self, rid, rem, extra_findings=()):
        self.new_run(rid, self.plan(rid, remediation=rem))
        fs = [finding("FUN-001", "qadozer-functional", severity="HIGH", fix_risk="LOW", location={"file": "src/a.py"})]
        fs += list(extra_findings)
        rc, _, err = self.put(rid, result(rid, "qadozer-functional", "A1", evidence=EV, findings=fs))
        self.assertEqual(rc, 0, err)

    def fix(self, rid, files, mode="FIX_SELECTED", fids=("FUN-001",), attempt=1, cycle=1):
        return result(rid, "qadozer-responder", "R1", evidence=EV, remediation={
            "mode": mode, "cycle": cycle, "fixes": [{"finding_ids": list(fids), "attempt": attempt, "files": files,
                                                     "change_summary": "x", "verification": {"method": "rerun", "status": "PASSED", "evidence": ["E1"]}}]})

    def test_cli_mode_override_cannot_widen(self):
        self.setup_run("run-m1", {"mode": "REVIEW_ONLY"})
        rc, _, err = run_cli(self.root, "queue", "--run", "run-m1", "--mode", "FULL_REMEDIATION")
        self.assertEqual(rc, 1)
        self.assertIn("exceeds the authorized remediation mode REVIEW_ONLY", err)
        rc, _, _ = run_cli(self.root, "queue", "--run", "run-m1", "--mode", "SUGGEST_FIXES")
        self.assertEqual(rc, 0)

    def test_cli_selection_cannot_extend_authorized_selection(self):
        self.setup_run("run-m2", {"mode": "FIX_SELECTED", "selected": ["FUN-001"]})
        rc, _, err = run_cli(self.root, "queue", "--run", "run-m2", "--select", "FUN-001,FUN-009")
        self.assertEqual(rc, 1)
        self.assertIn("FUN-009", err)

    def test_responder_mode_beyond_contract_rejected(self):
        self.setup_run("run-m3", {"mode": "FIX_SELECTED", "selected": ["FUN-001"]})
        rc, _, err = self.put("run-m3", self.fix("run-m3", ["src/a.py"], mode="FULL_REMEDIATION"))
        self.assertEqual(rc, 1)
        self.assertIn("exceeds the authorized remediation mode", err)

    def test_unselected_finding_fix_rejected(self):
        self.setup_run("run-m4", {"mode": "FIX_SELECTED", "selected": ["FUN-001"]},
                       [finding("FUN-002", "qadozer-functional", fix_risk="LOW", location={"file": "src/a.py", "lines": "8"})])
        rc, _, err = self.put("run-m4", self.fix("run-m4", ["src/a.py"], fids=("FUN-002",)))
        self.assertEqual(rc, 1)
        self.assertIn("not in the authorized selection", err)

    def test_every_modified_file_is_checked(self):
        self.setup_run("run-m5", {"mode": "FIX_SELECTED", "selected": ["FUN-001"], "allowed_paths": ["src/a.py"]})
        rc, _, err = self.put("run-m5", self.fix("run-m5", ["src/a.py", "src/other.py", ".env"]))
        self.assertEqual(rc, 1)
        self.assertIn("'src/other.py' outside allowed_paths", err)
        self.assertIn("protected path '.env'", err)
        rc, _, err = self.put("run-m5", self.fix("run-m5", ["src/a.py"]))
        self.assertEqual(rc, 0, err)

    def test_protected_path_needs_explicit_approval(self):
        prot = finding("FUN-002", "qadozer-functional", fix_risk="LOW", location={"file": "src/dep.py"}, scope_relation="DEPENDENCY")
        self.setup_run("run-m6", {"mode": "FULL_REMEDIATION", "protected_paths": ["src/dep.py"]}, [prot])
        rc, _, err = self.put("run-m6", self.fix("run-m6", ["src/dep.py"], mode="FULL_REMEDIATION", fids=("FUN-002",)))
        self.assertEqual(rc, 1)
        self.assertIn("NEEDS_APPROVAL", err)
        self.setup_run("run-m7", {"mode": "FULL_REMEDIATION", "protected_paths": ["src/dep.py"], "approved": ["FUN-002"]}, [prot])
        rc, _, err = self.put("run-m7", self.fix("run-m7", ["src/dep.py"], mode="FULL_REMEDIATION", fids=("FUN-002",)))
        self.assertEqual(rc, 0, err)

    def test_attempts_and_cycles_bounded(self):
        self.setup_run("run-m8", {"mode": "FULL_REMEDIATION", "max_attempts_per_finding": 2, "max_cycles": 2})
        rc, _, err = self.put("run-m8", self.fix("run-m8", ["src/a.py"], mode="FULL_REMEDIATION", attempt=3))
        self.assertEqual(rc, 1)
        self.assertIn("exceeds max_attempts_per_finding", err)
        rc, _, err = self.put("run-m8", self.fix("run-m8", ["src/a.py"], mode="FULL_REMEDIATION", cycle=3))
        self.assertEqual(rc, 1)
        self.assertIn("exceeds max_cycles", err)


class TestWorkspaceProtection(Scoped):
    def setUp(self):
        super().setUp()
        git(self.root, "init", "-q")
        (self.root / ".git/info/exclude").write_text("/run-*.json\n")  # the test harness's own input files
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        (self.root / "src" / "a.py").write_text("x = 2  # developer's uncommitted work\n" * 6)

    def start(self, rid, rem):
        d = self.new_run(rid, self.plan(rid, remediation=rem))
        rc, _, err = self.put(rid, result(rid, "qadozer-functional", "A1", evidence=EV, findings=[
            finding("FUN-001", "qadozer-functional", fix_risk="LOW", location={"file": "src/a.py"})]))
        self.assertEqual(rc, 0, err)
        return d

    def fix(self, rid, files):
        return result(rid, "qadozer-responder", "R1", evidence=EV,
                      files_written=[{"path": f, "purpose": "APPLICATION_FIX"} for f in files],
                      remediation={"mode": "FIX_SELECTED", "cycle": 1, "fixes": [{
                          "finding_ids": ["FUN-001"], "attempt": 1, "files": files, "change_summary": "x",
                          "verification": {"method": "rerun", "status": "PASSED", "evidence": ["E1"]}}]})

    def test_baseline_and_private_permissions(self):
        d = self.start("run-w1", {"mode": "FIX_SELECTED", "selected": ["FUN-001"]})
        base = json.loads((d / "baseline.json").read_text())
        self.assertIn("src/a.py", base["dirty"])
        self.assertEqual(stat.S_IMODE(d.stat().st_mode), 0o700)
        self.assertIn("runs/", (self.root / ".qadozer/.gitignore").read_text())

    def test_dirty_developer_file_needs_snapshot_then_rollback_works(self):
        self.start("run-w2", {"mode": "FIX_SELECTED", "selected": ["FUN-001"]})
        rc, _, err = self.put("run-w2", self.fix("run-w2", ["src/a.py"]))
        self.assertEqual(rc, 1)
        self.assertIn("take `qdz snapshot`", err)
        rc, _, err = run_cli(self.root, "snapshot", "--run", "run-w2", "src/a.py")
        self.assertEqual(rc, 0, err)
        snap = self.root / ".qadozer/runs/run-w2/rollback/files/src/a.py.orig"
        self.assertEqual(stat.S_IMODE(snap.stat().st_mode), 0o600)
        (self.root / "src" / "a.py").write_text("x = 3  # fixed\n" * 6)
        rc, _, err = self.put("run-w2", self.fix("run-w2", ["src/a.py"]))
        self.assertEqual(rc, 0, err)
        rc, out, _ = run_cli(self.root, "rollback", "--run", "run-w2", "--finding", "FUN-001")
        self.assertIn("would restore src/a.py", out)
        rc, out, _ = run_cli(self.root, "rollback", "--run", "run-w2", "--finding", "FUN-001", "--yes")
        self.assertEqual(rc, 0)
        self.assertIn("developer's uncommitted work", (self.root / "src/a.py").read_text())

    def test_rollback_refuses_to_clobber_later_edits(self):
        self.start("run-w3", {"mode": "FIX_SELECTED", "selected": ["FUN-001"]})
        run_cli(self.root, "snapshot", "--run", "run-w3", "src/a.py")
        (self.root / "src" / "a.py").write_text("x = 3  # fixed\n" * 6)
        self.put("run-w3", self.fix("run-w3", ["src/a.py"]))
        (self.root / "src" / "a.py").write_text("x = 4  # developer edited after the fix\n")
        rc, out, _ = run_cli(self.root, "rollback", "--run", "run-w3", "--yes")
        self.assertEqual(rc, 1)
        self.assertIn("refused src/a.py", out)
        self.assertIn("x = 4", (self.root / "src/a.py").read_text())

    def test_changes_detects_undeclared_and_out_of_scope_edits(self):
        self.start("run-w4", {"mode": "FIX_SELECTED", "selected": ["FUN-001"]})
        run_cli(self.root, "snapshot", "--run", "run-w4", "src/a.py")
        (self.root / "src" / "a.py").write_text("x = 3\n" * 6)
        self.put("run-w4", self.fix("run-w4", ["src/a.py"]))
        rc, out, _ = run_cli(self.root, "changes", "--run", "run-w4")
        self.assertEqual(rc, 0, out)
        self.assertIn("MODIFIED_DEVELOPER_CHANGE", out)
        (self.root / "src" / "other.py").write_text("sneaky = True\n")
        rc, out, _ = run_cli(self.root, "changes", "--run", "run-w4")
        self.assertEqual(rc, 1)
        self.assertIn("src/other.py: undeclared modification", out)

    def test_fix_that_restores_committed_version(self):
        self.start("run-w6", {"mode": "FIX_SELECTED", "selected": ["FUN-001"]})
        run_cli(self.root, "snapshot", "--run", "run-w6", "src/a.py")
        git(self.root, "checkout", "--", "src/a.py")  # the fix undoes the developer's buggy edit
        rc, _, err = self.put("run-w6", self.fix("run-w6", ["src/a.py"]))
        self.assertEqual(rc, 0, err)
        rc, out, _ = run_cli(self.root, "changes", "--run", "run-w6")
        self.assertEqual(rc, 0, out)
        self.assertIn("restored the committed version", out)

    def test_undeclared_revert_of_developer_change_is_an_error(self):
        self.start("run-w7", {"mode": "REVIEW_ONLY"})
        git(self.root, "checkout", "--", "src/a.py")
        rc, out, _ = run_cli(self.root, "changes", "--run", "run-w7")
        self.assertEqual(rc, 1)
        self.assertIn("undeclared modification (REVERTED_DEVELOPER_CHANGE)", out)

    def test_tracked_runtime_artifacts_flagged(self):
        self.start("run-w5", {"mode": "REVIEW_ONLY"})
        git(self.root, "add", "-f", ".qadozer/runs/run-w5/qep.json")
        rc, out, _ = run_cli(self.root, "changes", "--run", "run-w5")
        self.assertEqual(rc, 1)
        self.assertIn("tracked by git", out)


# --------------------------------------------------------------------------- 4. automatic reporting


class TestAutoReports(Workspace):
    def plan(self, rid, **rep):
        return qep(rid, [asg("A1", "qadozer-functional"), asg("A2", "qadozer-security"),
                         asg("A3", "qadozer-e2e", depends_on=[{"assignment": "A1", "gate": "functional"}])],
                   reporting=rep or None) if rep else qep(rid, [asg("A1", "qadozer-functional"), asg("A2", "qadozer-security"),
                                                                asg("A3", "qadozer-e2e", depends_on=[{"assignment": "A1", "gate": "functional"}])])

    def events(self, rid):
        return [json.loads(x) for x in (self.root / f".qadozer/runs/{rid}/events.jsonl").read_text().splitlines()]

    def test_batch_and_review_reports_fire_once(self):
        self.new_run("run-a1", self.plan("run-a1"))
        _, out, _ = self.put("run-a1", result("run-a1", "qadozer-functional", "A1", readiness=[{"gate": "functional", "status": "PASSED"}]))
        self.assertNotIn("auto-report", out)  # batch (A1, A2) not complete; per-skill reports off by default
        _, out, _ = self.put("run-a1", result("run-a1", "qadozer-security", "A2"))
        self.assertIn("auto-report (batch)", out)
        _, out, _ = self.put("run-a1", result("run-a1", "qadozer-e2e", "A3"))
        self.assertEqual(out.count("auto-report"), 1)  # batch 2 + review merged into one report
        self.assertIn("batch+review", out)
        _, out, _ = run_cli(self.root, "status", "--run", "run-a1")
        self.assertEqual(sum(1 for e in self.events("run-a1") if e["event"] == "auto_report"), 2)

    def test_per_skill_reports_and_export_on_completion(self):
        self.new_run("run-a2", self.plan("run-a2", auto_reports={"skill": True, "batch": False}, export_path="docs/qa/report.md"))
        _, out, _ = self.put("run-a2", result("run-a2", "qadozer-functional", "A1", readiness=[{"gate": "functional", "status": "PASSED"}]))
        self.assertIn("auto-report (skill)", out)
        self.assertFalse((self.root / "docs/qa/report.md").exists())
        self.put("run-a2", result("run-a2", "qadozer-security", "A2"))
        _, out, _ = self.put("run-a2", result("run-a2", "qadozer-e2e", "A3"))
        self.assertIn("exported docs/qa/report.md", out)
        self.assertIn("QADozer", (self.root / "docs/qa/report.md").read_text())

    def test_rerun_after_remediation_refreshes_final_report(self):
        q = qep("run-ar", [asg("A1", "qadozer-functional")])
        self.new_run("run-ar", q)
        r = result("run-ar", "qadozer-functional", "A1", evidence=EV, readiness=[{"gate": "functional", "status": "FAILED"}],
                   findings=[finding("FUN-001", "qadozer-functional", location={"file": "src/a.py"})])
        self.put("run-ar", r)
        self.put("run-ar", dict(r, readiness=[{"gate": "functional", "status": "PASSED"}], findings=[]))  # delta rerun
        reports = sorted((self.root / ".qadozer/runs/run-ar/reports").glob("report-r*.md"))
        self.assertEqual(len(reports), 2)
        self.assertNotIn("Verdict: FAIL", reports[-1].read_text())

    def test_result_templates_are_valid_when_filled(self):
        for sk in ("qadozer-functional", "qadozer-security", "qadozer-architecture", "qadozer-performance",
                   "qadozer-e2e", "qadozer-responder"):
            r = json.loads(json.dumps(qdz.result_template(sk, "run-t", "A1")).replace("<X001-xxxx>", "X001-abcd")
                           .replace("<FUN-001>", "FUN-001").replace("<the authorized mode>", "FIX_SELECTED")
                           .replace("<TARGETED|FULL_SUITE|BROADER|NO_TESTS from qdz delta>", "TARGETED"))
            errs, _ = qdz.validate_doc("result", r)
            self.assertEqual(errs, [], sk)

    def test_auto_reports_can_be_disabled(self):
        self.new_run("run-a3", self.plan("run-a3"))
        (self.root / ".qadozer/config.json").write_text(json.dumps({"reporting": {"auto": False}}))
        for aid, sk in (("A1", "qadozer-functional"), ("A2", "qadozer-security"), ("A3", "qadozer-e2e")):
            _, out, _ = self.put("run-a3", result("run-a3", sk, aid, readiness=[{"gate": "functional", "status": "PASSED"}] if aid == "A1" else []))
            self.assertNotIn("auto-report", out)


if __name__ == "__main__":
    unittest.main()
