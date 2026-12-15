import unittest
import json
from pathlib import Path
from dataclasses import replace
from network_reviewer import reference
from network_reviewer.contracts import RunnerReport,patch_digest
from network_reviewer.reviewer import review
from benchmark.acceptance import run_checks
from benchmark.run import GOOD_DIFF, demo_cycle

class ReviewerTests(unittest.TestCase):
    def setUp(self):
        # Fabricated report only for unit-testing control flow, not a live run.
        self.report=RunnerReport("unit-test",patch_digest(GOOD_DIFF),"isolated",0,
                                 run_checks(reference),metrics={"forecast":json.loads(Path("results/summary.json").read_text())["forecast_fixture"],"simulation":json.loads(Path("results/summary.json").read_text())["simulation_fixture"]},actual_run=True)
    def call(self,report=None,**kwargs):
        args=dict(task="test",criteria=["past only"],diff=GOOD_DIFF,
                  changed_files=("features.py",),allowed_files={"features.py"},
                  report=report or self.report,llm=lambda _:{"status":"approved","issues":[]},
                  live_llm=True)
        args.update(kwargs); return review(**args)
    def test_pass_control_flow(self):
        self.assertEqual(self.call().status,"approved")
    def test_failed_mandatory(self):
        checks=self.report.checks
        r=replace(self.report,checks=(replace(checks[0],passed=False,detail="bad"),)+checks[1:])
        self.assertNotEqual(self.call(r).status,"approved")
    def test_missing_check(self):
        self.assertNotEqual(self.call(replace(self.report,checks=self.report.checks[1:])).status,"approved")
    def test_duplicate_check(self):
        self.assertEqual(self.call(replace(self.report,checks=self.report.checks+self.report.checks[:1])).status,"rejected")
    def test_not_isolated(self):
        self.assertNotEqual(self.call(replace(self.report,execution="trusted_demo")).status,"approved")
    def test_no_actual_run(self):
        self.assertNotEqual(self.call(replace(self.report,actual_run=False)).status,"approved")
    def test_missing_metrics(self):
        self.assertNotEqual(self.call(replace(self.report,metrics={})).status,"approved")
    def test_bad_exit(self):
        self.assertNotEqual(self.call(replace(self.report,exit_code=1)).status,"approved")
    def test_wrong_hash(self):
        self.assertEqual(self.call(replace(self.report,diff_sha256="wrong")).status,"rejected")
    def test_protected(self):
        self.assertEqual(self.call(changed_files=("tests/test.py",),allowed_files={"tests/test.py"}).status,"rejected")
    def test_unauthorized(self):
        self.assertEqual(self.call(allowed_files=set()).status,"rejected")
    def test_no_llm(self):
        self.assertNotEqual(self.call(llm=None).status,"approved")
    def test_stub(self):
        self.assertNotEqual(self.call(live_llm=False).status,"approved")
    def test_invalid_llm(self):
        self.assertNotEqual(self.call(llm=lambda _:{"status":"approved","issues":"none"}).status,"approved")
    def test_llm_finding(self):
        self.assertEqual(self.call(llm=lambda _:{"status":"approved","issues":[{"file":"features.py","severity":"high","description":"Fix lag"}]}).status,"changes_requested")
    def test_repair(self):
        ok,result=demo_cycle(); self.assertTrue(ok); self.assertEqual(result["iterations"],2)
    def test_no_false_approval_on_demo(self):
        self.assertNotEqual(demo_cycle()[1]["status"],"approved")

if __name__=="__main__": unittest.main()

class PreflightTests(unittest.TestCase):
    def test_runner_not_called_for_bad_path(self):
        from network_reviewer.orchestrator import review_cycle,Patch
        calls=[]
        result=review_cycle(task="x",criteria=[],allowed_files=set(),
                            developer=lambda *_: Patch(GOOD_DIFF,("features.py",)),
                            runner=lambda p:calls.append(p),llm=None)
        self.assertEqual(result["status"],"rejected")
        self.assertFalse(calls)
