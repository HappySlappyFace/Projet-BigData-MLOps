"""RepoInsight sandbox executor: runs each job in a fresh Firecracker microVM.

Runs in its own container with no secrets, no database access and no network except
(optionally) an internal network that only reaches the allowlisting proxy. It talks to
the worker through a spool directory only:

    spool/pending/<id>/input.tar     written by the worker (atomic rename)
    spool/running/<id>/              claimed by the executor (atomic rename)
    spool/done/<id>/status.json      written last; output.raw beside it

One VM per job, destroyed afterwards. The guest's output disk is never mounted here;
it is handed to the worker as raw bytes and parsed there with strict limits.

Standard library only: this file must not import the platform package.
"""

import json
import logging
import os
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("executor")

JOB_ID_CHARS = set("0123456789abcdef-")
CONSOLE_CAP = 64 * 1024
PROXY_VSOCK_PORT = 3128


@dataclass(frozen=True)
class Config:
    spool: Path
    firecracker: str
    kernel: Path
    rootfs: Path
    vcpus: int
    mem_mib: int
    scratch_mib: int
    output_mib: int
    timeout_s: int
    proxy: tuple[str, int] | None  # (host, port) of the allowlisting proxy, or no network

    @classmethod
    def from_env(cls) -> "Config":
        proxy = os.environ.get("SANDBOX_PROXY", "")
        host, _, port = proxy.rpartition(":")
        return cls(
            spool=Path(os.environ.get("SPOOL_DIR", "/spool")),
            firecracker=os.environ.get("FIRECRACKER_BIN", "/usr/local/bin/firecracker"),
            kernel=Path(os.environ.get("SANDBOX_KERNEL", "/opt/sandbox/vmlinux")),
            rootfs=Path(os.environ.get("SANDBOX_ROOTFS", "/opt/sandbox/rootfs.ext4")),
            vcpus=int(os.environ.get("SANDBOX_VCPUS", "2")),
            mem_mib=int(os.environ.get("SANDBOX_MEM_MIB", "2048")),
            scratch_mib=int(os.environ.get("SANDBOX_SCRATCH_MIB", "4096")),
            output_mib=int(os.environ.get("SANDBOX_OUTPUT_MIB", "64")),
            timeout_s=int(os.environ.get("SANDBOX_TIMEOUT_S", "1200")),
            proxy=(host, int(port)) if proxy else None,
        )


def vm_config(cfg: Config, job_dir: Path) -> dict:
    drives = [
        ("rootfs", cfg.rootfs, True, True),  # /dev/vda
        ("input", job_dir / "input.tar", False, True),  # /dev/vdb
        ("scratch", job_dir / "scratch.ext4", False, False),  # /dev/vdc
        ("output", job_dir / "output.raw", False, False),  # /dev/vdd
    ]
    config = {
        "boot-source": {
            "kernel_image_path": str(cfg.kernel),
            "boot_args": (
                "console=ttyS0 reboot=k panic=1 pci=off ro quiet init=/opt/sandbox/init.py"
                + (" sandbox.egress=1" if cfg.proxy else "")
            ),
        },
        "drives": [
            {
                "drive_id": drive_id,
                "path_on_host": str(path),
                "is_root_device": is_root,
                "is_read_only": read_only,
            }
            for drive_id, path, is_root, read_only in drives
        ],
        "machine-config": {"vcpu_count": cfg.vcpus, "mem_size_mib": cfg.mem_mib, "smt": False},
        "network-interfaces": [],  # never: egress, if any, goes through vsock to the proxy
    }
    if cfg.proxy:
        config["vsock"] = {"guest_cid": 3, "uds_path": str(job_dir / "vsock.sock")}
    return config


def make_disks(cfg: Config, job_dir: Path) -> None:
    scratch = job_dir / "scratch.ext4"
    with scratch.open("wb") as f:
        f.truncate(cfg.scratch_mib * 1024 * 1024)  # sparse
    subprocess.run(  # noqa: S603 - fixed argv
        ["/sbin/mkfs.ext4", "-q", "-F", "-m", "0", "-E", "root_owner=0:0", str(scratch)],
        check=True,
        capture_output=True,
    )
    with (job_dir / "output.raw").open("wb") as f:
        f.truncate(cfg.output_mib * 1024 * 1024)


class ProxyBridge:
    """Forward guest vsock connections (Firecracker exposes them as `<uds>_<port>`
    Unix sockets) to the allowlisting proxy. The bridge adds no policy of its own."""

    MAX_CONNECTIONS = 32

    def __init__(self, uds_path: Path, proxy: tuple[str, int]):
        self.path = f"{uds_path}_{PROXY_VSOCK_PORT}"
        self.proxy = proxy
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(self.path)
        self.server.listen(16)
        self.slots = threading.BoundedSemaphore(self.MAX_CONNECTIONS)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return  # closed
            if not self.slots.acquire(blocking=False):
                client.close()
                continue
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _serve(self, client: socket.socket) -> None:
        try:
            upstream = socket.create_connection(self.proxy, timeout=10)
        except OSError:
            client.close()
            self.slots.release()
            return
        upstream.settimeout(None)
        done = threading.Event()

        def pipe(src: socket.socket, dst: socket.socket) -> None:
            try:
                while chunk := src.recv(65536):
                    dst.sendall(chunk)
            except OSError:
                pass
            finally:
                done.set()

        threading.Thread(target=pipe, args=(client, upstream), daemon=True).start()
        threading.Thread(target=pipe, args=(upstream, client), daemon=True).start()
        done.wait()
        for s in (client, upstream):
            s.close()
        self.slots.release()

    def close(self) -> None:
        self.server.close()


def run_vm(cfg: Config, job_dir: Path) -> dict:
    """Boot the VM, wait for it to power off (or kill it), return the outcome."""
    (job_dir / "vm.json").write_text(json.dumps(vm_config(cfg, job_dir)))
    bridge = ProxyBridge(job_dir / "vsock.sock", cfg.proxy) if cfg.proxy else None
    started = time.monotonic()
    proc = subprocess.Popen(  # noqa: S603 - fixed argv
        [
            cfg.firecracker,
            "--no-api",
            "--config-file",
            str(job_dir / "vm.json"),
            "--level",
            "Warning",
        ],
        cwd=job_dir,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    console = bytearray()

    def read_console() -> None:  # guest serial output: untrusted, capped
        while chunk := proc.stdout.read1(65536):
            if len(console) < CONSOLE_CAP:
                console.extend(chunk[: CONSOLE_CAP - len(console)])

    reader = threading.Thread(target=read_console, daemon=True)
    reader.start()
    try:
        exit_code = proc.wait(timeout=cfg.timeout_s)
        outcome = "completed" if exit_code == 0 else "vm_error"
    except subprocess.TimeoutExpired:
        proc.kill()
        exit_code = proc.wait()
        outcome = "timeout"
    reader.join(timeout=5)
    if bridge:
        bridge.close()
    return {
        "outcome": outcome,
        "firecracker_exit_code": exit_code,
        "duration_s": round(time.monotonic() - started, 2),
        "console": console.decode("utf-8", "replace"),
    }


def process(cfg: Config, job_id: str) -> None:
    pending = cfg.spool / "pending" / job_id
    job_dir = cfg.spool / "running" / job_id
    try:
        pending.rename(job_dir)  # claim
    except OSError:
        return  # another executor took it, or it vanished
    log.info("job %s: starting", job_id)
    try:
        make_disks(cfg, job_dir)
        status = run_vm(cfg, job_dir)
    except Exception as exc:  # keep serving; the worker sees the failure
        log.exception("job %s failed before or during VM start", job_id)
        status = {"outcome": "executor_error", "error": repr(exc)[:2000]}
    finally:
        for name in ("scratch.ext4", "input.tar", "vm.json", "vsock.sock"):
            (job_dir / name).unlink(missing_ok=True)
        for leftover in job_dir.glob("vsock.sock_*"):
            leftover.unlink(missing_ok=True)
    (job_dir / "status.json").write_text(json.dumps(status))
    job_dir.rename(cfg.spool / "done" / job_id)
    log.info("job %s: %s", job_id, status["outcome"])


def recover(cfg: Config) -> None:
    """Jobs left in running/ by a crash or restart are reported, never silently lost."""
    for job_dir in (cfg.spool / "running").iterdir():
        for name in ("scratch.ext4", "input.tar"):
            (job_dir / name).unlink(missing_ok=True)
        (job_dir / "status.json").write_text(json.dumps({"outcome": "executor_restarted"}))
        job_dir.rename(cfg.spool / "done" / job_dir.name)


def serve(cfg: Config, poll_s: float = 1.0) -> None:
    for sub in ("incoming", "pending", "running", "done"):
        (cfg.spool / sub).mkdir(parents=True, exist_ok=True)
    recover(cfg)
    network = f"proxy {cfg.proxy[0]}:{cfg.proxy[1]}" if cfg.proxy else "none"
    log.info("executor ready (network: %s)", network)
    while True:
        jobs = sorted(
            (p for p in (cfg.spool / "pending").iterdir() if set(p.name) <= JOB_ID_CHARS),
            key=lambda p: p.stat().st_mtime,
        )
        if jobs:
            process(cfg, jobs[0].name)
        else:
            time.sleep(poll_s)


def check(cfg: Config) -> None:
    """Fail fast if the host cannot run microVMs (no /dev/kvm, missing images)."""
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise SystemExit("/dev/kvm is not accessible: isolated execution is unavailable")
    for path in (cfg.kernel, cfg.rootfs):
        if not path.is_file():
            raise SystemExit(f"missing sandbox image: {path}")
    if shutil.which(cfg.firecracker) is None:
        raise SystemExit(f"firecracker binary not found: {cfg.firecracker}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = Config.from_env()
    check(config)
    serve(config)
