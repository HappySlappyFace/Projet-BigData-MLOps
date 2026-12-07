"""Worker side of the sandbox: submit a job to the executor's spool and collect it.

The worker never starts VMs. It writes `spool/incoming/<id>/input.tar` (job.json + src/),
moves it to `pending/` atomically, then waits for `done/<id>/status.json`. The
executor container (sandbox/host/executor.py) does the rest. See ADR 0003.
"""

import io
import json
import shutil
import tarfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from repoinsight.execution.results import RawResult, read_output


class ExecutionError(Exception):
    """The sandbox could not produce a result (unavailable, timeout, VM failure)."""


@dataclass(frozen=True)
class SandboxClient:
    spool: Path
    wait_timeout_s: float  # executor's own limit + queueing margin
    poll_s: float = 1.0

    def run(self, source: Path, job: dict) -> RawResult:
        job_id = str(uuid.uuid4())
        incoming = self.spool / "incoming" / job_id
        if not (self.spool / "pending").is_dir():
            raise ExecutionError(f"sandbox executor not running (no spool at {self.spool})")
        incoming.mkdir(parents=True)
        try:
            _write_input(incoming / "input.tar", source, job)
            incoming.rename(self.spool / "pending" / job_id)
        except BaseException:
            shutil.rmtree(incoming, ignore_errors=True)
            raise
        done = self.spool / "done" / job_id
        try:
            return self._wait(done)
        finally:
            shutil.rmtree(done, ignore_errors=True)

    def _wait(self, done: Path) -> RawResult:
        deadline = time.monotonic() + self.wait_timeout_s
        while not (done / "status.json").is_file():
            if time.monotonic() > deadline:
                raise ExecutionError(f"no sandbox result after {self.wait_timeout_s:.0f}s")
            time.sleep(self.poll_s)
        status = json.loads((done / "status.json").read_text())  # written by trusted executor
        outcome = status.get("outcome")
        if outcome != "completed":
            raise ExecutionError(f"sandbox run ended with outcome {outcome!r}")
        return read_output(done / "output.raw")


def _write_input(path: Path, source: Path, job: dict) -> None:
    """job.json + the already-validated source tree, as src/. Links are not followed."""
    data = json.dumps(job).encode()
    with tarfile.open(path, "w", format=tarfile.PAX_FORMAT) as tar:
        info = tarfile.TarInfo("job.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
        tar.add(source, arcname="src", filter=_normalize)


def _normalize(member: tarfile.TarInfo) -> tarfile.TarInfo | None:
    if not (member.isfile() or member.isdir()):
        return None  # extraction already dropped links/devices; belt and braces
    member.uid = member.gid = 0
    member.uname = member.gname = ""
    member.mode = 0o755 if member.isdir() else (member.mode & 0o755) | 0o644
    return member
