import io
import tarfile

import pytest

from repoinsight.collection.archive import ArchiveRejected, extract_tarball


def make_tar(path, entries):
    """entries: list of (TarInfo kwargs, bytes | None)."""
    with tarfile.open(path, "w:gz") as tar:
        for info_kwargs, data in entries:
            attrs = dict(info_kwargs)
            info = tarfile.TarInfo(attrs.pop("name"))
            for k, v in attrs.items():
                setattr(info, k, v)
            if data is not None:
                info.size = len(data)
            tar.addfile(info, io.BytesIO(data) if data is not None else None)
    return path


def extract(tmp_path, archive, **limits):
    return extract_tarball(
        archive,
        tmp_path / "out",
        max_bytes=limits.get("max_bytes", 10_000),
        max_members=limits.get("max_members", 100),
    )


def test_extracts_github_style_tarball(tmp_path):
    archive = make_tar(
        tmp_path / "a.tgz",
        [
            ({"name": "o-r-abc123", "type": tarfile.DIRTYPE, "mode": 0o755}, None),
            ({"name": "o-r-abc123/README.md"}, b"# hello"),
            ({"name": "o-r-abc123/src/app.py"}, b"print(1)"),
        ],
    )
    root = extract(tmp_path, archive)
    assert root.name == "o-r-abc123"
    assert (root / "src" / "app.py").read_bytes() == b"print(1)"


@pytest.mark.parametrize("name", ["../escape.txt", "/etc/evil", "o-r/../../escape.txt"])
def test_rejects_path_traversal(tmp_path, name):
    archive = make_tar(tmp_path / "a.tgz", [({"name": name}, b"x")])
    with pytest.raises(ArchiveRejected):
        extract(tmp_path, archive)
    assert not (tmp_path / "escape.txt").exists()


def test_drops_symlinks(tmp_path):
    archive = make_tar(
        tmp_path / "a.tgz",
        [
            ({"name": "o-r", "type": tarfile.DIRTYPE, "mode": 0o755}, None),
            ({"name": "o-r/ok.py"}, b"x"),
            ({"name": "o-r/link", "type": tarfile.SYMTYPE, "linkname": "ok.py"}, None),
        ],
    )
    root = extract(tmp_path, archive)
    assert (root / "ok.py").exists() and not (root / "link").exists()


def test_rejects_symlink_pointing_outside(tmp_path):
    archive = make_tar(
        tmp_path / "a.tgz",
        [({"name": "o-r/passwd", "type": tarfile.SYMTYPE, "linkname": "/etc/passwd"}, None)],
    )
    with pytest.raises(ArchiveRejected):
        extract(tmp_path, archive)


def test_enforces_total_size(tmp_path):
    archive = make_tar(tmp_path / "a.tgz", [({"name": "o-r/big"}, b"x" * 5000)] * 3)
    with pytest.raises(ArchiveRejected, match="expands beyond"):
        extract(tmp_path, archive, max_bytes=10_000)


def test_enforces_member_count(tmp_path):
    archive = make_tar(tmp_path / "a.tgz", [({"name": f"o-r/f{i}"}, b"x") for i in range(20)])
    with pytest.raises(ArchiveRejected, match="members"):
        extract(tmp_path, archive, max_members=10)


def test_rejects_multiple_roots(tmp_path):
    archive = make_tar(tmp_path / "a.tgz", [({"name": "a/x"}, b"1"), ({"name": "b/y"}, b"2")])
    with pytest.raises(ArchiveRejected, match="single top-level"):
        extract(tmp_path, archive)
