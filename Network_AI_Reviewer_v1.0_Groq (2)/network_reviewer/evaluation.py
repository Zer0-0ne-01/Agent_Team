"""Trusted evaluation of paired forecasts on the same held-out observations."""
from datetime import timedelta
from .reference import utc
from .metrics import forecast_metrics

def audit_split(rows):
    """rows: split, issued_at, horizon_min. Targets of earlier split must precede
    the first issue timestamp of the next split; timestamps must be UTC-aware."""
    ranges={}
    for row in rows:
        split=row["split"]
        if split not in ("train","validation","test"): raise ValueError("unknown split")
        issue=utc(row["issued_at"]); h=row["horizon_min"]
        if h not in (15,30,60): raise ValueError("invalid horizon")
        target=issue+timedelta(minutes=h)
        ranges.setdefault(split,[]).append((issue,target))
    for a,b in (("train","validation"),("validation","test")):
        if not ranges.get(a) or not ranges.get(b):
            raise ValueError("missing split")
        if max(x[1] for x in ranges[a])>=min(x[0] for x in ranges[b]):
            raise ValueError(f"overlapping target horizons at {a}/{b}")
    return {k:len(v) for k,v in ranges.items()}

def compare_holdout(rows, threshold_pct=100):
    """Each row contains both model and baseline predictions, same target and actual.
    Warning lead is measured for true overload predictions on target timestamps;
    it is not proof of first alarm before onset of a continuous event."""
    rows=list(rows)
    if not rows: raise ValueError("no holdout observations")
    model=[]; baseline=[]; leads=[]
    for r in rows:
        if r.get("split")!="test": raise ValueError("non-test observation")
        issued,target=utc(r["issued_at"]),utc(r["forecast_at"])
        if target-issued!=timedelta(minutes=r["horizon_min"]): raise ValueError("target/horizon mismatch")
        if r["station_id"]=="" : raise ValueError("empty station")
        common={k:r[k] for k in ("station_id","forecast_at","horizon_min","actual_load_pct")}
        model.append({**common,"predicted_load_pct":r["predicted_load_pct"]})
        baseline.append({**common,"predicted_load_pct":r["baseline_load_pct"]})
        if r["actual_load_pct"]>threshold_pct and r["predicted_load_pct"]>85:
            leads.append(r["horizon_min"])
    a=forecast_metrics(model,threshold_pct); b=forecast_metrics(baseline,threshold_pct)
    delta={h:b["by_horizon"][h]["mae_load_pct"]-v["mae_load_pct"] for h,v in a["by_horizon"].items()}
    return {"model":a,"baseline":b,"mae_improvement_pct_points":delta,
            "true_target_warning_lead_minutes":min(leads) if leads else None}
