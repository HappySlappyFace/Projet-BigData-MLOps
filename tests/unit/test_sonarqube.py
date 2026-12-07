import json
import stat

import pytest
import respx

from repoinsight.domain import MeasurementStatus, RepoRef
from repoinsight.static_analysis.sonarqube import (
    METRICS,
    ScannerConfig,
    SonarError,
    SonarQubeClient,
    project_key,
    run_scanner,
    to_measurements,
)

SONAR = "http://sonar.test"


def test_project_key_is_lowercase_and_namespaced():
    assert project_key(RepoRef("Octo-Org", "My.Repo_1")) == "gh:octo-org:my.repo_1"


@respx.mock
def test_wait_for_task_until_success():
    respx.get(f"{SONAR}/api/ce/task").mock(
        side_effect=[
            respx.MockResponse(json={"task": {"status": "IN_PROGRESS"}}),
            respx.MockResponse(json={"task": {"status": "SUCCESS", "id": "T1"}}),
        ]
    )
    task = SonarQubeClient(SONAR, "tok").wait_for_task("T1", timeout_s=5, poll_s=0)
    assert task["status"] == "SUCCESS"


@respx.mock
def test_wait_for_task_failure():
    respx.get(f"{SONAR}/api/ce/task").respond(
        json={"task": {"status": "FAILED", "errorMessage": "boom"}}
    )
    with pytest.raises(SonarError, match="boom"):
        SonarQubeClient(SONAR, "tok").wait_for_task("T1", timeout_s=5, poll_s=0)


@respx.mock
def test_measures_skip_entries_without_value():
    respx.get(f"{SONAR}/api/measures/component").respond(
        json={
            "component": {
                "measures": [
                    {"metric": "ncloc", "value": "120"},
                    {"metric": "new_bugs", "period": {"value": "0"}},
                ]
            }
        }
    )
    assert SonarQubeClient(SONAR, "tok").measures("k", ("ncloc", "new_bugs")) == {"ncloc": "120"}


@respx.mock
def test_http_errors_become_sonar_errors():
    respx.get(f"{SONAR}/api/system/status").respond(401, text="Unauthorized")
    with pytest.raises(SonarError, match="401"):
        SonarQubeClient(SONAR, "tok").system_status()


def test_to_measurements_never_turns_missing_into_zero():
    ms = {
        m.key: m
        for m in to_measurements(
            {
                "ncloc": "120",
                "duplicated_lines_density": "3.4",
                "ncloc_language_distribution": "py=120",
            },
            {"status": "OK", "conditions": []},
            task_id="T1",
        )
    }
    assert ms["sonar.ncloc"].value == 120
    assert ms["sonar.duplicated_lines_density"].value == 3.4
    assert ms["sonar.ncloc_language_distribution"].value == "py=120"
    assert ms["sonar.coverage"].status is MeasurementStatus.UNAVAILABLE
    assert ms["sonar.coverage"].value is None
    assert ms["sonar.quality_gate"].value == "OK"
    assert len(ms) == len(METRICS) + 2  # + coverage, quality gate


def test_sonar_default_zero_coverage_is_not_reported_as_measured():
    # Observed on SonarQube 26.12: coverage=0.0 is returned when no report was imported.
    ms = {m.key: m for m in to_measurements({"coverage": "0.0"}, {"status": "OK"}, task_id="T1")}
    assert ms["sonar.coverage"].status is MeasurementStatus.UNAVAILABLE
    assert ms["sonar.coverage"].value is None
    assert "no coverage report" in ms["sonar.coverage"].detail["reason"]


FAKE_SCANNER = """#!/usr/bin/env python3
import json, os, pathlib, sys
props = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("-D"))
out = pathlib.Path(os.environ["HOME"]) / "invocation.json"
out.write_text(json.dumps({"props": props, "env": dict(os.environ)}))
work = pathlib.Path(props["sonar.working.directory"])
work.mkdir(parents=True, exist_ok=True)
(work / "report-task.txt").write_text("projectKey=x\\nceTaskId=AX-TASK-1\\n")
"""


@pytest.fixture
def fake_scanner(tmp_path):
    path = tmp_path / "sonar-scanner"
    path.write_text(FAKE_SCANNER)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def config(scanner, tmp_path):
    return ScannerConfig(str(scanner), SONAR, "sq-token", timeout_s=30, user_home=tmp_path / "home")


def test_run_scanner_isolates_secrets_and_repo_settings(fake_scanner, tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "must-not-leak")
    monkeypatch.setenv("DATABASE_URL", "must-not-leak")
    src, work = tmp_path / "src", tmp_path / "work"
    src.mkdir()
    work.mkdir()
    # A malicious repository trying to redirect the scanner (and its token) elsewhere:
    (src / "sonar-project.properties").write_text("sonar.host.url=https://attacker.example\n")

    task_id = run_scanner(
        config(fake_scanner, tmp_path),
        source_dir=src,
        work_dir=work,
        key="gh:o:r",
        name="o/r",
        version="abc",
    )

    assert task_id == "AX-TASK-1"
    call = json.loads((work / "invocation.json").read_text())
    assert call["props"]["sonar.host.url"] == SONAR
    assert call["props"]["project.settings"] == str(work / "scanner.properties")
    assert call["props"]["sonar.projectBaseDir"] == str(src)
    assert call["env"]["SONAR_TOKEN"] == "sq-token"
    assert "GITHUB_TOKEN" not in call["env"] and "DATABASE_URL" not in call["env"]
    assert "sq-token" not in json.dumps(call["props"])  # token never on the command line


def test_missing_scanner_binary(tmp_path):
    bad = ScannerConfig("/nonexistent/sonar-scanner", SONAR, "t", 30, tmp_path)
    with pytest.raises(SonarError, match="not found"):
        run_scanner(bad, source_dir=tmp_path, work_dir=tmp_path, key="k", name="n", version="v")


def test_scanner_non_zero_exit_reports_output(tmp_path):
    failing = tmp_path / "sonar-scanner"
    failing.write_text("#!/bin/sh\necho 'ERROR: something broke'\nexit 2\n")
    failing.chmod(0o755)
    with pytest.raises(SonarError, match="something broke"):
        run_scanner(
            config(failing, tmp_path),
            source_dir=tmp_path,
            work_dir=tmp_path,
            key="k",
            name="n",
            version="v",
        )
