"""Hard gates are authoritative; LLM can only strengthen, never waive them."""
from dataclasses import asdict
from pathlib import PurePosixPath
from .contracts import Check, Issue, MANDATORY, ReviewResult, RunnerReport, patch_digest

def safe_path(path):
    if not isinstance(path,str) or not path or "\\" in path:
        return False
    p=PurePosixPath(path)
    return not p.is_absolute() and ".." not in p.parts and ":" not in path

def validate_patch(diff, changed_files, allowed_files):
    issues=[]
    fatal=False
    def add(file,severity,desc):
        issues.append(Issue(file,severity,desc))
    if not diff.strip() or not changed_files:
        add("diff","critical","Пустой diff или список изменённых файлов."); fatal=True
    # Only explicit allow-list. Independent controls must never be writable.
    protected=("tests/","benchmark/","network_reviewer/","fixtures/",".git/")
    for path in changed_files:
        if not safe_path(path) or path not in allowed_files or path.startswith(protected):
            add("diff","critical",f"Недопустимый путь изменения: {path!r}"); fatal=True
    # Git diff ordinary paths, fail closed for unsupported/ambiguous path syntax.
    import re
    headers=[line for line in diff.splitlines() if line.startswith("diff --git ")]
    diff_paths=set()
    for h in headers:
        m=re.fullmatch(r"diff --git a/([^\s]+) b/([^\s]+)",h)
        if not m:
            add("diff","critical","Неподдерживаемый заголовок diff."); fatal=True
            continue
        diff_paths.update(m.groups())
    if diff_paths != set(changed_files):
        add("diff","critical","Файлы в diff не совпадают со списком changed_files."); fatal=True
    return issues, fatal

def review(*, task, criteria, diff, changed_files, allowed_files, report: RunnerReport,
           llm=None, live_llm=False):
    issues,fatal=validate_patch(diff,changed_files,allowed_files)
    def add(file,severity,desc):
        issues.append(Issue(file,severity,desc))
    if report.diff_sha256 != patch_digest(diff):
        add("runner","critical","Отчёт Runner относится к другому diff."); fatal=True
    if not report.run_id or not report.actual_run or report.execution != "isolated":
        add("runner","high","Нет подтверждённого фактического запуска в изоляции.")
    if report.exit_code != 0:
        add("runner","high",f"Runner завершился с кодом {report.exit_code}.")
    checks={}
    for c in report.checks:
        if c.name in checks:
            add("runner","critical",f"Дублирующийся результат теста: {c.name}."); fatal=True
        checks[c.name]=c
        if c.passed is not True:
            add(c.file,"high",f"{c.name}: {c.detail}")
    for name in MANDATORY:
        if name not in checks:
            add("runner","high",f"Нет обязательного результата: {name}.")
    # Metrics are required for an isolated run; runner must derive them from paired
    # held-out predictions, never from an LLM score. Targets are disclosed, not
    # silently recast as achieved; a regression requires a change.
    if report.execution == "isolated":
        try:
            from math import isfinite, isclose
            comparison=report.metrics["forecast"]
            sim=report.metrics["simulation"]
            for horizon in (15,30,60):
                def metric_group(which):
                    groups=comparison[which]["by_horizon"]
                    return groups[horizon] if horizon in groups else groups[str(horizon)]
                model,base=metric_group("model"),metric_group("baseline")
                for group in (model,base):
                    counts=[group[k] for k in ("tp","fp","fn","tn")]
                    if any(type(n) is not int or n<0 for n in counts) or sum(counts)!=group["n"] or group["n"]<=0:
                        raise ValueError("invalid confusion counts")
                    for key,denom in (("recall",group["tp"]+group["fn"]),("precision",group["tp"]+group["fp"])):
                        expected=group["tp"]/denom if denom else None
                        value=group[key]
                        if (expected is None and value is not None) or (expected is not None and (value is None or not isclose(expected,value))):
                            raise ValueError("inconsistent metric")
                    if not isfinite(group["mae_load_pct"]) or group["mae_load_pct"]<0:
                        raise ValueError("invalid MAE")
                if model["n"]!=base["n"] or model["tp"]+model["fn"]!=base["tp"]+base["fn"]:
                    raise ValueError("unpaired evaluation")
                if model["mae_load_pct"]>base["mae_load_pct"]+1e-8:
                    add("model.py","medium",f"{horizon} min: MAE worse than baseline.")
                for key,target in (("recall",.90),("precision",.80)):
                    v=model[key]
                    if v is None or v<target:
                        add("model.py","low",f"{horizon} min: target {key} {target:.0%} not met or undefined.")
            before,after=sim["before_overloaded_station_minutes"],sim["after_overloaded_station_minutes"]
            if not all(isfinite(x) and x>=0 for x in (before,after)):
                raise ValueError("invalid simulation counts")
            expected=(before-after)/before if before else None
            if (expected is None and sim["reduction"] is not None) or (expected is not None and (sim["reduction"] is None or not isclose(expected,sim["reduction"]))):
                raise ValueError("inconsistent reduction")
            if expected is None or expected<.30:
                add("simulator.py","low","Simulation reduction target not met or undefined.")
        except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
            add("runner","high","Нет валидных фактических метрик holdout/baseline/симуляции.")
    evidence={"run_id":report.run_id,"execution":report.execution,"actual_run":report.actual_run,
              "diff_sha256":report.diff_sha256,"exit_code":report.exit_code,
              "checks":[asdict(c) for c in report.checks],"metrics":report.metrics,
              "artifacts":list(report.artifacts),"llm_mode":"not_run"}
    llm_status=None
    if fatal:
        add("reviewer","high","Патч или отчет отклонен до вызова LLM.")
    elif llm is None:
        add("reviewer","high","LLM-ревью не выполнено.")
    elif len(diff.encode())>150_000:
        add("diff","high","Diff превышает лимит ревью; разбейте изменения.")
    else:
        try:
            result=llm({"task":task,"criteria":criteria,"diff":diff,"runner":evidence})
            if not isinstance(result,dict) or result.get("status") not in ("approved","changes_requested","rejected"):
                raise ValueError("invalid status")
            if not isinstance(result.get("issues"),list) or len(result["issues"])>100:
                raise ValueError("invalid issues")
            parsed=[]
            for item in result["issues"]:
                if not isinstance(item,dict) or item.get("severity") not in ("critical","high","medium","low"):
                    raise ValueError("invalid severity")
                if not safe_path(item.get("file")) or not isinstance(item.get("description"),str) or not item["description"].strip():
                    raise ValueError("invalid issue")
                parsed.append(Issue(item["file"],item["severity"],item["description"][:2000]))
            issues.extend(parsed); llm_status=result["status"]
            evidence["llm_mode"]="live" if live_llm else "demo"
            evidence["llm_status"]=llm_status
            evidence["llm_issues"]=[asdict(i) for i in parsed]
            if not live_llm:
                add("reviewer","high","Демонстрационный ответ не заменяет реальный вызов LLM.")
            if llm_status != "approved" and not parsed:
                add("reviewer","high","LLM запросил исправления без конкретных замечаний; требуется повторное ревью.")
        except Exception as exc:
            add("reviewer","high",f"LLM-ревью не выполнено: {type(exc).__name__}.")
            evidence["llm_mode"]="error"
            evidence["llm_error"]=getattr(exc,"category",type(exc).__name__)
    status="rejected" if fatal or llm_status=="rejected" else (
        "changes_requested" if llm_status!="approved" or any(i.severity in ("critical","high","medium") for i in issues) else "approved")
    return ReviewResult(status,issues,[f"{i.file}: {i.description}" for i in issues if i.severity!="low"],evidence)
