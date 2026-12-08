import io
import tarfile

import pytest
import respx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from repoinsight.collection.github import GitHubClient
from repoinsight.domain import AnalysisStatus, Measurement, MeasurementStatus, RepoRef
from repoinsight.execution.client import ExecutionError
from repoinsight.execution.results import RawResult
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


def tarball_bytes(with_tests: bool = False) -> bytes:
    files = {"app.py": b"print('hi')"}
    if with_tests:
        files["tests/test_app.py"] = b"def test_ok():\n    assert True\n"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(f"Octo-Demo-bbbbbbb/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


JUNIT = (
    b'<testsuites><testsuite tests="3" failures="1" errors="0" skipped="0" time="0.5"/>'
    b"</testsuites>"
)
COVERAGE = (
    b'<?xml version="1.0" ?><coverage line-rate="0.8">'
    b"<sources><source>/work/src</source></sources><packages><package name='p'><classes>"
    b'<class name="app" filename="app.py" line-rate="0.8"/>'
    b"</classes></package></packages></coverage>"
)


class FakeSandbox:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.job = None

    def run(self, source, job):
        self.job = job
        if self.fail:
            raise ExecutionError("sandbox run ended with outcome 'timeout'")
        steps = [
            {"name": "venv", "exit_code": 0, "timed_out": False},
            {"name": "tests", "exit_code": 1, "timed_out": False, "duration_s": 1.2},
        ]
        return RawResult(
            {"version": 1, "steps": steps},
            {"junit.xml": JUNIT, "coverage.xml": COVERAGE, "logs/tests.txt": b"1 failed"},
        )


class FakeAnalyzer:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.seen = None

    def analyze(self, ref, commit_sha, source_dir, work_dir, coverage_report=None):
        self.seen = (ref, commit_sha, sorted(p.name for p in source_dir.iterdir()))
        self.coverage = coverage_report.read_bytes() if coverage_report else None
        self.source_dir = source_dir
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
    def make(analyzer, sandbox=None):
        return Services(
            github=GitHubClient(API),
            analyzer=analyzer,
            sandbox=sandbox,
            raw=RawStore(tmp_path / "raw"),
            work_root=tmp_path / "work",
            limits=Limits(10_000_000, 10_000_000, 1000, 100_000),
        )

    return make


def mock_github(readme_status=200, with_tests=False):
    respx.get(f"{API}/repos/octo/demo").respond(json=META)
    respx.get(f"{API}/repos/Octo/Demo/languages").respond(json={"Python": 11})
    respx.get(f"{API}/repos/Octo/Demo/commits").respond(json=[{"sha": SHA}])
    respx.get(f"{API}/repos/Octo/Demo/readme").respond(readme_status, text="# Demo")
    respx.get(f"{API}/repos/Octo/Demo/tarball/{SHA}").respond(content=tarball_bytes(with_tests))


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
    assert ms["readme.heading_count"].value == 1
    assert ms["readme.has_installation"].value is False
    assert ms["repo.file_count"].value == 1
    assert ms["repo.ci"].status == MeasurementStatus.COMPUTED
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
    assert ms["readme.has_installation"].status == MeasurementStatus.UNAVAILABLE
    assert ms["readme.word_count"].detail["reason"] == "repository has no README"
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
    assert ms["repo.file_count"].value == 1  # structure needs neither SonarQube nor the sandbox


@respx.mock
def test_source_download_failure_marks_structure_unavailable(sessions, services):
    mock_github()
    respx.get(f"{API}/repos/Octo/Demo/tarball/{SHA}").respond(500)
    aid = submit(sessions)
    process_next(sessions, services(FakeAnalyzer()))
    analysis, ms, _ = load(sessions, aid)
    assert analysis.status == AnalysisStatus.COMPLETED
    assert ms["readme.present"].value is True
    for key in ("repo.file_count", "repo.ci", "sonar.status"):
        assert ms[key].status == MeasurementStatus.UNAVAILABLE
        assert ms[key].detail["reason"].startswith("source code unavailable")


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


@respx.mock
def test_tests_unavailable_when_sandbox_disabled(sessions, services):
    mock_github(with_tests=True)
    aid = submit(sessions)
    process_next(sessions, services(FakeAnalyzer()))
    _, ms, _ = load(sessions, aid)
    assert ms["tests.status"].status == MeasurementStatus.UNAVAILABLE
    assert "disabled" in ms["tests.status"].detail["reason"]


@respx.mock
def test_sandbox_results_and_coverage_reach_the_scan(sessions, services, tmp_path):
    mock_github(with_tests=True)
    analyzer, sandbox = FakeAnalyzer(), FakeSandbox()
    aid = submit(sessions)
    process_next(sessions, services(analyzer, sandbox))

    analysis, ms, _ = load(sessions, aid)
    assert analysis.status == AnalysisStatus.COMPLETED
    assert sandbox.job == {"requirements": [], "install_project": False, "extras": [], "groups": []}
    assert ms["tests.status"].value == "failed"
    assert (ms["tests.total"].value, ms["tests.passed"].value, ms["tests.failed"].value) == (
        3,
        2,
        1,
    )
    assert ms["tests.status"].source == "sandbox"
    # coverage handed to SonarQube, re-based onto the host copy of the source
    assert f"<source>{analyzer.source_dir}</source>".encode() in analyzer.coverage
    assert b"/work/src" not in analyzer.coverage
    assert (tmp_path / "raw" / str(aid) / "sandbox_logs_tests.txt").read_bytes() == b"1 failed"
    assert not any((tmp_path / "work").iterdir())


@respx.mock
def test_no_test_files_is_computed_no_tests(sessions, services):
    mock_github(with_tests=False)
    sandbox = FakeSandbox()
    aid = submit(sessions)
    process_next(sessions, services(FakeAnalyzer(), sandbox))
    _, ms, _ = load(sessions, aid)
    assert sandbox.job is None, "no VM is started for a project without tests"
    assert ms["tests.status"].value == "no_tests"
    assert ms["tests.status"].status == MeasurementStatus.COMPUTED


@respx.mock
def test_sandbox_failure_degrades_to_unavailable_and_scan_still_runs(sessions, services):
    mock_github(with_tests=True)
    analyzer = FakeAnalyzer()
    aid = submit(sessions)
    process_next(sessions, services(analyzer, FakeSandbox(fail=True)))
    analysis, ms, _ = load(sessions, aid)
    assert analysis.status == AnalysisStatus.COMPLETED
    assert ms["tests.status"].status == MeasurementStatus.UNAVAILABLE
    assert "timeout" in ms["tests.status"].detail["reason"]
    assert ms["sonar.status"].value == "ok"
    assert analyzer.coverage is None
