import json
import os

import pytest

from infrastructure import sandbox_runner as sandbox

IMAGE = "sha256:" + "1" * 64
SOURCE = "def predict(payload): return payload"


def test_rejects_command_before_looking_up_docker(monkeypatch):
    def forbidden_lookup(_name):
        pytest.fail("Docker must not be checked for a rejected scenario")

    monkeypatch.setattr(sandbox.shutil, "which", forbidden_lookup)
    result = sandbox.SandboxRunner(IMAGE).run("python -c 'print(1)'", SOURCE)
    assert result.status == "denied"
    assert result.exit_code is None


def test_missing_docker_refuses_execution(monkeypatch):
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: None)
    result = sandbox.SandboxRunner(IMAGE).run("predict", SOURCE)
    assert result.status == "docker_unavailable"
    assert result.exit_code is None


def test_timeout_and_cleanup_without_docker(monkeypatch):
    calls = []
    container = "a" * 64

    class DockerDouble:
        def __init__(self, _executable, _directory):
            pass

        def command(self, *args):
            calls.append(args)
            return container.encode("ascii")

        def inspect(self, *_args):
            return {}

        def attach(self, target, request, timeout):
            assert target == container
            assert json.loads(request)["source"] == SOURCE
            assert timeout == 0.1
            return "timeout", "partial", ""

    monkeypatch.setattr(sandbox.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(sandbox, "_Docker", DockerDouble)
    monkeypatch.setattr(sandbox, "_verify_host", lambda *_: None)
    monkeypatch.setattr(sandbox, "_verify_container", lambda *_: None)
    result = sandbox.SandboxRunner(IMAGE, timeout_seconds=0.1).run("predict", SOURCE)
    assert result.status == "timeout"
    assert result.stdout == "partial"
    assert calls[-1] == ("rm", "-f", "-v", container)
    assert SOURCE not in calls[0]


def test_fails_closed_before_start_on_policy_mismatch(monkeypatch):
    calls = []
    container = "a" * 64

    class DockerDouble:
        def __init__(self, *_args):
            pass

        def command(self, *args):
            calls.append(args)
            return container.encode("ascii")

        def inspect(self, *_args):
            return {"HostConfig": {"Privileged": True}}

    monkeypatch.setattr(sandbox.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(sandbox, "_Docker", DockerDouble)
    monkeypatch.setattr(sandbox, "_verify_host", lambda *_: None)
    result = sandbox.SandboxRunner(IMAGE).run("predict", SOURCE)
    assert result.status == "isolation_unverified"
    assert [call[0] for call in calls] == ["create", "rm"]


@pytest.fixture
def docker_image():
    image = os.environ.get("SANDBOX_IMAGE_ID")
    if image:
        return image
    if os.environ.get("REQUIRE_SANDBOX_DOCKER") == "1":
        pytest.fail("SANDBOX_IMAGE_ID is required for Docker integration")
    pytest.skip("Set SANDBOX_IMAGE_ID to run on a local Linux Docker daemon")


@pytest.mark.docker
def test_live_container_policy_and_result(docker_image, monkeypatch):
    monkeypatch.setenv("DEMO_API_KEY", "synthetic-secret-fixture")
    source = """
import errno
import os
from pathlib import Path

def predict(payload):
    assert os.getuid() == 10001
    assert "DEMO_API_KEY" not in os.environ
    assert not Path("/var/run/docker.sock").exists()
    assert set(os.listdir("/sys/class/net")) == {"lo"}
    assert "ro" in Path("/proc/mounts").read_text().split(" / ", 1)[1].split()[1].split(",")
    Path("/tmp/check.txt").write_text("sandbox tmpfs")
    try:
        Path("/etc/check.txt").write_text("read-only check")
    except OSError as error:
        assert error.errno in (errno.EROFS, errno.EACCES)
    else:
        raise AssertionError("root filesystem is writable")
    return payload
"""
    result = sandbox.SandboxRunner(docker_image).run("predict", source, {"demo": True})
    assert result.status == "ok", result.to_dict()
    assert result.exit_code == 0
    assert json.loads(result.stdout) == {"demo": True}


@pytest.mark.docker
def test_live_timeout(docker_image):
    result = sandbox.SandboxRunner(docker_image, timeout_seconds=1).run(
        "test", "import time\ndef test(payload): time.sleep(20)",
    )
    assert result.status == "timeout", result.to_dict()
