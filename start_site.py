"""Start the local dashboard with a project venv and locked frontend packages."""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
FRONT = ROOT / "frontend"
WINDOWS = os.name == "nt"
PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")


def check_task_contract(schema):
    body = schema["paths"]["/api/tasks"]["post"]["requestBody"]["content"][
        "application/json"
    ]["schema"]
    model = schema["components"]["schemas"][body["$ref"].split("/")[-1]]
    fields = model["properties"]
    expected = {
        "prompt": "string",
        "scenario_id": "string",
        "horizon_min": "integer",
        "use_llm": "boolean",
    }
    if model.get("additionalProperties") is not False or any(
        fields.get(name, {}).get("type") != kind for name, kind in expected.items()
    ):
        raise SystemExit(
            "Incompatible POST /api/tasks schema. Check backend version and use_llm."
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--lte", action="store_true")
    parser.add_argument("--api-port", type=int, default=8000)
    parser.add_argument("--site-port", type=int, default=5173)
    args = parser.parse_args()
    ports = (args.api_port, args.site_port)
    if len(set(ports)) != 2 or not all(1 <= port <= 65535 for port in ports):
        parser.error("Choose two distinct ports in 1..65535")
    api = f"http://127.0.0.1:{args.api_port}"
    os.chdir(ROOT)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("GIGACHAT_", "OPENROUTER_", "OPENAI_", "AGENT_TEAM_LLM_", "GITVERSE_"))
    }
    env["PYTHONUTF8"] = "1"
    if args.install or not PYTHON.exists():
        if not PYTHON.exists():
            subprocess.run([sys.executable, "-m", "venv", ".venv"], check=True, env=env)
        subprocess.run(
            [
                PYTHON,
                "-m",
                "pip",
                "install",
                "-r",
                "backend/requirements.txt",
                "-r",
                "ml/requirements.txt",
            ],
            check=True,
            env=env,
        )
    vite = FRONT / "node_modules/vite/bin/vite.js"
    if args.install or not vite.exists():
        npx = shutil.which("npx.cmd" if WINDOWS else "npx")
        if not npx:
            raise SystemExit("Install Node.js 24 with npm and npx")
        subprocess.run(
            [npx, "--yes", "pnpm@11.25.0", "install", "--frozen-lockfile"],
            cwd=FRONT,
            check=True,
            env=env,
        )
    if args.lte:
        subprocess.run(
            [PYTHON, "-m", "backend.lte_data", "--download"], check=True, env=env
        )
    for port in ports:
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise SystemExit(
                    f"Port {port} is already in use. Stop the existing service first."
                )
    processes = []
    try:
        for command, cwd, url in [
            (
                [
                    PYTHON,
                    "-m",
                    "uvicorn",
                    "backend.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(args.api_port),
                ],
                ROOT,
                api + "/api/health",
            ),
            (
                ["node", vite, "--host", "127.0.0.1", "--port", str(args.site_port), "--strictPort"],
                FRONT,
                f"http://127.0.0.1:{args.site_port}/",
            ),
        ]:
            child = env.copy()
            if cwd == ROOT:
                for key in (
                    "AGENT_TEAM_LLM_PROVIDER",
                    "GIGACHAT_CREDENTIALS",
                    "GIGACHAT_SCOPE",
                    "GIGACHAT_CA_BUNDLE_FILE",
                    "GIGACHAT_MODEL",
                    *(f"GIGACHAT_{role}_MODEL"
                      for role in ("ANALYST", "DATA_ENGINEER", "ML_ENGINEER")),
                    "OPENROUTER_API_KEY",
                    "OPENROUTER_BASE_URL",
                    "OPENROUTER_MODEL",
                    "OPENROUTER_FALLBACK_MODEL",
                    "OPENROUTER_MAX_TOKENS",
                    *(f"OPENROUTER_{role}_{option}"
                      for role in ("ANALYST", "DATA_ENGINEER", "ML_ENGINEER")
                      for option in ("MODEL", "FALLBACK_MODEL", "MAX_TOKENS")),
                ):
                    if key in os.environ:
                        child[key] = os.environ[key]
            else:
                child["VITE_API_BASE_URL"] = "/api"
                child["VITE_PROXY_TARGET"] = api
                child["VITE_DEMO_ONLY"] = "false"
            processes.append(subprocess.Popen(command, cwd=cwd, env=child))
            for _ in range(100):
                if any(p.poll() is not None for p in processes):
                    raise SystemExit("Service exited during startup")
                try:
                    with urlopen(url, timeout=1):
                        if cwd == ROOT:
                            with urlopen(
                                api + "/openapi.json", timeout=3
                            ) as response:
                                check_task_contract(json.load(response))
                        else:
                            with urlopen(url + "api/health", timeout=2) as response:
                                if json.load(response).get("status") != "ok":
                                    raise SystemExit(
                                        "Vite API proxy health check failed"
                                    )
                        print(url, flush=True)
                    break
                except OSError:
                    time.sleep(0.2)
            else:
                raise SystemExit(f"Startup timeout {url}")
        while all(p.poll() is None for p in processes):
            time.sleep(0.5)
        raise SystemExit("Service exited")
    except KeyboardInterrupt:
        pass
    finally:
        for p in reversed(processes):
            if p.poll() is None:
                p.terminate()
            p.wait()


if __name__ == "__main__":
    main()
