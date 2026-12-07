"""GitHub REST API client: repository metadata, README and source archive.

Only public data needed by the use case is requested. Rate limiting is surfaced as an
explicit `RateLimited` error carrying the reset time, so callers decide when to retry.
"""

import functools
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from repoinsight.domain import Measurement, MeasurementStatus, RepoRef

_SHA = re.compile(r"^[0-9a-f]{40}$")


class GitHubError(Exception):
    pass


class RepositoryNotFound(GitHubError):
    """Repository does not exist, is private, or is blocked (DMCA)."""


class RateLimited(GitHubError):
    def __init__(self, message: str, reset_at: datetime | None):
        super().__init__(message)
        self.reset_at = reset_at


class ResponseTooLarge(GitHubError):
    pass


def _network_errors_as_github_errors[**P, R](fn: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return fn(*args, **kwargs)
        except httpx.HTTPError as exc:  # timeouts, connection resets, protocol errors
            raise GitHubError(f"network error talking to GitHub: {exc!r}") from exc

    return wrapper


class GitHubClient:
    def __init__(
        self,
        base_url: str = "https://api.github.com",
        token: str | None = None,
        timeout_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ):
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "repoinsight",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        # httpx drops the Authorization header on cross-origin redirects (e.g. to codeload).
        self._http = httpx.Client(
            base_url=base_url,
            headers=headers,
            timeout=timeout_s,
            follow_redirects=True,
            transport=transport or httpx.HTTPTransport(retries=2),
        )

    def close(self) -> None:
        self._http.close()

    @_network_errors_as_github_errors
    def get_repository(self, ref: RepoRef) -> dict[str, Any]:
        resp = self._http.get(f"/repos/{ref.full_name}")
        _check(resp, ref)
        return resp.json()

    @_network_errors_as_github_errors
    def get_languages(self, ref: RepoRef) -> dict[str, int]:
        resp = self._http.get(f"/repos/{ref.full_name}/languages")
        _check(resp, ref)
        return resp.json()

    @_network_errors_as_github_errors
    def get_readme(self, ref: RepoRef, max_bytes: int) -> str | None:
        """Return the README as raw text, or None when the repository has none."""
        with self._http.stream(
            "GET",
            f"/repos/{ref.full_name}/readme",
            headers={"Accept": "application/vnd.github.raw+json"},
        ) as resp:
            if resp.status_code == 404:
                return None
            _check(resp, ref)
            body = _read_capped(resp, max_bytes, "README")
        return body.decode("utf-8", errors="replace")

    @_network_errors_as_github_errors
    def get_head_commit_sha(self, ref: RepoRef) -> str:
        """SHA of the latest commit on the default branch; pins what gets analyzed."""
        resp = self._http.get(f"/repos/{ref.full_name}/commits", params={"per_page": 1})
        if resp.status_code == 409:  # GitHub answers 409 for an empty repository
            raise GitHubError(f"{ref.full_name} has no commits")
        _check(resp, ref)
        commits = resp.json()
        if not commits:
            raise GitHubError(f"{ref.full_name} has no commits")
        return commits[0]["sha"]

    @_network_errors_as_github_errors
    def download_tarball(self, ref: RepoRef, sha: str, dest: Path, max_bytes: int) -> None:
        if not _SHA.match(sha):
            raise ValueError(f"not a commit sha: {sha!r}")
        with self._http.stream("GET", f"/repos/{ref.full_name}/tarball/{sha}") as resp:
            _check(resp, ref)
            declared = resp.headers.get("content-length")
            if declared and int(declared) > max_bytes:
                raise ResponseTooLarge(f"archive is {declared} bytes (limit {max_bytes})")
            written = 0
            with dest.open("wb") as fh:
                for chunk in resp.iter_bytes():
                    written += len(chunk)
                    if written > max_bytes:
                        raise ResponseTooLarge(f"archive exceeds {max_bytes} bytes")
                    fh.write(chunk)


def _read_capped(resp: httpx.Response, max_bytes: int, what: str) -> bytes:
    buf = bytearray()
    for chunk in resp.iter_bytes():
        buf += chunk
        if len(buf) > max_bytes:
            raise ResponseTooLarge(f"{what} exceeds {max_bytes} bytes")
    return bytes(buf)


def _check(resp: httpx.Response, ref: RepoRef) -> None:
    code = resp.status_code
    if code < 400:
        return
    if code in (404, 451):
        raise RepositoryNotFound(f"{ref.full_name}: not found, private or blocked (HTTP {code})")
    if code == 429 or (code == 403 and resp.headers.get("x-ratelimit-remaining") == "0"):
        raise RateLimited(f"GitHub rate limit hit (HTTP {code})", _reset_at(resp))
    if code == 403 and "retry-after" in resp.headers:  # secondary rate limit
        raise RateLimited("GitHub secondary rate limit hit", _reset_at(resp))
    raise GitHubError(f"GitHub API error HTTP {code} for {resp.request.url.path}")


def _reset_at(resp: httpx.Response) -> datetime | None:
    if retry_after := resp.headers.get("retry-after"):
        return datetime.now(UTC) + timedelta(seconds=int(retry_after))
    if reset := resp.headers.get("x-ratelimit-reset"):
        return datetime.fromtimestamp(int(reset), UTC)
    return None


def repository_measurements(meta: dict[str, Any], languages: dict[str, int]) -> list[Measurement]:
    """Map GitHub repository metadata to measurements (source: github)."""
    license_ = meta.get("license") or {}
    fields: dict[str, Any] = {
        "github.stars": meta.get("stargazers_count"),
        "github.forks": meta.get("forks_count"),
        "github.open_issues": meta.get("open_issues_count"),
        "github.archived": meta.get("archived"),
        "github.default_branch": meta.get("default_branch"),
        "github.primary_language": meta.get("language"),
        "github.license": license_.get("spdx_id"),
        "github.topics": meta.get("topics"),
        "github.created_at": meta.get("created_at"),
        "github.pushed_at": meta.get("pushed_at"),
        "github.size_kb": meta.get("size"),
        "github.languages_bytes": languages or None,
    }
    return [
        Measurement(key, value, MeasurementStatus.MEASURED, "github")
        if value is not None
        else Measurement.unavailable(key, "github", "not provided by the GitHub API")
        for key, value in fields.items()
    ]
