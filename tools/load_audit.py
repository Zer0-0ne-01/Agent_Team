"""Local Windows load measurement. Temporary database, no external API."""

import json
import os
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import httpx


def measure(client, users):
    barrier = Barrier(users)

    def task(index):
        barrier.wait(timeout=30)
        start = time.perf_counter()
        response = client.post(
            "tasks",
            json={
                "prompt": "Audit forecast",
                "scenario_id": "netdata",
                "horizon_min": 30,
            },
        )
        assert response.status_code == 202
        latency = time.perf_counter() - start
        key = response.json()["task_id"]
        url = "tasks/" + key
        prediction = None
        while time.perf_counter() - start < 180:
            record = client.get(url).raise_for_status().json()
            if (
                not prediction
                and record["agent_statuses"].get("ml_engineer") == "completed"
            ):
                prediction = time.perf_counter() - start
            if record["status"].startswith("completed"):
                result = client.get(url + "/result").raise_for_status().json()
                assert len(result["forecast"]) == 60
                assert all(result["review"]["evidence"]["checks"].values())
                return key, latency, prediction, time.perf_counter() - start
            assert record["status"] != "failed"
            time.sleep(0.1)
        raise TimeoutError

    with ThreadPoolExecutor(users) as pool:
        records = list(pool.map(task, range(users)))
    print(
        users,
        [
            (round(statistics.median(col), 3), round(max(col), 3))
            for col in list(zip(*records, strict=True))[1:]
        ],
        flush=True,
    )
    return {row[0] for row in records}


def main():
    with tempfile.TemporaryDirectory() as directory:
        db = Path(directory) / "audit.db"
        env = dict(
            os.environ, AGENT_TEAM_DB_PATH=str(db), AGENT_TEAM_EXECUTION_MODE="csv"
        )
        env.pop("OPENROUTER_API_KEY", None)
        server = subprocess.Popen(
            [
                sys.executable,
                "-c",
                ("import os,sys,uvicorn,pathlib; "
                "pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); "
                "uvicorn.run('backend.main:app',port=8036,access_log=False)"),
                str(db.with_suffix(".pid")),
            ],
            env=env,
        )
        expected = set()
        try:
            with httpx.Client(
                base_url="http://127.0.0.1:8036/api/", trust_env=False, timeout=90
            ) as c:
                for _ in range(100):
                    assert server.poll() is None
                    try:
                        c.get("health").raise_for_status()
                        break
                    except httpx.ConnectError:
                        time.sleep(0.2)
                time.sleep(0.5)
                assert server.poll() is None
                pid = int(db.with_suffix(".pid").read_text())
                for n in [1, 1, 5, 10, 20]:
                    expected.update(measure(c, n))
                    output = subprocess.check_output(
                        [
                            "powershell.exe",
                            "-NoProfile",
                            "-Command",
                            f"(Get-Process -Id {pid}).PeakWorkingSet64",
                        ]
                    )
                    print("Peak MiB", round(int(output) / 2**20), flush=True)
        finally:
            server.terminate()
            server.wait()
        with sqlite3.connect(db) as conn:
            saved = {
                key
                for key, body in conn.execute("SELECT task_id,result_json FROM tasks")
                if len(json.loads(body)["ml"]["forecast"]) == 60
            }
        conn.close()
        assert saved == expected and len(saved) == 37
        print("Persisted", len(saved))


if __name__ == "__main__":
    main()
