"""Real Groq requests on fixed synthetic regressions; independent results stay separate.
No team integration and no untrusted code execution."""
import csv,json,time
from pathlib import Path
from dataclasses import asdict
from network_reviewer.contracts import RunnerReport,patch_digest
from network_reviewer.reviewer import review
from .acceptance import run_checks
from .mutations import MUTATIONS,fixture

def run_live(output,client,limit=15):
    if not 1<=limit<=15: raise ValueError("invalid limit")
    root=Path(output); root.mkdir(parents=True,exist_ok=True)
    records=[]; trace=[]
    fields=["task","independent_pass","llm_completed","llm_reported_file","review_status","failed_checks","iterations","elapsed_ms","detail"]
    def persist():
        with (root/"live_results.csv").open("w",encoding="utf-8",newline="") as f:
            w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(records)
        (root/"trace.json").write_text(json.dumps(trace,ensure_ascii=False,indent=2),encoding="utf-8")
        data={"mode":"live_llm_trusted_fixture","requested":limit,"completed_tasks":len(records),
              "independent_pass":sum(r["independent_pass"] for r in records),
              "llm_completed":sum(r["llm_completed"] for r in records),
              "llm_reported_file":sum(r["llm_reported_file"] for r in records),
              "api_attempts":len(client.stats),"http_successes":sum(s["outcome"]=="success" for s in client.stats),
              "api_telemetry":client.stats,"production_approval":False}
        (root/"summary.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
        return data
    leakage_result=None
    for name in list(MUTATIONS)+["revision_after_review"]:
        if len(records)>=limit: break
        start=time.perf_counter()
        corrected=name=="revision_after_review"
        target="no_time_leakage" if corrected else name
        candidate,file,diff=fixture(target,corrected)
        checks=run_checks(candidate)
        failed=[c.name for c in checks if not c.passed]
        report=RunnerReport(f"trusted-live-{len(records)+1}",patch_digest(diff),"trusted_demo",
                            int(bool(failed)),checks,actual_run=True)
        result=review(task=f"Independent fixture: {name}",criteria=["detect regression; preserve fixed mandatory checks"],
                      diff=diff,changed_files=(file,),allowed_files={file},report=report,
                      llm=client,live_llm=True)
        converted=result.to_dict()
        trace.append({"task":name,"diff":diff,"review":converted})
        independent=(not failed and leakage_result is True and result.status!="approved") if corrected else (
            target in failed and result.status!="approved")
        # Mark whether LLM gave a concrete finding about the modified file;
        # use its own issues, not the deterministic gate's copied issues.
        completed=result.evidence["llm_mode"]=="live"
        llm_issues=result.evidence.get("llm_issues",[])
        relevant=completed and any(x.get("file")==file for x in llm_issues)
        if name=="no_time_leakage": leakage_result=independent
        records.append(dict(task=name,independent_pass=independent,llm_completed=completed,
                            llm_reported_file=relevant,review_status=result.status,
                            failed_checks=";".join(failed),iterations=2 if corrected else 1,
                            elapsed_ms=round((time.perf_counter()-start)*1000,3),
                            detail="local correction verified; production approval withheld" if corrected else "expected defect detected" if independent else "expected defect not detected"))
        persist()
        print(f"{len(records)}/{limit} {name}: tests={independent}, llm={completed}",flush=True)
        # Stop on authentication or other non-retryable error instead of burning quota.
        if not completed:
            break
    data=persist()
    return int(data["completed_tasks"]!=limit or data["independent_pass"]!=limit or data["llm_completed"]!=limit)
