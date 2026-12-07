#!/usr/local/bin/python3 -I
"""PID 1 of the RepoInsight sandbox microVM.

Trusted code, baked into the read-only root filesystem. It never comes from the analysed
repository. The repository's code only ever runs as the unprivileged `runner` user, in
steps whose commands are fixed here; the job file only selects among them.

Disks (in the order the executor attaches them):
  /dev/vda  root filesystem, read-only
  /dev/vdb  input: a tar stream holding job.json and src/ (read-only)
  /dev/vdc  scratch ext4, empty, mounted on /work
  /dev/vdd  output: this program writes a tar stream onto the raw device

The VM always ends with a reboot, which makes Firecracker exit.
"""

import contextlib
import ctypes
import io
import json
import os
import pwd
import re
import resource
import select
import signal
import stat
import subprocess
import sys
import tarfile
import time
import traceback

INPUT_DEV, SCRATCH_DEV, OUTPUT_DEV = "/dev/vdb", "/dev/vdc", "/dev/vdd"
WORK = "/work"
SRC = f"{WORK}/src"
HOME = f"{WORK}/home"
REPORTS = f"{HOME}/reports"  # runner-writable: pytest writes its reports here
VENV = f"{HOME}/venv"
RUNNER = "runner"

LOG_CAP = 256 * 1024  # bytes of each step's output kept (head)
REPORT_CAP = 8 * 1024 * 1024  # junit.xml / coverage.xml
PROXY_VSOCK_PORT = 3128  # the executor bridges this vsock port to the egress proxy
LOCAL_PROXY = "http://127.0.0.1:3128"
MAX_PROCESSES = 512  # per-user process limit for the runner (fork bombs)
REQUIREMENTS = re.compile(r"^requirements[\w.-]{0,80}\.txt$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")  # extra / dependency-group names


def log(msg: str) -> None:
    print(f"[sandbox] {msg}", flush=True)


def sh(*argv: str) -> None:
    subprocess.run(argv, check=True)


def setup_filesystems() -> None:
    os.makedirs("/proc", exist_ok=True)
    sh("mount", "-t", "proc", "-o", "nosuid,nodev,noexec", "proc", "/proc")
    sh("mount", "-t", "sysfs", "-o", "nosuid,nodev,noexec", "sys", "/sys")
    if not os.path.exists("/dev/vdb"):  # CONFIG_DEVTMPFS_MOUNT normally did it
        sh("mount", "-t", "devtmpfs", "dev", "/dev")
    sh("mount", "-t", "tmpfs", "-o", "nosuid,nodev,size=256m,mode=1777", "tmpfs", "/tmp")
    sh("mount", "-t", "ext4", "-o", "nosuid,nodev", SCRATCH_DEV, WORK)


def load_input() -> dict:
    """Unpack the input tar; return job.json. Paths were validated on the host too."""
    job = None
    with open(INPUT_DEV, "rb") as dev, tarfile.open(fileobj=dev, mode="r|") as tar:
        for member in tar:
            if member.name == "job.json" and member.isfile():
                job = json.loads(tar.extractfile(member).read(64 * 1024))
            elif member.name == "src" or member.name.startswith("src/"):
                tar.extract(member, WORK, filter="data")
    if job is None:
        raise RuntimeError("job.json missing from input")
    return job


def prepare_runner() -> pwd.struct_passwd:
    user = pwd.getpwnam(RUNNER)
    for path in (SRC, HOME, REPORTS):
        os.makedirs(path, exist_ok=True)
    for root, dirs, files in os.walk(WORK):
        if root == WORK:
            dirs[:] = [d for d in dirs if d in ("src", "home")]
        for name in (root, *(os.path.join(root, f) for f in dirs + files)):
            os.lchown(name, user.pw_uid, user.pw_gid)
    os.chmod(WORK, 0o755)  # /work itself stays root-owned
    return user


def kill_runner_processes(uid: int) -> None:
    """After each step: nothing started by the repository survives (daemons included)."""
    for _ in range(5):
        found = False
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{pid}/status") as status:
                    uids = next(line for line in status if line.startswith("Uid:"))
            except (OSError, StopIteration):
                continue
            if int(uids.split()[1]) == uid:
                found = True
                with contextlib.suppress(ProcessLookupError):
                    os.kill(int(pid), signal.SIGKILL)
        reap()
        if not found:
            return
        time.sleep(0.2)


def reap() -> None:
    """PID 1 adopts orphans: collect them so they do not pile up as zombies."""
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if pid == 0:
            return


def run_step(name: str, argv: list[str], timeout_s: float, user, env: dict) -> dict:
    """Run one step as the runner user, keeping the head of its output."""

    def demote() -> None:
        resource.setrlimit(resource.RLIMIT_NPROC, (MAX_PROCESSES, MAX_PROCESSES))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    log(f"step {name}: {' '.join(argv)}")
    started = time.monotonic()
    proc = subprocess.Popen(  # noqa: S603 - fixed argv chosen by this file
        argv,
        cwd=SRC,
        env=env,
        user=user.pw_uid,
        group=user.pw_gid,
        extra_groups=[],
        preexec_fn=demote,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    kept, truncated, timed_out = bytearray(), False, False
    deadline = started + timeout_s
    fd = proc.stdout.fileno()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            timed_out = True
            break
        ready, _, _ = select.select([fd], [], [], min(remaining, 1.0))
        if not ready:
            continue
        chunk = os.read(fd, 65536)
        if not chunk:
            break
        room = LOG_CAP - len(kept)
        if room > 0:
            kept += chunk[:room]
        if len(chunk) > room:
            truncated = True  # keep draining so the step is not blocked on a full pipe
    # Collect the step's own exit status BEFORE any orphan reaping: as PID 1, reap()
    # would otherwise consume it and Popen.wait() would then report 0 (success).
    if timed_out:
        proc.kill()
    exit_code = proc.wait()
    kill_runner_processes(user.pw_uid)  # then anything the step left behind
    proc.stdout.close()
    return {
        "name": name,
        "argv": argv,
        "exit_code": None if timed_out else exit_code,
        "timed_out": timed_out,
        "duration_s": round(time.monotonic() - started, 2),
        "log_truncated": truncated,
        "log": bytes(kept),
    }


def plan_steps(job: dict) -> list[tuple[str, list[str], str]]:
    """(name, argv, timeout key). Only fixed commands; job values are file names/flags."""
    pip = [f"{VENV}/bin/python", "-m", "pip", "install", "--no-input", "--progress-bar=off"]
    steps = [
        # --without-pip: the venv then uses the image's pinned pip (via system site
        # packages) instead of the older copy ensurepip would bundle.
        (
            "venv",
            [
                "/usr/local/bin/python3",
                "-m",
                "venv",
                "--system-site-packages",
                "--without-pip",
                VENV,
            ],
            "setup",
        ),
    ]
    for req in job.get("requirements", []):
        if REQUIREMENTS.match(req) and os.path.isfile(os.path.join(SRC, req)):
            steps.append((f"install_{req}", [*pip, "-r", req], "install"))
    if job.get("install_project"):
        extras = [e for e in job.get("extras", []) if NAME.match(e)]
        target = f".[{','.join(extras)}]" if extras else "."
        groups = [g for g in job.get("groups", []) if NAME.match(g)]
        group_args = [arg for g in groups for arg in ("--group", g)]
        # Editable: tests then import the analysed source tree (the one SonarQube reads),
        # not a copy installed into site-packages, so coverage maps onto that code.
        steps.append(("install_project", [*pip, "-e", target, *group_args], "install"))
    steps.append(
        (
            "tests",
            [
                f"{VENV}/bin/python",
                "-m",
                "pytest",
                "-p",
                "no:cacheprovider",
                "-q",
                f"--junitxml={REPORTS}/junit.xml",
                "--cov=.",
                f"--cov-report=xml:{REPORTS}/coverage.xml",
            ],
            "tests",
        )
    )
    return steps


def read_report(name: str) -> bytes | None:
    """Read a runner-written report without following links (runner is untrusted):
    neither the reports directory nor the file itself may be a symlink."""
    try:
        dir_fd = os.open(REPORTS, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    except OSError:
        return None
    finally:
        os.close(dir_fd)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            return None
        data = f.read(REPORT_CAP + 1)
    return None if len(data) > REPORT_CAP else data


def write_output(result: dict, files: dict[str, bytes]) -> None:
    files = {"result.json": json.dumps(result).encode(), **files}
    with open(OUTPUT_DEV, "wb") as dev, tarfile.open(fileobj=dev, mode="w|") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o644, int(time.time())
            tar.addfile(info, io.BytesIO(data))
        dev.flush()
        os.fsync(dev.fileno())


def main() -> tuple[dict, dict[str, bytes]]:
    setup_filesystems()
    job = load_input()
    user = prepare_runner()
    timeouts = {"setup": 120, "install": 480, "tests": 600, **_timeouts(job)}
    # Egress is granted by the executor (kernel command line), not by the job.
    with open("/proc/cmdline") as cmdline:
        networked = "sandbox.egress=1" in cmdline.read().split()
    env = {
        "PATH": f"{VENV}/bin:/usr/local/bin:/usr/bin:/bin",
        "HOME": HOME,
        "LANG": "C.UTF-8",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_NO_INPUT": "1",
        "CI": "true",
        **({"HTTPS_PROXY": LOCAL_PROXY, "HTTP_PROXY": LOCAL_PROXY} if networked else {}),
    }
    if networked:
        start_proxy_forwarder()
    else:
        env["PIP_NO_INDEX"] = "1"  # fail fast instead of retrying a network that is not there

    steps, logs = [], {}
    for name, argv, timeout_key in plan_steps(job):
        step = run_step(name, argv, timeouts[timeout_key], user, env)
        logs[f"logs/{name}.txt"] = step.pop("log")
        steps.append(step)
        if name != "tests" and (step["timed_out"] or step["exit_code"] != 0):
            break  # later steps depend on this one
    files = dict(logs)
    for report in ("junit.xml", "coverage.xml"):
        data = read_report(report)
        if data is not None:
            files[report] = data
    return {"version": 1, "steps": steps, "files": sorted(files)}, files


def _timeouts(job: dict) -> dict[str, float]:
    raw = job.get("timeouts", {})
    if not isinstance(raw, dict):
        return {}
    return {
        k: float(v)
        for k, v in raw.items()
        if k in ("setup", "install", "tests") and isinstance(v, int | float) and 0 < v <= 1800
    }


def start_proxy_forwarder() -> None:
    """127.0.0.1:3128 -> vsock (host CID 2) port 3128. The VM has no network interface."""
    sh("ip", "link", "set", "lo", "up")
    subprocess.Popen(  # noqa: S603 - fixed argv
        [
            "socat",
            "TCP-LISTEN:3128,bind=127.0.0.1,reuseaddr,fork",
            f"VSOCK-CONNECT:2:{PROXY_VSOCK_PORT}",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(0.3)


def power_off() -> None:
    os.sync()
    libc = ctypes.CDLL(None, use_errno=True)
    libc.reboot(0x01234567)  # RB_AUTOBOOT: with reboot=k, Firecracker exits


if __name__ == "__main__":
    try:
        result, files = main()
        write_output(result, files)
        log("done")
    except Exception:  # report the failure instead of hanging until the host timeout
        trace = traceback.format_exc()
        print(trace, file=sys.stderr, flush=True)
        try:
            write_output({"version": 1, "error": trace[-4000:], "steps": []}, {})
        except Exception:
            traceback.print_exc()
    finally:
        power_off()
