"""Run bounded Python scenarios on a trusted local Linux Docker daemon."""

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import BinaryIO

_SCENARIOS = frozenset({"train", "predict", "test"})
_MEMORY = 256 * 1024**2
_OUTPUT = 128 * 1024
_INPUT = 256 * 1024
_TMPFS = "rw,noexec,nosuid,nodev,size=16m,mode=1777"
_WORKER = """
import json
import sys
request = json.loads(sys.stdin.readline())
scope = {"__name__": "candidate"}
exec(compile(request["source"], "<candidate>", "exec"), scope)
result = scope[request["scenario"]](request["payload"])
print(json.dumps(result, allow_nan=False, separators=(",", ":")))
"""
_ENTRY = [
    "-i", "PATH=/usr/local/bin:/usr/bin:/bin", "HOME=/tmp", "TMPDIR=/tmp",
    "/usr/local/bin/python", "-I", "-B", "-u", "-c", _WORKER,
]


@dataclass(frozen=True)
class RunResult:
    status: str
    exit_code: int | None
    stdout: str
    stderr: str
    duration_seconds: float
    error: str | None = None
    request_sha256: str | None = None
    image_id: str | None = None
    scenario: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class _Denied(RuntimeError):
    def __init__(self, status: str, message: str) -> None:
        super().__init__(message)
        self.status = status


class _Docker:
    def __init__(self, executable: str, directory: str) -> None:
        endpoint = "npipe:////./pipe/docker_engine" if os.name == "nt" else "unix:///var/run/docker.sock"
        self.prefix = [executable, "--config", directory, "--host", endpoint]
        self.env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
        self.directory = directory

    def command(self, *args: str) -> bytes:
        try:
            return subprocess.run(
                [*self.prefix, *args], env=self.env, cwd=self.directory,
                stdin=subprocess.DEVNULL, capture_output=True, timeout=10, check=True,
            ).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise _Denied("docker_error", f"Docker {args[0]} failed: {type(exc).__name__}") from exc

    def inspect(self, *args: str) -> dict:
        try:
            result = json.loads(self.command(*args))
        except (ValueError, RecursionError) as exc:
            raise _Denied("isolation_unverified", "Docker returned invalid inspection data") from exc
        if not isinstance(result, dict):
            raise _Denied("isolation_unverified", "Expected a Docker inspection object")
        return result

    def attach(self, container: str, request: bytes, timeout: float) -> tuple[str, str, str]:
        with subprocess.Popen(
            [*self.prefix, "start", "-ai", container], env=self.env, cwd=self.directory,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ) as process:
            limit = threading.Event()
            output, errors = bytearray(), bytearray()

            def read(pipe: BinaryIO, buffer: bytearray) -> None:
                while data := pipe.read1(8192):
                    room = _OUTPUT - len(buffer)
                    buffer.extend(data[:room])
                    if len(data) > room:
                        limit.set()
                        return

            def feed() -> None:
                try:
                    with process.stdin as pipe:
                        pipe.write(request)
                except BrokenPipeError:
                    return

            threads = [
                threading.Thread(target=read, args=(process.stdout, output), daemon=True),
                threading.Thread(target=read, args=(process.stderr, errors), daemon=True),
                threading.Thread(target=feed, daemon=True),
            ]
            for thread in threads:
                thread.start()
            deadline = time.monotonic() + timeout
            while process.poll() is None and not limit.is_set() and time.monotonic() < deadline:
                limit.wait(min(0.02, max(0, deadline - time.monotonic())))
            timed_out = process.poll() is None and not limit.is_set()
            if process.poll() is None:
                process.kill()
            process.wait()
            for thread in threads:
                thread.join()
            status = "output_limit" if limit.is_set() else "timeout" if timed_out else "finished"
            return status, output.decode("utf-8", "replace"), errors.decode("utf-8", "replace")


def _verify_host(docker: _Docker, image_id: str) -> None:
    try:
        info = docker.inspect("info", "--format", "{{json .}}")
    except _Denied as exc:
        raise _Denied("docker_unavailable", "Cannot verify the local Docker daemon") from exc
    limits = ("MemoryLimit", "SwapLimit", "CpuCfsPeriod", "CpuCfsQuota", "PidsLimit")
    security = info.get("SecurityOptions") or []
    if (
        info.get("OSType") != "linux" or any(info.get(key) is not True for key in limits)
        or not any("name=seccomp,profile=builtin" == item for item in security)
    ):
        raise _Denied("isolation_unverified", "Docker lacks built-in seccomp or required Linux limits")
    image = docker.inspect("image", "inspect", "--format", "{{json .}}", image_id)
    if image.get("Id") != image_id or (image.get("Config") or {}).get("Volumes"):
        raise _Denied("isolation_unverified", "Unexpected image ID or image-declared volumes")


def _verify_container(config: dict, image_id: str) -> None:
    host = config.get("HostConfig") or {}
    container = config.get("Config") or {}
    if (
        config.get("Image") != image_id
        or container.get("User") != "10001:10001"
        or container.get("Entrypoint") != ["/usr/bin/env"]
        or container.get("Cmd") != _ENTRY
        or container.get("WorkingDir") != "/tmp"
        or container.get("OpenStdin") is not True
        or (container.get("Healthcheck") or {}).get("Test") != ["NONE"]
        or host.get("NetworkMode") != "none"
        or host.get("ReadonlyRootfs") is not True
        or host.get("Privileged") is not False
        or host.get("CapDrop") != ["ALL"]
        or host.get("CapAdd")
        or host.get("SecurityOpt") != ["no-new-privileges:true"]
        or host.get("Memory") != _MEMORY
        or host.get("MemorySwap") != _MEMORY
        or host.get("NanoCpus") != 500_000_000
        or host.get("PidsLimit") != 32
        or host.get("ShmSize") != 8 * 1024**2
        or host.get("Tmpfs") != {"/tmp": _TMPFS}
        or (host.get("LogConfig") or {}).get("Type") != "none"
        or host.get("Binds") or host.get("Mounts") or host.get("VolumesFrom")
        or host.get("Devices") or host.get("DeviceRequests") or config.get("Mounts")
        or host.get("PidMode") or host.get("IpcMode") != "private"
        or host.get("UTSMode") or host.get("CgroupnsMode") != "private"
    ):
        raise _Denied("isolation_unverified", "Effective container configuration differs from policy")


class SandboxRunner:
    """The image ID and timeout come from trusted deployment configuration."""

    def __init__(self, image_id: str, *, timeout_seconds: float = 30) -> None:
        if not math.isfinite(timeout_seconds) or not 0 < timeout_seconds <= 600:
            raise ValueError("timeout_seconds must be in (0, 600]")
        self.image_id = image_id
        self.timeout_seconds = timeout_seconds

    def run(self, scenario: str, source: str, payload: object = None) -> RunResult:
        start = time.monotonic()
        stdout = stderr = ""
        exit_code = digest = None
        image_id = None
        reported_scenario = None
        error = None
        try:
            if not isinstance(scenario, str) or scenario not in _SCENARIOS:
                raise _Denied("denied", "Allowed scenarios: train, predict, test")
            reported_scenario = scenario
            if not isinstance(source, str) or not source.strip() or len(source) > _INPUT:
                raise _Denied("denied", "Provide a nonempty Python source string within the input limit")
            executable = shutil.which("docker")
            if not executable:
                raise _Denied("docker_unavailable", "Docker CLI is unavailable")
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", self.image_id):
                raise _Denied("denied", "Configure an immutable local sandbox image ID")
            request = json.dumps(
                {"scenario": scenario, "source": source, "payload": payload}, allow_nan=False,
            ).encode("utf-8") + b"\n"
            if len(request) > _INPUT:
                raise _Denied("denied", "Encoded request exceeds the input limit")
            digest = hashlib.sha256(request).hexdigest()
            with tempfile.TemporaryDirectory(prefix="network-sandbox-") as directory:
                docker = _Docker(str(Path(executable).resolve()), directory)
                _verify_host(docker, self.image_id)
                image_id = self.image_id
                name = f"network-sandbox-{uuid.uuid4().hex}"
                container = None
                try:
                    created = docker.command(
                        "create", "-i", "--name", name, "--pull=never",
                        "--network=none", "--user=10001:10001",
                        "--read-only", "--cap-drop=ALL",
                        "--security-opt=no-new-privileges:true", "--log-driver=none",
                        "--cpus=0.5", "--memory=256m", "--memory-swap=256m",
                        "--pids-limit=32", "--shm-size=8m", "--ipc=private",
                        "--cgroupns=private", "--no-healthcheck",
                        "--tmpfs", f"/tmp:{_TMPFS}", "--workdir=/tmp",
                        "--entrypoint=/usr/bin/env", self.image_id, *_ENTRY,
                    ).decode("ascii").strip()
                    if not re.fullmatch(r"[0-9a-f]{64}", created):
                        raise _Denied("isolation_unverified", "Docker returned an invalid container ID")
                    container = created
                    _verify_container(docker.inspect("inspect", "--format", "{{json .}}", container), image_id)
                    status, stdout, stderr = docker.attach(container, request, self.timeout_seconds)
                    if status == "finished":
                        state = docker.inspect("inspect", "--format", "{{json .State}}", container)
                        if state.get("Status") != "exited" or type(state.get("ExitCode")) is not int:
                            raise _Denied("docker_error", "Docker did not confirm process exit")
                        exit_code = state["ExitCode"]
                        status = "oom" if state.get("OOMKilled") else "ok" if exit_code == 0 else "failed"
                    if status != "ok":
                        error = f"Sandbox execution ended with {status}"
                finally:
                    try:
                        docker.command("rm", "-f", "-v", container or name)
                    except _Denied:
                        if container is not None:
                            raise _Denied(
                                "cleanup_failed", f"Docker did not confirm removal of {container}",
                            ) from None
        except _Denied as exc:
            status, error = exc.status, str(exc)
        except (ValueError, TypeError, RecursionError) as exc:
            status, error = "denied", f"Invalid sandbox request: {type(exc).__name__}"
        except OSError as exc:
            status, error = "docker_error", f"Sandbox I/O failed: {type(exc).__name__}"
        return RunResult(
            status, exit_code, stdout, stderr, time.monotonic() - start, error,
            digest, image_id, reported_scenario,
        )
