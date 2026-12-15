"""Known, hand-authored regression fixtures. Never execute user-generated code."""
from types import SimpleNamespace
import inspect
import difflib
from .acceptance import CASES
from network_reviewer import reference

def missing(rows):
    return reference.clean([{**r,"demand_mbps":0} if r.get("demand_mbps") is None else r for r in rows])

def duplicate(rows):
    return [reference.clean([r])[0] for r in rows]

def wrong_units(rows):
    return reference.clean([{**r,"unit":"Mbps"} for r in rows])

def unsorted(rows):
    return list(reversed(reference.clean(rows)))

def future_leak(history,cutoff):
    return reference.features(history,"2026-01-01T10:05:00+00:00")

def wrong_baseline(history,cutoff):
    return history[-1]["demand_mbps"]

def wrong_15(history,cutoff,station_id,capacity,horizon,known_events=()):
    return reference.forecast(history,cutoff,station_id,capacity,30 if horizon==15 else horizon,known_events)

def wrong_30(history,cutoff,station_id,capacity,horizon,known_events=()):
    result=reference.forecast(history,cutoff,station_id,capacity,horizon,known_events)
    if horizon==30: result.pop("model_version")
    return result

def wrong_60(history,cutoff,station_id,capacity,horizon,known_events=()):
    result=reference.forecast(history,cutoff,station_id,capacity,horizon,known_events)
    if horizon==60: result["predicted_load_pct"]=0
    return result

def missed_peak(history,cutoff,station_id,capacity,horizon,known_events=()):
    result=reference.forecast(history,cutoff,station_id,capacity,horizon,known_events)
    if result["risk"]=="overload": result["risk"]="normal"
    return result

def unknown_event(history,cutoff,station_id,capacity,horizon,known_events=()):
    events=[{**e,"known_at":cutoff} for e in known_events]
    return reference.forecast(history,cutoff,station_id,capacity,horizon,events)

def offline_station(stations,links):
    return reference.simulate({k:{**v,"available":True} for k,v in stations.items()},links)

def hidden_residual(stations,links):
    result=reference.simulate(stations,links)
    result["unmet_demand"]=0; result["warnings"]=[]
    return result

def created_demand(stations,links):
    result=reference.simulate(stations,links)
    result["after"]["B"]["demand"]+=1
    return result

MUTATIONS={
    "missing_values":("clean",missing),"duplicates":("clean",duplicate),
    "units":("clean",wrong_units),"time_sort":("clean",unsorted),
    "no_time_leakage":("features",future_leak),"baseline":("baseline",wrong_baseline),
    "forecast_15":("forecast",wrong_15),"forecast_30":("forecast",wrong_30),
    "forecast_60":("forecast",wrong_60),"peak":("forecast",missed_peak),
    "event":("forecast",unknown_event),"station_failure":("simulate",offline_station),
    "no_reserve":("simulate",hidden_residual),"demand_conservation":("simulate",created_demand),
}

def fixture(name,corrected=False):
    operation,fn=MUTATIONS[name]
    file=next(f for n,f,_ in CASES if n==name)
    methods={k:getattr(reference,k) for k in ("clean","features","baseline","forecast","simulate")}
    baseline=inspect.getsource(methods[operation])
    changed=inspect.getsource(fn)
    before,after=(changed,baseline) if corrected else (baseline,changed)
    diff=f"diff --git a/{file} b/{file}\n"+''.join(difflib.unified_diff(
        before.splitlines(keepends=True),after.splitlines(keepends=True),
        fromfile=f"a/{file}",tofile=f"b/{file}"))
    if not corrected: methods[operation]=fn
    return SimpleNamespace(**methods),file,diff
