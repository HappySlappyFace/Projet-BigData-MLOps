import httpx
import pytest
import respx

from repoinsight.collection.github import (
    GitHubClient,
    GitHubError,
    RateLimited,
    RepositoryNotFound,
    ResponseTooLarge,
    repository_measurements,
)
from repoinsight.domain import MeasurementStatus, RepoRef

API = "https://api.github.com"
REF = RepoRef("octo", "demo")
SHA = "a" * 40


@pytest.fixture
def client():
    c = GitHubClient(API, token="t0ken")
    yield c
    c.close()


@respx.mock
def test_get_repository_sends_token(client):
    route = respx.get(f"{API}/repos/octo/demo").respond(json={"id": 1, "name": "demo"})
    assert client.get_repository(REF)["id"] == 1
    assert route.calls.last.request.headers["authorization"] == "Bearer t0ken"


@respx.mock
@pytest.mark.parametrize("code", [404, 451])
def test_missing_or_blocked_repository(client, code):
    respx.get(f"{API}/repos/octo/demo").respond(code)
    with pytest.raises(RepositoryNotFound):
        client.get_repository(REF)


@respx.mock
def test_primary_rate_limit(client):
    respx.get(f"{API}/repos/octo/demo").respond(
        403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1893456000"}
    )
    with pytest.raises(RateLimited) as exc:
        client.get_repository(REF)
    assert exc.value.reset_at.year == 2030


@respx.mock
def test_secondary_rate_limit(client):
    respx.get(f"{API}/repos/octo/demo").respond(403, headers={"retry-after": "60"})
    with pytest.raises(RateLimited) as exc:
        client.get_repository(REF)
    assert exc.value.reset_at is not None


@respx.mock
def test_other_403_is_generic_error(client):
    respx.get(f"{API}/repos/octo/demo").respond(403)
    with pytest.raises(GitHubError) as exc:
        client.get_repository(REF)
    assert not isinstance(exc.value, RateLimited)


@respx.mock
def test_readme_absent_returns_none(client):
    respx.get(f"{API}/repos/octo/demo/readme").respond(404)
    assert client.get_readme(REF, max_bytes=100) is None


@respx.mock
def test_readme_raw_text(client):
    route = respx.get(f"{API}/repos/octo/demo/readme").respond(text="# Demo\nInstall: pip")
    assert client.get_readme(REF, max_bytes=100) == "# Demo\nInstall: pip"
    assert route.calls.last.request.headers["accept"] == "application/vnd.github.raw+json"


@respx.mock
def test_readme_too_large(client):
    respx.get(f"{API}/repos/octo/demo/readme").respond(text="x" * 200)
    with pytest.raises(ResponseTooLarge):
        client.get_readme(REF, max_bytes=100)


@respx.mock
def test_head_commit_sha(client):
    respx.get(f"{API}/repos/octo/demo/commits").respond(json=[{"sha": SHA}])
    assert client.get_head_commit_sha(REF) == SHA


@respx.mock
def test_empty_repository(client):
    respx.get(f"{API}/repos/octo/demo/commits").respond(409)
    with pytest.raises(GitHubError, match="no commits"):
        client.get_head_commit_sha(REF)


@respx.mock
def test_tarball_follows_redirect_without_leaking_token(client, tmp_path):
    respx.get(f"{API}/repos/octo/demo/tarball/{SHA}").respond(
        302, headers={"location": "https://codeload.github.com/octo/demo/legacy.tar.gz/x"}
    )
    codeload = respx.get("https://codeload.github.com/octo/demo/legacy.tar.gz/x").respond(
        content=b"archive-bytes"
    )
    dest = tmp_path / "a.tgz"
    client.download_tarball(REF, SHA, dest, max_bytes=1000)
    assert dest.read_bytes() == b"archive-bytes"
    assert "authorization" not in codeload.calls.last.request.headers


@respx.mock
def test_tarball_size_cap(client, tmp_path):
    respx.get(f"{API}/repos/octo/demo/tarball/{SHA}").respond(content=b"x" * 2000)
    with pytest.raises(ResponseTooLarge):
        client.download_tarball(REF, SHA, tmp_path / "a.tgz", max_bytes=1000)


def test_tarball_requires_full_sha(client, tmp_path):
    with pytest.raises(ValueError):
        client.download_tarball(REF, "main", tmp_path / "a.tgz", max_bytes=1000)


def test_network_errors_become_github_errors():
    def boom(request):
        raise httpx.ConnectError("down")

    c = GitHubClient(API, transport=httpx.MockTransport(boom))
    with pytest.raises(GitHubError, match="network error"):
        c.get_repository(REF)


def test_repository_measurements_mark_missing_fields_unavailable():
    ms = {m.key: m for m in repository_measurements({"stargazers_count": 0, "license": None}, {})}
    assert ms["github.stars"].value == 0
    assert ms["github.stars"].status is MeasurementStatus.MEASURED
    assert ms["github.license"].status is MeasurementStatus.UNAVAILABLE
    assert ms["github.languages_bytes"].status is MeasurementStatus.UNAVAILABLE
