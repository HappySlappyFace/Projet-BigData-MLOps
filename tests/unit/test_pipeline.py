import io
import tarfile

import pytest
import respx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from repoinsight.collection.github import GitHubClient
from repoinsight.domain import AnalysisStatus, Measurement, MeasurementStatus, RepoRef
from repoinsight.pipeline.analysis import Limits, Services
from repoinsight.pipeline.worker import process_next
from repoinsight.static_analysis.sonarqube import SonarError
from repoinsight.storage import analyses as store
from repoinsight.storage.db import AnalysisRow, Base
from repoinsight.storage.raw import RawStore

API = "https://api.github.com"
SHA = "b" * 40
META = {
    "id": 42,
    "name": "Demo",
    "owner": {"login": "Octo"},
    "stargazers_count": 7,
    "forks_count": 1,
    "license": {"spdx_id": "MIT"},
    "default_branch": "main",
}


def tarball_bytes() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        data = b"print('hi')"
        info = tarfile.TarInfo("Octo-Demo-bbbbbbb/app.py")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class FakeAnalyzer:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.seen = None

    def analyze(self, ref, commit_sha, source_dir, work_dir):
        self.seen = (ref, commit_sha, sorted(p.name for p in source_dir.iterdir()))
        if self.fail:
            raise SonarError("scanner exploded")
        return [Measurement("sonar.ncloc", 1, MeasurementStatus.MEASURED, "sonarqube")]


@pytest.fixture
def sessions():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def services(tmp_path):
    def make(analyzer):
        return Services(
            github=GitHubClient(API),
            analyzer=analyzer,
            raw=RawStore(tmp_path / "raw"),
            work_root=tmp_path / "work",
            limits=Limits(10_000_000, 10_000_000, 1000, 100_000),
        )

    return make


def mock_github(readme_status=200):
    respx.get(f"{API}/repos/octo/demo").respond(json=META)
    respx.get(f"{API}/repos/Octo/Demo/languages").respond(json={"Python": 11})
    respx.get(f"{API}/repos/Octo/Demo/commits").respond(json=[{"sha": SHA}])
    respx.get(f"{API}/repos/Octo/Demo/readme").respond(readme_status, text="# Demo")
    respx.get(f"{API}/repos/Octo/Demo/tarball/{SHA}").respond(content=tarball_bytes())


def submit(sessions, owner="octo", name="demo"):
    with sessions.begin() as s:
        return store.create_analysis(s, RepoRef(owner, name)).id


def load(sessions, analysis_id):
    with sessions() as s:
        a = s.get(AnalysisRow, analysis_id)
        return a, {m.key: m for m in a.measurements}, a.repository


def test_queue_empty(sessions, services):
    assert process_next(sessions, services(None)) is None


@respx.mock
def test_full_analysis(sessions, services, tmp_path):
    mock_github()
    analyzer = FakeAnalyzer()
    aid = submit(sessions)

    assert process_next(sessions, services(analyzer)) == aid

    analysis, ms, repo = load(sessions, aid)
    assert analysis.status == AnalysisStatus.COMPLETED
    assert analysis.commit_sha == SHA
    assert (repo.github_id, repo.owner, repo.full_name) == (42, "Octo", "octo/demo")
    assert ms["github.stars"].value == 7
    assert ms["github.license"].value == "MIT"
    assert ms["readme.present"].value is True
    assert ms["sonar.ncloc"].value == 1
    assert ms["sonar.status"].value == "ok"
    assert analyzer.seen == (RepoRef("Octo", "Demo"), SHA, ["app.py"])
    assert (tmp_path / "raw" / str(aid) / "README.md").read_text() == "# Demo"
    assert not any((tmp_path / "work").iterdir()), "source workspace must be wiped"


@respx.mock
def test_missing_readme_and_failed_scan_degrade_to_unavailable(sessions, services, tmp_path):
    mock_github(readme_status=404)
    aid = submit(sessions)
    process_next(sessions, services(FakeAnalyzer(fail=True)))

    analysis, ms, _ = load(sessions, aid)
    assert analysis.status == AnalysisStatus.COMPLETED
    assert ms["readme.present"].value is False
    assert ms["sonar.status"].status == MeasurementStatus.UNAVAILABLE
    assert "scanner exploded" in ms["sonar.status"].detail["reason"]
    assert not any((tmp_path / "work").iterdir())


@respx.mock
def test_sonar_not_configured(sessions, services):
    mock_github()
    aid = submit(sessions)
    process_next(sessions, services(None))
    _, ms, _ = load(sessions, aid)
    assert ms["sonar.status"].detail["reason"] == "SonarQube is not configured"


@respx.mock
def test_unknown_repository_fails_analysis(sessions, services):
    respx.get(f"{API}/repos/octo/gone").respond(404)
    aid = submit(sessions, name="gone")
    process_next(sessions, services(None))
    analysis, ms, _ = load(sessions, aid)
    assert analysis.status == AnalysisStatus.FAILED
    assert "not found" in analysis.error
    assert ms == {}


@respx.mock
def test_unexpected_crash_marks_failed_and_rolls_back(sessions, services):
    mock_github()

    class Crashing(FakeAnalyzer):
        def analyze(self, *a):
            raise RuntimeError("bug")

    aid = submit(sessions)
    process_next(sessions, services(Crashing()))
    analysis, ms, _ = load(sessions, aid)
    assert analysis.status == AnalysisStatus.FAILED
    assert "RuntimeError" in analysis.error
    assert ms == {}, "partial writes of a crashed run are rolled back"


@respx.mock
def test_renamed_repository_reuses_same_row(sessions, services):
    mock_github()
    respx.get(f"{API}/repos/octo/old-demo").respond(json=META)  # GitHub redirects renames
    first = submit(sessions)
    second = submit(sessions, name="old-demo")
    svc = services(None)
    process_next(sessions, svc)
    process_next(sessions, svc)
    _, _, repo1 = load(sessions, first)
    _, _, repo2 = load(sessions, second)
    assert repo1.id == repo2.id
