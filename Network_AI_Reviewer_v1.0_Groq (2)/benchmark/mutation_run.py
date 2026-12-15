"""Offline negative testing with deliberate defects; no LLM score involved."""
import csv,json,time
from pathlib import Path
from .mutations import MUTATIONS,fixture
from .acceptance import run_checks
from network_reviewer.reviewer import review
from network_reviewer.contracts import RunnerReport,patch_digest

def run(output):
    root=Path(output); root.mkdir(parents=True,exist_ok=True)
    records=[]; leak_detected=False
    for name in list(MUTATIONS)+["revision_after_review"]:
        start=time.perf_counter()
        corrected=name=="revision_after_review"
        target="no_time_leakage" if corrected else name
        candidate,file,diff=fixture(target,corrected)
        checks=run_checks(candidate)
        failed=[c.name for c in checks if not c.passed]
        report=RunnerReport(f"mutation-{name}",patch_digest(diff),"trusted_demo",int(bool(failed)),checks,actual_run=True)
        result=review(task=name,criteria=["mandatory checks"],diff=diff,changed_files=(file,),allowed_files={file},
                      report=report,llm=lambda _:{"status":"approved","issues":[]},live_llm=False)
        success=(not failed and leak_detected and result.status!="approved") if corrected else target in failed and result.status!="approved"
        if name=="no_time_leakage": leak_detected=success
        records.append(dict(task=name,passed=success,expected="all pass after correction" if corrected else target,
                            observed_failures=";".join(failed),review_status=result.status,
                            iterations=2 if corrected else 1,elapsed_ms=round((time.perf_counter()-start)*1000,3)))
    with (root/"mutation_results.csv").open("w",encoding="utf-8",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(records[0])); writer.writeheader(); writer.writerows(records)
    summary={"mode":"offline_mutation_test","tasks":len(records),"passed":sum(r["passed"] for r in records),
             "production_approval":False,"llm_mode":"stub"}
    (root/"mutation_summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(json.dumps(summary))
    return int(summary["passed"]!=summary["tasks"])

if __name__=="__main__":
    import sys
    raise SystemExit(run(sys.argv[1] if len(sys.argv)>1 else "results"))
