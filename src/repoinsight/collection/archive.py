"""Safe extraction of downloaded source archives (untrusted input).

Nothing extracted here is ever executed. Defences: Python's `data` extraction filter
(rejects absolute paths, `..` traversal, links escaping the destination, device files,
unsafe permissions), plus member-count and total-size caps against archive bombs.
Links are dropped altogether: static analysis does not need them.
"""

import tarfile
from pathlib import Path


class ArchiveRejected(Exception):
    pass


def extract_tarball(archive: Path, dest: Path, *, max_bytes: int, max_members: int) -> Path:
    """Extract a GitHub tarball into `dest` (must not exist) and return its single root dir."""
    dest.mkdir(parents=True)
    total = 0
    count = 0

    def _filter(member: tarfile.TarInfo, path: str) -> tarfile.TarInfo | None:
        nonlocal total, count
        count += 1
        if count > max_members:
            raise ArchiveRejected(f"archive has more than {max_members} members")
        if member.name.startswith("/"):
            # data_filter would silently strip the slash; GitHub never produces these.
            raise ArchiveRejected(f"absolute path in archive: {member.name!r}")
        safe = tarfile.data_filter(member, path)
        if safe.issym() or safe.islnk():
            return None
        if safe.isfile():
            total += safe.size
            if total > max_bytes:
                raise ArchiveRejected(f"archive expands beyond {max_bytes} bytes")
        return safe

    try:
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(dest, filter=_filter)  # noqa: S202 - guarded by _filter
    except tarfile.TarError as exc:
        raise ArchiveRejected(f"unsafe or corrupt archive: {exc}") from exc

    roots = [p for p in dest.iterdir()]
    if len(roots) != 1 or not roots[0].is_dir():
        raise ArchiveRejected("expected a single top-level directory in the archive")
    return roots[0]
