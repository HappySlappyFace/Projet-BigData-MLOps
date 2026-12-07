"""Executor logic (sandbox/host/executor.py) with a fake `firecracker` binary.

Real microVMs need /dev/kvm; these tests cover claiming, disks, timeouts, outcomes and
cleanup anywhere (CI included). The VM itself is exercised by tests/sandbox/.
"""

import importlib.util
import json
import sys
import tarfile
from dataclasses import replace
from pathlib import Path

import pytest

EXECUTOR = Path(__file__).parents[2] / "sandbox" / "host" / "executor.py"
_spec = importlib.util.spec_from_file_location("sandbox_executor", EXECUTOR)
executor = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(executor)

pytestmark = pytest.mark.skipif(
    not Path("/sbin/mkfs.ext4").exists(), reason="e2fsprogs (mkfs.ext4) not installed"
)

JOB = "0123abcd-0000-0000-0000-000000000001"


def fake_firecracker(tmp_path, body: str) -> str:
    """A stand-in that reads the VM config like Firecracker would, then runs `body`."""
    script = tmp_path / "firecracker"
    script.write_text(
        f"#!{sys.executable}\n"
        "import io, json, sys, tarfile, time\n"
        "cfg = json.load(open(sys.argv[sys.argv.index('--config-file') + 1]))\n"
        "drives = {d['drive_id']: d for d in cfg['drives']}\n" + body
    )
    script.chmod(0o755)
    return str(script)


WRITES_RESULT = """
assert drives['rootfs']['is_read_only'] and drives['input']['is_read_only']
assert not cfg['network-interfaces']
print('guest console line')
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode='w|') as tar:
    data = b'{"version": 1, "steps": []}'
    info = tarfile.TarInfo('result.json'); info.size = len(data)
    tar.addfile(info, io.BytesIO(data))
with open(drives['output']['path_on_host'], 'r+b') as dev:
    dev.write(buf.getvalue())
"""


@pytest.fixture
def cfg(tmp_path):
    spool = tmp_path / "spool"
    for sub in ("incoming", "pending", "running", "done"):
        (spool / sub).mkdir(parents=True)
    return executor.Config(
        spool=spool,
        firecracker=fake_firecracker(tmp_path, WRITES_RESULT),
        kernel=tmp_path / "vmlinux",
        rootfs=tmp_path / "rootfs.ext4",
        vcpus=1,
        mem_mib=128,
        scratch_mib=8,
        output_mib=1,
        timeout_s=10,
        proxy=None,
    )


def queue(cfg):
    job = cfg.spool / "pending" / JOB
    job.mkdir()
    (job / "input.tar").write_bytes(b"\0" * 1024)
    return cfg.spool / "done" / JOB


def test_completed_job(cfg):
    done = queue(cfg)
    executor.process(cfg, JOB)

    status = json.loads((done / "status.json").read_text())
    assert status["outcome"] == "completed"
    assert "guest console line" in status["console"]
    with (done / "output.raw").open("rb") as dev, tarfile.open(fileobj=dev, mode="r|") as tar:
        assert [m.name for m in tar] == ["result.json"]
    leftovers = {p.name for p in done.iterdir()}
    assert leftovers == {"status.json", "output.raw"}, "scratch/input/config are deleted"
    assert not any((cfg.spool / "running").iterdir())


def test_timeout_kills_the_vm(cfg, tmp_path):
    cfg = replace(cfg, timeout_s=1, firecracker=fake_firecracker(tmp_path, "time.sleep(60)\n"))
    done = queue(cfg)
    executor.process(cfg, JOB)
    status = json.loads((done / "status.json").read_text())
    assert status["outcome"] == "timeout"
    assert status["duration_s"] < 10


def test_vm_error_outcome(cfg, tmp_path):
    cfg = replace(cfg, firecracker=fake_firecracker(tmp_path, "sys.exit(3)\n"))
    done = queue(cfg)
    executor.process(cfg, JOB)
    status = json.loads((done / "status.json").read_text())
    assert (status["outcome"], status["firecracker_exit_code"]) == ("vm_error", 3)


def test_console_flood_is_capped(cfg, tmp_path):
    flood = "sys.stdout.write('x' * 10_000_000); sys.stdout.flush()\n"
    cfg = replace(cfg, firecracker=fake_firecracker(tmp_path, flood))
    done = queue(cfg)
    executor.process(cfg, JOB)
    status = json.loads((done / "status.json").read_text())
    assert len(status["console"]) <= executor.CONSOLE_CAP


def test_missing_binary_is_reported_not_fatal(cfg):
    cfg = replace(cfg, firecracker="/nonexistent/firecracker")
    done = queue(cfg)
    executor.process(cfg, JOB)
    status = json.loads((done / "status.json").read_text())
    assert status["outcome"] == "executor_error"


def test_restart_reports_interrupted_jobs(cfg):
    running = cfg.spool / "running" / JOB
    running.mkdir()
    (running / "scratch.ext4").write_bytes(b"x")
    executor.recover(cfg)
    done = cfg.spool / "done" / JOB
    assert json.loads((done / "status.json").read_text())["outcome"] == "executor_restarted"
    assert not (done / "scratch.ext4").exists()


def test_job_ids_are_filtered(cfg):
    assert set(JOB) <= executor.JOB_ID_CHARS
    assert not set("../x") <= executor.JOB_ID_CHARS


def test_output_disk_is_parsed_by_worker_reader(cfg):
    """The executor's output and the worker's parser agree on the format."""
    from repoinsight.execution.results import read_output

    done = queue(cfg)
    executor.process(cfg, JOB)
    assert read_output(done / "output.raw").result == {"version": 1, "steps": []}
