"""Integration entry point. The caller owns task state and trusted Runner."""
from dataclasses import dataclass
from .reviewer import review, validate_patch
from .contracts import RunnerReport, patch_digest

@dataclass(frozen=True)
class Patch:
    diff: str
    changed_files: tuple[str,...]
    summary: str=""

def review_cycle(*, task, criteria, allowed_files, developer, runner, llm, live_llm=False,
                 max_revisions=2):
    if not isinstance(max_revisions,int) or not 0<=max_revisions<=2:
        raise ValueError("at most two revisions")
    trace=[]; comments=[]
    for iteration in range(max_revisions+1):
        patch=developer(task,criteria,comments)
        _, blocked=validate_patch(patch.diff,patch.changed_files,allowed_files)
        report=(RunnerReport("",patch_digest(patch.diff),"not_run",1,()) if blocked else runner(patch))
        result=review(task=task,criteria=criteria,diff=patch.diff,
                      changed_files=patch.changed_files,allowed_files=allowed_files,
                      report=report,llm=None if blocked else llm,live_llm=live_llm)
        trace.append({"iteration":iteration,"patch_summary":patch.summary,"review":result.to_dict()})
        if result.status in ("approved","rejected"):
            break
        comments=result.required_changes
    return {"status":result.status,"iterations":len(trace),"trace":trace}
