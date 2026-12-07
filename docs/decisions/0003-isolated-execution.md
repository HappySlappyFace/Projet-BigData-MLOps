# ADR 0003 — Isolated test execution in Firecracker microVMs

**Status:** accepted (December 2026)

## Context

To report whether a repository's tests pass, and to give SonarQube a real coverage
figure, RepoInsight has to **execute code from untrusted repositories**. A test suite
can do anything the user running it can do: open network connections, read files and
environment variables, fork without limit, or try to escape its environment.
Non-negotiable rule (contexte.md §14): such code never runs on the host, and no secret
or infrastructure credential is reachable from where it runs.

## Decision

Each test job runs in a **fresh Firecracker microVM** that is destroyed afterwards.

```
worker (has GitHub/Sonar tokens)          executor container (no secrets)
  extract + validate source  ──spool──▶  one firecracker process per job
  plan tests (trusted policy)               rootfs.ext4  read-only, built from our image
  read output.raw (strict parser) ◀──       input.tar    read-only (job.json + src/)
  coverage.xml ─▶ sonar-scanner             scratch.ext4 empty, per job
                                            output.raw   guest writes a tar stream
                                            vsock ─▶ bridge ─▶ sandbox-proxy ─▶ PyPI only
```

Layers, from the inside out:

1. **Guest:** repository code runs as the unprivileged `runner` user; the guest init
   (`sandbox/guest/init.py`, PID 1) stays root only to set up disks and write results.
   The runner cannot read or write the raw disks, and the root filesystem is read-only.
2. **The microVM (KVM),** the main boundary: separate kernel, 2 vCPUs, 2 GiB RAM,
   4 GiB scratch disk, no network interface at all.
3. **Firecracker** itself: minimal device model, built-in seccomp filters.
4. **The executor container** plays the role of Firecracker's jailer:
   - non-root, `cap_drop: ALL`, `no-new-privileges`, read-only filesystem;
   - pids, memory and CPU limits;
   - only `/dev/kvm` and the spool volume;
   - its only network is `sandbox-egress` (Docker `internal`), which contains nothing
     but the proxy.
5. **The egress proxy** (tinyproxy): CONNECT to port 443 of `pypi.org` and
   `files.pythonhosted.org` only. Uploads (`upload.pypi.org`), other hosts, plain HTTP
   and IP addresses are refused.

What runs is decided on the trusted side: `execution/policy.py` chooses the steps
(venv, `pip install -r requirements*.txt`, `pip install -e .[test extras] --group …`,
`pytest --cov`) and their limits. The repository's configuration only selects which
declared dependencies are installed. Network access is granted by the executor on the
kernel command line, not by the job.

Results come back as a tar stream written on a raw disk. The host **never mounts** a
disk written by the guest. The worker reads it with a strict streaming parser: a fixed
set of member names, regular files only, size caps, and XML parsed with `defusedxml`
with DTDs forbidden.

Timeouts are enforced at two levels: each step inside the guest (setup 120 s, install
480 s, tests 600 s), and the whole VM by the executor (SIGKILL after 1200 s).

## Alternatives considered

- **Docker / gVisor for the test run:** containers share the host kernel; gVisor
  narrows that, but a VM boundary is stronger and the course asks for VMs.
- **QEMU/KVM:** same isolation level, but a much larger device model and attack
  surface, and slower boots. Firecracker boots in about a second and is designed for
  exactly this (multi-tenant untrusted code).
- **Firecracker's jailer instead of a container:** the jailer needs root to set up its
  chroot and cgroups. The container gives equivalent confinement (namespaces, cgroups,
  no capabilities) and integrates with Compose. For a bare-metal deployment, running the
  jailer under systemd would be the next step.
- **No network:** most projects cannot install their dependencies offline, so almost
  every result would be "install failed". The allowlist keeps the exposure to two hosts.

## Verified behaviour

`tests/sandbox/` submits hostile mini-projects to the real stack
(`uv run pytest -m sandbox tests/sandbox`). All of these were observed to fail inside
the VM: direct connections (internet, cloud metadata, Docker host), DNS, proxy requests
to other hosts or to `upload.pypi.org`, other vsock ports, `su`, writing the root
filesystem, reading the disks, finding secrets in the environment. A fork bomb, a memory
hog and a disk fill were contained and the next job ran normally. An infinite loop was
killed at the step timeout, and 100 MB of output was truncated. Unit tests cover the
executor (with a fake Firecracker binary), the spool client and the result parser.

## Consequences and residual risks

- Needs `/dev/kvm`: check it on any VPS **before** buying (nested virtualisation is often
  disabled). Without it, keep `EXECUTION_ENABLED=false`: tests are then reported as
  unavailable and no repository code runs anywhere.
- A VM escape (a KVM or Firecracker vulnerability) would land in the executor container:
  no secrets, no capabilities, and network to the proxy only. Keep Firecracker and the
  host kernel updated.
- Dependencies install from PyPI during the run. A malicious package runs inside the
  same VM, which is already assumed hostile. Tests run with the network still available;
  separating install and test VMs is possible future work.
- Jobs on the shared spool are trusted to be written by the worker only.
- Only Python (pytest) is supported; JavaScript/npm is out of scope for now.
- Coverage is imported only when the report covers production code; test files are
  excluded from SonarQube's coverage computation.
