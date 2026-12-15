"""Small trusted reference candidate solely for demonstrable acceptance fixtures.
Not a replacement for the team's ML Engineer or simulator."""
from datetime import datetime, timezone, timedelta
from math import isfinite

def utc(value):
    dt=datetime.fromisoformat(value.replace("Z","+00:00"))
    if dt.tzinfo is None: raise ValueError("timezone required")
    return dt.astimezone(timezone.utc)

def clean(rows):
    by_key={}
    for row in rows:
        try:
            if row["unit"]!="Mbps" or not row["station_id"]: raise ValueError
            demand=float(row["demand_mbps"])
            if not isfinite(demand) or demand<0: raise ValueError
            t=utc(row["timestamp"])
        except (ValueError,TypeError,KeyError,AttributeError):
            continue
        key=(t,row["station_id"])
        value={**row,"timestamp":t.isoformat(),"demand_mbps":demand}
        if key in by_key and by_key[key]!=value: raise ValueError("conflicting duplicate")
        by_key[key]=value
    return [by_key[k] for k in sorted(by_key)]

def features(history, cutoff):
    t=utc(cutoff)
    past=sorted((r for r in history if utc(r["timestamp"])<=t),key=lambda r:utc(r["timestamp"]))
    if not past: raise ValueError("no history")
    values=[float(r["demand_mbps"]) for r in past]
    return {"lag_1":values[-1],"rolling_mean":sum(values[-3:])/len(values[-3:])}

def baseline(history, cutoff):
    return features(history,cutoff)["lag_1"]

def forecast(history, cutoff, station_id, capacity, horizon, known_events=()):
    if horizon not in (15,30,60): raise ValueError("invalid horizon")
    t=utc(cutoff)
    eligible=[r for r in history if r["station_id"]==station_id]
    f=features(eligible,cutoff)
    target=t+timedelta(minutes=horizon)
    estimate=max(0.,f["lag_1"])
    for e in known_events:
        if e["station_id"]==station_id and utc(e["known_at"])<=t and utc(e["start_at"])<=target<utc(e["end_at"]):
            estimate+=e["extra_demand_mbps"]
    load=estimate/capacity*100 if capacity>0 else None
    return dict(station_id=station_id,forecast_at=target.isoformat(),horizon_min=horizon,
                predicted_demand_mbps=estimate,predicted_load_pct=load,
                risk="unavailable" if load is None else ("overload" if load>100 else "warning" if load>85 else "normal"),
                model_version="reference-demo-v1")

def simulate(stations, links):
    caps={k:float(v["capacity"] if v["available"] else 0) for k,v in stations.items()}
    demands={k:float(v["demand"]) for k,v in stations.items()}
    def snapshot():
        return {k:dict(demand=d,capacity=caps[k],served=min(d,caps[k])) for k,d in demands.items()}
    before=snapshot(); transfers=[]
    for src,dst,limit in links:
        if src==dst or not stations[dst]["available"]: continue
        amount=min(max(0,demands[src]-caps[src]),max(0,caps[dst]-demands[dst]),limit)
        if amount>0:
            demands[src]-=amount; demands[dst]+=amount
            transfers.append(dict(source_id=src,target_id=dst,mbps=amount))
    after=snapshot()
    unmet=sum(s["demand"]-s["served"] for s in after.values())
    return dict(before=before,after=after,transfers=transfers,unmet_demand=unmet,
                warnings=["insufficient_reserve"] if unmet>0 else [])
