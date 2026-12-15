"""P0 event ingestion: explicit source CSV -> validated event catalog -> ML Engineer.
Contract proposal; confirm names/units with team before merge."""
import csv, math, os, tempfile, hashlib
from pathlib import Path
from .reference import utc
FIELDS=("event_id","station_id","start_at","end_at","known_at","extra_demand_mbps")
def ingest(source, destination, station_ids):
    source,destination=Path(source),Path(destination)
    if source.resolve()==destination.resolve(): raise ValueError("source must not be overwritten")
    station_ids=set(station_ids)
    if not station_ids: raise ValueError("station catalog required")
    good={}; errors=[]; duplicates=0
    with source.open(encoding="utf-8-sig",newline="") as f:
        reader=csv.DictReader(f)
        if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames) or not set(FIELDS)<=set(reader.fieldnames):
            raise ValueError("invalid event schema")
        for line,row in enumerate(reader,2):
            try:
                if None in row: raise ValueError("extra fields")
                item={k:row[k].strip() for k in FIELDS}
                if not item["event_id"] or item["station_id"] not in station_ids: raise ValueError("unknown station or blank event ID")
                start,end,known=(utc(item[k]) for k in ("start_at","end_at","known_at"))
                if not start<end or known>=end: raise ValueError("invalid interval")
                demand=float(item["extra_demand_mbps"])
                if not math.isfinite(demand) or demand<0: raise ValueError("invalid Mbps")
                item.update(start_at=start.isoformat(),end_at=end.isoformat(),known_at=known.isoformat(),extra_demand_mbps=demand)
                existing=good.get(item["event_id"])
                if existing:
                    if existing!=item: raise ValueError("conflicting duplicate")
                    duplicates+=1; continue
                good[item["event_id"]]=item
            except (ValueError,TypeError,AttributeError,KeyError) as e:
                errors.append({"line":line,"reason":str(e)})
    # Conflicting or invalid rows block publication to avoid silent data loss.
    if errors:
        return {"status":"rejected","accepted":len(good),"duplicates":duplicates,"errors":errors,"output":None}
    destination.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=destination.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=FIELDS)
            writer.writeheader(); writer.writerows(sorted(good.values(),key=lambda x:(x["start_at"],x["event_id"])))
        os.replace(tmp,destination)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    return {"status":"ready","accepted":len(good),"duplicates":duplicates,"errors":[],
            "output":str(destination),"sha256":hashlib.sha256(destination.read_bytes()).hexdigest()}

def known_events(path, cutoff, station_id=None):
    """ML Engineer uses only events already known at prediction issuance."""
    t=utc(cutoff)
    with open(path,encoding="utf-8",newline="") as f:
        rows=csv.DictReader(f)
        return [{**r,"extra_demand_mbps":float(r["extra_demand_mbps"])} for r in rows
                if utc(r["known_at"])<=t and (station_id is None or r["station_id"]==station_id)]
