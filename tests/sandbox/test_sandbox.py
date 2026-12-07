"""Hostile-payload suite for the isolated sandbox (real Firecracker microVMs).

Needs the stack with the sandbox profile:
    docker compose --profile sandbox up -d --build
    uv run pytest -m sandbox tests/sandbox

Each payload in payloads/ is copied into the worker container and submitted with
`repoinsight sandbox-run`, exactly like an analysed repository's tests would be.
"""

import json
import subprocess
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.sandbox

PAYLOADS = Path(__file__).parent / "payloads"
ROOT = Path(__file__).parents[2]


def compose(*args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "compose", *args], cwd=ROOT, capture_output=True, text=True, timeout=timeout
    )


def run_payload(name: str, *extra: str) -> dict:
    dest = f"/tmp/payload-{name}-{uuid.uuid4().hex[:8]}"  # fresh: cp nests into existing dirs
    copied = compose("cp", str(PAYLOADS / name), f"worker:{dest}")
    assert copied.returncode == 0, copied.stderr
    try:
        proc = compose(
            "exec", "-T", "worker", "repoinsight", "sandbox-run", dest, *extra, timeout=1500
        )
    finally:
        compose("exec", "-T", "-u", "0", "worker", "rm", "-rf", dest)  # cp leaves root-owned files
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module", autouse=True)
def stack_running():
    ps = compose("ps", "--status", "running", "--services")
    running = set(ps.stdout.split())
    if not {"worker", "executor", "sandbox-proxy"} <= running:
        pytest.skip("sandbox profile not running: docker compose --profile sandbox up -d")


def test_escape_attempts_all_fail():
    out = run_payload("escape")
    m = out["measurements"]
    log = out["logs"]["logs/tests.txt"]
    assert m["tests.failed"] == 0 and m["tests.errors"] == 0, log
    assert m["tests.passed"] >= 20, log


def test_resource_exhaustion_is_contained_and_executor_survives():
    out = run_payload("exhaust")
    assert out["measurements"]["tests.failed"] == 0, out["logs"]["logs/tests.txt"]
    # the next job still runs normally
    assert run_payload("pypi_project")["measurements"]["tests.status"] == "passed"


def test_infinite_loop_is_killed_at_the_step_timeout():
    out = run_payload("hang", "--tests-timeout", "20")
    assert out["measurements"]["tests.status"] == "timeout"
    tests_step = next(s for s in out["result"]["steps"] if s["name"] == "tests")
    assert tests_step["timed_out"] and tests_step["duration_s"] < 60


def test_output_flood_is_truncated():
    out = run_payload("flood")
    tests_step = next(s for s in out["result"]["steps"] if s["name"] == "tests")
    assert tests_step["log_truncated"]


def test_dependencies_install_through_the_proxy():
    out = run_payload("pypi_project")
    m = out["measurements"]
    assert m["build.install_status"] == "ok", out["logs"]
    assert m["tests.status"] == "passed"
