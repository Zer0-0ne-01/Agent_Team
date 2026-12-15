"""Metric definitions; undefined denominators are represented by None."""
from math import isfinite

def ratio(a, b):
    return a / b if b else None

def forecast_metrics(rows, threshold_pct=100.0):
    """Rows: station_id, forecast_at, horizon_min, actual_load_pct, predicted_load_pct.
    Only finite loads on available stations are passed by the trusted evaluator.
    Results separated by horizon; strict > threshold.
    """
    if not isfinite(threshold_pct) or threshold_pct < 0:
        raise ValueError("invalid threshold")
    groups = {}
    seen = set()
    for r in rows:
        key = (r["station_id"], r["forecast_at"], r["horizon_min"])
        if key in seen:
            raise ValueError("duplicate observation")
        seen.add(key)
        h = r["horizon_min"]
        if h not in (15, 30, 60):
            raise ValueError("invalid horizon")
        a, p = float(r["actual_load_pct"]), float(r["predicted_load_pct"])
        if not all(isfinite(x) and x >= 0 for x in (a, p)):
            raise ValueError("nonfinite or negative load")
        g = groups.setdefault(h, dict(tp=0, fp=0, fn=0, tn=0, absolute_error=0., n=0))
        g[("t" if (a > threshold_pct) == (p > threshold_pct) else "f") + ("p" if p > threshold_pct else "n")] += 1
        g["absolute_error"] += abs(a-p); g["n"] += 1
    for g in groups.values():
        g.update(recall=ratio(g["tp"], g["tp"]+g["fn"]),
                 precision=ratio(g["tp"],g["tp"]+g["fp"]),
                 mae_load_pct=ratio(g["absolute_error"],g["n"]),
                 false_alarm_rate=ratio(g["fp"],g["fp"]+g["tn"]))
    return {"threshold_pct": threshold_pct, "by_horizon": groups}

def simulation_metrics(before, after, interval_min=5):
    """Inputs are lists of per-step dictionaries with demand, served, capacity per station."""
    if len(before) != len(after) or not before or interval_min <= 0:
        raise ValueError("scenarios must share a nonempty timeline")
    def aggregate(steps):
        overloaded = unmet = 0.
        for step in steps:
            for s in step.values():
                d,c,v = map(float,(s["demand"],s["capacity"],s["served"]))
                if not all(isfinite(x) and x >= 0 for x in (d,c,v)) or v > min(d,c)+1e-8:
                    raise ValueError("invalid capacity or served traffic")
                overloaded += interval_min * (d > c)
                unmet += interval_min * (d-v)
        return overloaded, unmet
    for a,b in zip(before, after):
        if a.keys() != b.keys() or abs(sum(x["demand"] for x in a.values())-sum(x["demand"] for x in b.values())) > 1e-7:
            raise ValueError("demand conservation violated")
        if any(a[k]["capacity"] != b[k]["capacity"] for k in a):
            raise ValueError("capacity changed")
    x,u=aggregate(before); y,v=aggregate(after)
    return dict(before_overloaded_station_minutes=x,after_overloaded_station_minutes=y,
                reduction=ratio(x-y,x),before_unmet_mbps_minutes=u,after_unmet_mbps_minutes=v)
