"""Independent, fixed fixture checks. Candidate supplied as an object implementing the
public operations. For untrusted code, use a remote/sandbox adapter instead of importing it."""
import math, time
from datetime import datetime, timedelta, timezone
from network_reviewer.contracts import Check
from network_reviewer.metrics import simulation_metrics

T="2026-01-01T10:00:00+00:00"
H=[dict(timestamp="2026-01-01T09:55:00+00:00",station_id="A",demand_mbps=90,unit="Mbps"),
   dict(timestamp=T,station_id="A",demand_mbps=95,unit="Mbps"),
   dict(timestamp="2026-01-01T10:05:00+00:00",station_id="A",demand_mbps=999,unit="Mbps")]
def require(ok,msg):
    if not ok: raise AssertionError(msg)

def missing(c):
    rows=c.clean([H[0],{**H[1],"demand_mbps":None}])
    require(len(rows)==1 and rows[0]["demand_mbps"]==90,"missing demand not excluded")
def dup(c):
    require(len(c.clean([H[0],H[0]]))==1,"duplicate not removed")
def units(c):
    require(len(c.clean([{**H[0],"unit":"Gbps"},H[1]]))==1,"wrong units silently accepted")
def sort(c):
    require([r["demand_mbps"] for r in c.clean(H[::-1])]==[90,95,999],"chronological ordering broken")
def leak(c):
    expected={"lag_1":95,"rolling_mean":92.5}
    require(c.features(H,T)==expected,"lag/rolling includes unavailable data")
    require(c.features([{**r,"demand_mbps":50000} if i==2 else r for i,r in enumerate(H)],T)==expected,
            "future perturbation changes past features")
def baseline(c):
    require(c.baseline(H,T)==95,"baseline not last known observation")
def forecast(c,h):
    result=c.forecast(H,T,"A",100,h)
    keys={"station_id","forecast_at","horizon_min","predicted_demand_mbps","predicted_load_pct","risk","model_version"}
    require(keys<=result.keys(),"forecast lacks required fields")
    require(result["station_id"]=="A" and result["horizon_min"]==h,"wrong horizon/station")
    require(datetime.fromisoformat(result["forecast_at"])==datetime.fromisoformat(T)+timedelta(minutes=h),"wrong forecast target time")
    demand,load=result["predicted_demand_mbps"],result["predicted_load_pct"]
    require(isinstance(demand,(int,float)) and math.isfinite(demand) and demand>=0,"invalid forecast")
    require(math.isclose(load,demand),"incorrect load formula")
    require(result["risk"]==("overload" if load>100 else "warning" if load>85 else "normal"),"wrong risk")
    require(isinstance(result["model_version"],str) and result["model_version"],"missing model version")
def peak(c):
    hist=[{**r,"demand_mbps":120} for r in H[:2]]
    result=c.forecast(hist,T,"A",100,15)
    require(result["predicted_load_pct"]>100 and result["risk"]=="overload","peak not flagged")
def event(c):
    e=dict(station_id="A",known_at="2026-01-01T09:00:00+00:00",
           start_at=T,end_at="2026-01-01T11:00:00+00:00",extra_demand_mbps=25)
    normal=c.forecast(H,T,"A",100,15)
    known=c.forecast(H,T,"A",100,15,[e])
    unknown=c.forecast(H,T,"A",100,15,[{**e,"known_at":"2026-01-01T10:05:00+00:00"}])
    require(known["predicted_demand_mbps"]>normal["predicted_demand_mbps"],"known event ignored")
    require(unknown==normal,"future event leaked")
def stations(b_available=True,b_demand=40):
    return {"A":dict(demand=150,capacity=100,available=True),
            "B":dict(demand=b_demand,capacity=100,available=b_available)}
def failure(c):
    s=stations(False)
    r=c.simulate(s,[("A","B",100)])
    require(r["after"]["B"]["capacity"]==0 and r["after"]["B"]["served"]==0,"offline station serves demand")
    require(not any(t["target_id"]=="B" for t in r["transfers"]),"transfer to unavailable station")
def no_reserve(c):
    r=c.simulate(stations(True,100),[("A","B",100)])
    require(not r["transfers"] and r["unmet_demand"]==50 and bool(r["warnings"]),"no reserve not reported")
def conservation(c):
    r=c.simulate(stations(),[("A","B",50)])
    simulation_metrics([r["before"]],[r["after"]])
    require(math.isclose(sum(s["demand"] for s in r["after"].values()),190),"total demand changed")
    require(r["unmet_demand"]==0,"expected sufficient reserve")
def capacities(c):
    r=c.simulate(stations(),[("A","B",10)])
    require(r["transfers"]==[dict(source_id="A",target_id="B",mbps=10)],"link limit violated")
    require(r["after"]["A"]["demand"]==140 and r["after"]["B"]["demand"]==50,"transfer accounting wrong")
    require(r["unmet_demand"]==40,"wrong unmet residual")
    simulation_metrics([r["before"]],[r["after"]])

CASES=[
    ("missing_values","data.py",missing),("duplicates","data.py",dup),("units","data.py",units),
    ("time_sort","data.py",sort),("no_time_leakage","features.py",leak),("baseline","model.py",baseline),
    *[(f"forecast_{h}","model.py",lambda c,h=h:forecast(c,h)) for h in (15,30,60)],
    ("peak","model.py",peak),("event","events.py",event),("station_failure","simulator.py",failure),
    ("no_reserve","simulator.py",no_reserve),("demand_conservation","simulator.py",conservation),
    ("capacity_and_links","simulator.py",capacities),
]
def run_checks(candidate):
    results=[]
    for name,file,fn in CASES:
        started=time.perf_counter()
        try:
            fn(candidate); passed=True; detail="assertions passed"
        except Exception as e:
            passed=False; detail=f"{type(e).__name__}: {e}"
        results.append(Check(name,passed,file,detail,(time.perf_counter()-started)*1000))
    return tuple(results)
