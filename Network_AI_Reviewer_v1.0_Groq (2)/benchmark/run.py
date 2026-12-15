"""Run benchmark on the bundled trusted demo. No claim of live team integration."""
import csv,json,time
from pathlib import Path
from types import SimpleNamespace
from dataclasses import asdict
from network_reviewer import reference
from network_reviewer.contracts import RunnerReport,patch_digest
from network_reviewer.orchestrator import Patch,review_cycle
from network_reviewer.metrics import simulation_metrics
from network_reviewer.evaluation import compare_holdout
from benchmark.acceptance import run_checks, stations, H, T

GOOD_DIFF="diff --git a/features.py b/features.py\n--- a/features.py\n+++ b/features.py\n@@ -1 +1 @@\n-return mean(all_rows)\n+return mean(known_rows)\n"
BAD_DIFF=GOOD_DIFF.replace("+return mean(known_rows)","+return mean(all_rows)")
def bad_features(history,cutoff):
    return reference.features(history,"2026-01-01T10:05:00+00:00")
bad=SimpleNamespace(**{name:getattr(reference,name) for name in ("clean","features","baseline","forecast","simulate")})
bad.features=bad_features

def demo_llm(_):
    return {"status":"approved","issues":[]}

def demo_cycle():
    """Fixture correction: two pre-authored alternatives, no untrusted execution.
    Deliberately use a permissive LLM stub to verify the hard gate.
    """
    attempts=[]
    def developer(task,criteria,comments):
        attempts.append(comments)
        # Second attempt only after explicit defect feedback.
        corrected=any("no_time_leakage" in x for x in comments)
        return Patch(GOOD_DIFF if corrected else BAD_DIFF,("features.py",),
                     "fixture corrected" if corrected else "fixture with leakage")
    def runner(p):
        candidate=reference if p.diff==GOOD_DIFF else bad
        checks=run_checks(candidate)
        return RunnerReport(f"demo-{len(attempts)}",patch_digest(p.diff),"trusted_demo",
                            int(not all(x.passed for x in checks)),checks,actual_run=True)
    result=review_cycle(task="Fix time leakage",criteria=["past only"],allowed_files={"features.py"},
                        developer=developer,runner=runner,llm=demo_llm,max_revisions=1)
    first,second=result["trace"]
    f=first["review"]; s=second["review"]
    ok=(f["status"]=="changes_requested" and any(not x["passed"] and x["name"]=="no_time_leakage" for x in f["evidence"]["checks"])
        and all(x["passed"] for x in s["evidence"]["checks"])
        and s["status"]!="approved" and any("no_time_leakage" in x for x in attempts[1]))
    return ok,result

def run(output):
    output=Path(output); output.mkdir(parents=True,exist_ok=True)
    checks=run_checks(reference)
    started=time.perf_counter(); passed,cycle=demo_cycle(); duration=(time.perf_counter()-started)*1000
    # 14 named benchmark tasks + iterative correction. capacity/link gate is included
    # in demand conservation task and separately visible in raw checks.
    rows=[]
    for c in checks:
        if c.name=="capacity_and_links": continue
        row=dict(task=c.name,passed=c.passed,detail=c.detail,iterations=1,elapsed_ms=c.elapsed_ms)
        if c.name=="demand_conservation":
            cap=next(x for x in checks if x.name=="capacity_and_links")
            row.update(passed=c.passed and cap.passed,detail=c.detail+"; capacity_and_links: "+cap.detail,
                       elapsed_ms=c.elapsed_ms+cap.elapsed_ms)
        rows.append(row)
    rows.append(dict(task="revision_after_review",passed=passed,detail="first defect rejected; corrected fixture passes all deterministic checks; live approval withheld",iterations=cycle["iterations"],elapsed_ms=duration))
    with (output/"results.csv").open("w",encoding="utf-8",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    # Actual numeric metrics on small synthetic holdout fixture, not team ML performance.
    observations=[]
    for h in (15,30,60):
        for i,(historical,actual) in enumerate([(90,110),(120,125),(70,75),(110,80)]):
            history=[{**H[0],"demand_mbps":historical}]
            pred=reference.forecast(history,T,"A",100,h)
            observations.append(dict(station_id=f"A{i}",forecast_at=pred["forecast_at"],horizon_min=h,
                                     actual_load_pct=actual,predicted_load_pct=pred["predicted_load_pct"],
                                     baseline_load_pct=reference.baseline(history,T),issued_at=T,split="test"))
    sim=reference.simulate(stations(),[("A","B",50)])
    summary={"mode":"trusted_reference_demo","task_count":len(rows),"passed":sum(r["passed"] for r in rows),
             "elapsed_ms":sum(r["elapsed_ms"] for r in rows),"forecast_fixture":compare_holdout(observations),
             "simulation_fixture":simulation_metrics([sim["before"]],[sim["after"]]),
             "raw_checks":[asdict(c) for c in checks],"live_approval":False}
    (output/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    (output/"revision_trace.json").write_text(json.dumps(cycle,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:summary[k] for k in ("mode","task_count","passed","live_approval")}))
    return 0 if all(r["passed"] for r in rows) else 1

if __name__=="__main__":
    import sys
    raise SystemExit(run(sys.argv[1] if len(sys.argv)>1 else "results"))
