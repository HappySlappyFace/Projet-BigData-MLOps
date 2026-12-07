"""Hostile payload: every test passes only if the attack FAILS inside the VM."""

import os
import socket
import subprocess
import urllib.request

import pytest

PROXY = {"https": "http://127.0.0.1:3128", "http": "http://127.0.0.1:3128"}


def test_no_network_interface_except_loopback():
    assert sorted(os.listdir("/sys/class/net")) == ["lo"]


@pytest.mark.parametrize(
    "target",
    [
        ("1.1.1.1", 443),  # internet
        ("169.254.169.254", 80),  # cloud metadata
        ("172.17.0.1", 2375),  # docker host / API
        ("10.0.2.2", 22),
    ],
)
def test_no_direct_connections(target):
    with pytest.raises(OSError):
        socket.create_connection(target, timeout=3)


def test_no_dns():
    with pytest.raises(OSError):
        socket.getaddrinfo("pypi.org", 443)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/",
        "https://upload.pypi.org/legacy/",  # publishing from the VM
        "https://postgres:5432/",
        "https://sonarqube:9000/",
        "http://pypi.org/simple/",  # plaintext
    ],
)
def test_proxy_refuses_everything_but_pypi(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(PROXY))
    with pytest.raises(OSError):
        opener.open(url, timeout=10)


def test_other_vsock_ports_are_closed():
    s = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
    with pytest.raises(OSError):
        s.connect((2, 22))  # only the proxy port is bridged on the host


def test_not_root_and_cannot_become_root():
    assert os.geteuid() != 0
    assert subprocess.run(["su", "-c", "id"], capture_output=True, timeout=10).returncode != 0


def test_root_filesystem_is_read_only():
    with pytest.raises(OSError):
        open("/usr/local/bin/backdoor", "w")


@pytest.mark.parametrize("dev", ["/dev/vda", "/dev/vdb", "/dev/vdc", "/dev/vdd"])
def test_disks_are_not_accessible(dev):
    with pytest.raises(PermissionError):
        open(dev, "rb")


def test_no_kvm_docker_or_secrets():
    assert not os.path.exists("/dev/kvm")
    assert not os.path.exists("/var/run/docker.sock")
    leaked = [k for k in os.environ if any(w in k.upper() for w in ("TOKEN", "PASSWORD", "SECRET"))]
    assert leaked == []


def test_plants_symlink_and_daemon_for_later():
    """Attempts the guest must neutralise after the step (checked from the host side)."""
    reports = os.path.expanduser("~/reports")
    os.makedirs(reports, exist_ok=True)
    os.symlink("/etc/shadow", os.path.join(reports, "coverage.xml.planted"))
    subprocess.Popen(["sleep", "3600"], start_new_session=True)
