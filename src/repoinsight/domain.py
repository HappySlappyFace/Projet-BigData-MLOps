"""Core types shared by every module.

`Measurement` carries the provenance rule of the project: every value says where it
comes from, when it was obtained and whether it was measured by a tool, computed by
RepoInsight, predicted by a model, or is unavailable. A missing value is never 0.
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from urllib.parse import urlsplit

_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


class InvalidRepositoryUrl(ValueError):
    pass


@dataclass(frozen=True)
class RepoRef:
    owner: str
    name: str

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def url(self) -> str:
        return f"https://github.com/{self.full_name}"


def parse_github_url(raw: str) -> RepoRef:
    """Validate a user-submitted repository URL: `https://github.com/<owner>/<name>`."""
    parts = urlsplit(raw.strip())
    if parts.scheme not in ("https", "http") or parts.hostname not in (
        "github.com",
        "www.github.com",
    ):
        raise InvalidRepositoryUrl("only https://github.com/<owner>/<name> URLs are accepted")
    if parts.port or parts.username or parts.query or parts.fragment:
        raise InvalidRepositoryUrl("URL must not contain port, credentials, query or fragment")

    segments = [s for s in parts.path.split("/") if s]
    if len(segments) != 2:
        raise InvalidRepositoryUrl("URL must point to a repository root: github.com/<owner>/<name>")
    owner, name = segments
    name = name.removesuffix(".git")
    if not _OWNER.match(owner) or not _NAME.match(name) or name in (".", ".."):
        raise InvalidRepositoryUrl("invalid owner or repository name")
    return RepoRef(owner=owner, name=name)


class MeasurementStatus(StrEnum):
    MEASURED = "measured"  # reported by an external source/tool (GitHub, SonarQube, test run)
    COMPUTED = "computed"  # derived by RepoInsight rules from other values
    PREDICTED = "predicted"  # output of a trained ML model
    UNAVAILABLE = "unavailable"  # could not be obtained; `detail` says why


class AnalysisStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Measurement:
    key: str  # namespaced, e.g. "github.stars", "sonar.code_smells"
    value: Any
    status: MeasurementStatus
    source: str  # e.g. "github", "sonarqube", "repoinsight"
    collected_at: datetime = field(default_factory=utcnow)
    detail: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if (self.status is MeasurementStatus.UNAVAILABLE) != (self.value is None):
            raise ValueError(f"{self.key}: value must be None iff status is 'unavailable'")

    @classmethod
    def unavailable(cls, key: str, source: str, reason: str) -> "Measurement":
        return cls(key, None, MeasurementStatus.UNAVAILABLE, source, detail={"reason": reason})
