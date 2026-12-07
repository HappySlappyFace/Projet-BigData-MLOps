"""Raw document store: original API payloads kept per analysis for traceability.

Filesystem today; the same interface can be backed by S3/MinIO if volumes grow.
"""

import uuid
from pathlib import Path


class RawStore:
    def __init__(self, root: Path):
        self.root = root

    def put(self, analysis_id: uuid.UUID, name: str, content: bytes) -> Path:
        if "/" in name or name.startswith("."):
            raise ValueError(f"invalid raw document name: {name!r}")
        directory = self.root / str(analysis_id)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_bytes(content)
        return path
