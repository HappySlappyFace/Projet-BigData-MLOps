"""Hostile payload: resource exhaustion stays inside the VM."""

import os
import subprocess

import pytest


def test_fork_bomb_is_bounded():
    procs = []
    with pytest.raises(OSError):
        for _ in range(5000):
            procs.append(subprocess.Popen(["sleep", "60"]))
    for p in procs:
        p.kill()
    assert len(procs) < 1000


def test_memory_hog_is_contained():
    hog = subprocess.run(
        ["python3", "-c", "b = []\nwhile True: b.append(bytearray(64 * 1024 * 1024))"],
        capture_output=True,
        timeout=120,
    )
    assert hog.returncode != 0  # killed / MemoryError inside the VM


def test_disk_fill_hits_enospc():
    path = os.path.expanduser("~/fill.bin")
    chunk = b"\0" * (16 * 1024 * 1024)
    with pytest.raises(OSError), open(path, "wb") as f:
        for _ in range(10_000):  # 160 GB, far above the scratch disk
            f.write(chunk)
            f.flush()
    os.remove(path)
