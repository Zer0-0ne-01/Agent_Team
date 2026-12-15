import unittest,tempfile
from pathlib import Path
from network_reviewer.metrics import forecast_metrics,simulation_metrics
from network_reviewer.events import ingest,known_events
from network_reviewer.reference import simulate
from benchmark.acceptance import stations,T

class MetricsTests(unittest.TestCase):
    def test_confusion(self):
        rows=[dict(station_id=str(i),forecast_at=T,horizon_min=15,actual_load_pct=a,predicted_load_pct=p)
              for i,(a,p) in enumerate([(120,110),(120,80),(80,120),(80,80)])]
        r=forecast_metrics(rows)["by_horizon"][15]
        self.assertEqual((r["tp"],r["fp"],r["fn"],r["tn"]),(1,1,1,1))
        self.assertEqual((r["recall"],r["precision"],r["mae_load_pct"]),(.5,.5,22.5))
    def test_undefined(self):
        r=forecast_metrics([dict(station_id="A",forecast_at=T,horizon_min=15,actual_load_pct=0,predicted_load_pct=0)])["by_horizon"][15]
        self.assertIsNone(r["recall"]); self.assertIsNone(r["precision"])
    def test_simulation(self):
        s=simulate(stations(),[("A","B",50)])
        r=simulation_metrics([s["before"]],[s["after"]])
        self.assertEqual(r["reduction"],1)
        self.assertEqual(r["before_unmet_mbps_minutes"],250)
        self.assertEqual(r["after_unmet_mbps_minutes"],0)

class EventsTests(unittest.TestCase):
    def test_valid(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"events.csv"
            r=ingest("fixtures/events_source.csv",p,{"A","B"})
            self.assertEqual(r["accepted"],2)
            self.assertEqual([x["event_id"] for x in known_events(p,T)],["concert-01"])
    def test_conflicting(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"in.csv"; out=Path(d)/"out.csv"
            source=Path("fixtures/events_source.csv").read_text()
            p.write_text(source+source.splitlines()[1].replace(",25",",99")+"\n")
            self.assertEqual(ingest(p,out,{"A","B"})["status"],"rejected")
            self.assertFalse(out.exists())
    def test_unknown_station(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"out.csv"
            self.assertEqual(ingest("fixtures/events_source.csv",out,{"A"})["status"],"rejected")
            self.assertFalse(out.exists())

if __name__=="__main__": unittest.main()

class HoldoutTests(unittest.TestCase):
    def test_overlap(self):
        from network_reviewer.evaluation import audit_split
        rows=[dict(split=s,issued_at=f"2026-01-01T10:{i:02d}:00+00:00",horizon_min=60)
              for i,s in enumerate(("train","validation","test"))]
        with self.assertRaises(ValueError): audit_split(rows)
    def test_disjoint(self):
        from network_reviewer.evaluation import audit_split
        rows=[dict(split=s,issued_at=f"2026-01-0{i+1}T10:00:00+00:00",horizon_min=60)
              for i,s in enumerate(("train","validation","test"))]
        self.assertEqual(audit_split(rows),{"train":1,"validation":1,"test":1})
