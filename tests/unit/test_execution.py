"""Worker side of the sandbox: policy, spool client and hostile-output parsing."""

import io
import json
import tarfile
import threading
import time

import pytest

from repoinsight.domain import MeasurementStatus
from repoinsight.execution.client import ExecutionError, SandboxClient
from repoinsight.execution.policy import NotTestable, is_test_code, plan_tests
from repoinsight.execution.results import (
    OutputRejected,
    RawResult,
    junit_counts,
    read_output,
    rebase_coverage,
    to_measurements,
)

# --- policy -----------------------------------------------------------------------------


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def test_no_tests_is_not_testable(tmp_path):
    write(tmp_path, {"app.py": "", "docs/conf.py": ""})
    with pytest.raises(NotTestable):
        plan_tests(tmp_path)


def test_tests_inside_skipped_dirs_do_not_count(tmp_path):
    write(tmp_path, {"node_modules/x/test_a.py": "", ".venv/lib/test_b.py": ""})
    with pytest.raises(NotTestable):
        plan_tests(tmp_path)


def test_plan_for_pyproject_with_test_extras_and_groups(tmp_path):
    write(
        tmp_path,
        {
            "tests/test_a.py": "",
            "requirements-dev.txt": "",
            "requirements.txt": "",
            "pyproject.toml": """
[project]
name = "x"
[project.optional-dependencies]
test = ["pytest"]
docs = ["sphinx"]
[dependency-groups]
tests = ["freezegun"]
dev = ["ruff"]
""",
        },
    )
    plan = plan_tests(tmp_path)
    # base requirements before test/dev ones
    assert plan.requirements == ["requirements.txt", "requirements-dev.txt"]
    assert plan.install_project is True
    assert plan.extras == ["test"]
    assert plan.groups == ["tests"]


def test_broken_pyproject_still_testable(tmp_path):
    write(tmp_path, {"pkg/foo_test.py": "", "pyproject.toml": "not [valid toml"})
    plan = plan_tests(tmp_path)
    assert plan.install_project is True
    assert (plan.extras, plan.groups) == ([], [])


def test_requirements_symlink_is_ignored(tmp_path):
    write(tmp_path, {"tests/test_a.py": ""})
    (tmp_path / "requirements.txt").symlink_to("/etc/passwd")
    assert plan_tests(tmp_path).requirements == []


# --- output parsing (everything here is attacker-controlled) ------------------------------

RESULT = {"version": 1, "steps": [{"name": "tests", "exit_code": 0, "timed_out": False}]}
JUNIT = (
    b'<testsuites><testsuite tests="4" failures="1" errors="1" skipped="1" time="2.5"/>'
    b"</testsuites>"
)


def output_disk(path, members, pad=True):
    """members: list of (TarInfo kwargs, bytes | None)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w|") as tar:
        for kwargs, data in members:
            info = tarfile.TarInfo(kwargs.pop("name"))
            for k, v in kwargs.items():
                setattr(info, k, v)
            if data is not None:
                info.size = len(data)
            tar.addfile(info, io.BytesIO(data) if data is not None else None)
    raw = buf.getvalue()
    path.write_bytes(raw + (b"\0" * 65536 if pad else b""))  # raw disk: zero-filled tail
    return path


def good(name, data):
    return ({"name": name}, data)


def test_reads_valid_output(tmp_path):
    disk = output_disk(
        tmp_path / "out.raw",
        [good("result.json", json.dumps(RESULT).encode()), good("junit.xml", JUNIT)],
    )
    raw = read_output(disk)
    assert raw.result == RESULT
    assert raw.files == {"junit.xml": JUNIT}


@pytest.mark.parametrize(
    "member",
    [
        ({"name": "../escape.txt"}, b"x"),
        ({"name": "/etc/passwd"}, b"x"),
        ({"name": "logs/../../x.txt"}, b"x"),
        ({"name": "evil.sh"}, b"x"),
        ({"name": "junit.xml", "type": tarfile.SYMTYPE, "linkname": "/etc/shadow"}, None),
        ({"name": "coverage.xml", "type": tarfile.LNKTYPE, "linkname": "result.json"}, None),
        ({"name": "logs/x.txt", "type": tarfile.CHRTYPE}, None),
    ],
)
def test_rejects_unexpected_members(tmp_path, member):
    disk = output_disk(tmp_path / "o.raw", [good("result.json", b"{}"), member])
    with pytest.raises(OutputRejected):
        read_output(disk)


def test_rejects_oversized_member(tmp_path):
    disk = output_disk(tmp_path / "o.raw", [good("result.json", b"x" * (256 * 1024 + 1))])
    with pytest.raises(OutputRejected, match="exceeds"):
        read_output(disk)


def test_rejects_duplicate_member(tmp_path):
    body = json.dumps(RESULT).encode()
    disk = output_disk(tmp_path / "o.raw", [good("result.json", body), good("result.json", body)])
    with pytest.raises(OutputRejected):
        read_output(disk)


@pytest.mark.parametrize("payload", [b"", b"\x00" * 4096, b"garbage" * 100])
def test_rejects_empty_or_garbage_disk(tmp_path, payload):
    (tmp_path / "o.raw").write_bytes(payload)
    with pytest.raises(OutputRejected):
        read_output(tmp_path / "o.raw")


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"steps": "x"}'])
def test_rejects_bad_result_json(tmp_path, body):
    disk = output_disk(tmp_path / "o.raw", [good("result.json", body)])
    with pytest.raises(OutputRejected):
        read_output(disk)


BILLION_LAUGHS = b"""<?xml version="1.0"?>
<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;">]>
<testsuites><testsuite tests="&lol2;"/></testsuites>"""
XXE = b"""<?xml version="1.0"?>
<!DOCTYPE x [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<testsuites><testsuite tests="1" name="&xxe;"/></testsuites>"""


@pytest.mark.parametrize(
    "data", [BILLION_LAUGHS, XXE, BILLION_LAUGHS.decode().encode("utf-16")], ids=str
)
def test_xml_with_dtd_is_refused_in_any_encoding(data):
    with pytest.raises(OutputRejected):
        junit_counts(data)


def test_junit_counts_and_non_numeric_rejected():
    counts = junit_counts(JUNIT)
    assert (counts.tests, counts.passed, counts.failures, counts.errors, counts.skipped) == (
        4,
        1,
        1,
        1,
        1,
    )
    with pytest.raises(OutputRejected):
        junit_counts(b'<testsuite tests="many"/>')
    with pytest.raises(OutputRejected):
        junit_counts(b"<html/>")


def cobertura(*files: str) -> bytes:
    classes = "".join(f'<class name="x" filename="{f}" line-rate="1"/>' for f in files)
    return (
        '<coverage line-rate="0.5"><sources><source>/work/src</source></sources>'
        f'<packages><package name="p"><classes>{classes}</classes></package></packages>'
        "</coverage>"
    ).encode()


def test_rebase_coverage_points_to_host_source(tmp_path):
    out = rebase_coverage(cobertura("src/pkg/core.py", "tests/test_core.py"), tmp_path)
    assert f"<source>{tmp_path}</source>".encode() in out
    assert b"/work/src" not in out
    with pytest.raises(OutputRejected):
        rebase_coverage(b"<html/>", tmp_path)


def test_coverage_of_tests_only_is_rejected(tmp_path):
    # Observed on pallets/itsdangerous: a non-editable install made the tests import the
    # site-packages copy, so the report covered tests/ only (SonarQube then said 42.8 %).
    report = cobertura("tests/test_a/__init__.py", "tests/test_a/test_x.py", "conftest.py")
    with pytest.raises(OutputRejected, match="no production code"):
        rebase_coverage(report, tmp_path)


@pytest.mark.parametrize(
    ("path", "is_test"),
    [
        ("tests/test_x.py", True),
        ("src/pkg/tests/helpers.py", True),
        ("pkg/core_test.py", True),
        ("conftest.py", True),
        ("src/pkg/core.py", False),
        ("src/pkg/testing.py", False),
        ("latest/app.py", False),
    ],
)
def test_is_test_code(path, is_test):
    assert is_test_code(path) is is_test


# --- measurement mapping ------------------------------------------------------------------


def measurements(steps, files=None):
    raw = RawResult({"version": 1, "steps": steps}, files or {})
    return {m.key: m for m in to_measurements(raw)}


def test_passed_run():
    ms = measurements(
        [
            {"name": "venv", "exit_code": 0},
            {"name": "install_project", "exit_code": 0},
            {"name": "tests", "exit_code": 0, "timed_out": False},
        ],
        {"junit.xml": JUNIT},
    )
    assert ms["build.install_status"].value == "ok"
    assert ms["tests.status"].value == "passed"
    assert ms["tests.total"].value == 4
    assert ms["tests.duration_s"].value == 2.5
    assert all(m.source == "sandbox" for m in ms.values())


def test_install_failure_makes_counts_unavailable():
    ms = measurements(
        [{"name": "venv", "exit_code": 0}, {"name": "install_project", "exit_code": 1}]
    )
    assert ms["build.install_status"].value == "failed"
    assert ms["tests.status"].value == "install_failed"
    assert ms["tests.passed"].status is MeasurementStatus.UNAVAILABLE
    assert "install_project" in ms["tests.passed"].detail["reason"]


@pytest.mark.parametrize(
    ("step", "status"),
    [
        ({"exit_code": 1}, "failed"),
        ({"exit_code": 5}, "no_tests"),
        ({"exit_code": 2}, "error"),
        ({"exit_code": -9, "timed_out": True}, "timeout"),
    ],
)
def test_test_step_status(step, status):
    ms = measurements([{"name": "tests", **step}])
    assert ms["tests.status"].value == status
    assert ms["build.install_status"].value == "not_needed"
    assert ms["tests.total"].status is MeasurementStatus.UNAVAILABLE  # no junit.xml


# --- spool client ------------------------------------------------------------------------


def test_client_requires_running_executor(tmp_path):
    client = SandboxClient(tmp_path / "spool", wait_timeout_s=1)
    with pytest.raises(ExecutionError, match="not running"):
        client.run(tmp_path, {})


def fake_executor(spool, outcome="completed", delay=0.05, captured=None):
    """Stand-in for sandbox/host/executor.py: claim the job, answer with a status."""

    def loop():
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            jobs = list((spool / "pending").iterdir())
            if jobs:
                job = jobs[0]
                running = spool / "running" / job.name
                job.rename(running)
                with tarfile.open(running / "input.tar") as tar:
                    if captured is not None:
                        captured["members"] = {m.name: m for m in tar.getmembers()}
                        captured["job"] = json.loads(tar.extractfile("job.json").read())
                output_disk(
                    running / "output.raw", [good("result.json", json.dumps(RESULT).encode())]
                )
                time.sleep(delay)
                (running / "status.json").write_text(json.dumps({"outcome": outcome}))
                running.rename(spool / "done" / job.name)
                return
            time.sleep(0.01)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    return thread


@pytest.fixture
def spool(tmp_path):
    root = tmp_path / "spool"
    for sub in ("incoming", "pending", "running", "done"):
        (root / sub).mkdir(parents=True)
    return root


@pytest.fixture
def source(tmp_path):
    src = write(tmp_path / "src", {"app.py": "x = 1\n", "tests/test_app.py": ""})
    (src / "link").symlink_to("/etc/passwd")
    return src


def test_client_round_trip(spool, source):
    fake_executor(spool)
    raw = SandboxClient(spool, wait_timeout_s=5, poll_s=0.01).run(source, {"requirements": []})
    assert raw.result == RESULT
    assert list((spool / "done").iterdir()) == [], "result directory is cleaned up"


def test_client_input_contains_only_job_and_regular_files(spool, source):
    captured = {}
    fake_executor(spool, captured=captured)
    SandboxClient(spool, wait_timeout_s=5, poll_s=0.01).run(source, {"requirements": ["r.txt"]})

    members = captured["members"]
    assert captured["job"] == {"requirements": ["r.txt"]}
    assert set(members) == {"job.json", "src", "src/app.py", "src/tests", "src/tests/test_app.py"}
    assert "src/link" not in members, "symlinks are never shipped to the VM"
    assert all(m.isfile() or m.isdir() for m in members.values())
    assert all(m.uid == 0 and m.gid == 0 for m in members.values())


def test_client_times_out(spool, source):
    with pytest.raises(ExecutionError, match="no sandbox result"):
        SandboxClient(spool, wait_timeout_s=0.2, poll_s=0.05).run(source, {})


def test_client_reports_vm_failure(spool, source):
    fake_executor(spool, outcome="timeout")
    with pytest.raises(ExecutionError, match="timeout"):
        SandboxClient(spool, wait_timeout_s=5, poll_s=0.01).run(source, {})
