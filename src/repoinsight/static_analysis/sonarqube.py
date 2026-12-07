"""SonarQube integration: run the scanner on extracted sources, then read results back.

Flow: sonar-scanner uploads a report -> SonarQube's Compute Engine (CE) processes it
asynchronously -> we poll the CE task -> read measures and the quality gate via Web API.

Static analysis only: the scanner parses files, it never runs the repository's code.
Untrusted repository content must not be able to redirect the scanner (and its token)
to another server, so the repo's own sonar-project.properties is never read and the
scanner process gets a minimal environment without platform secrets.
"""

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from repoinsight.domain import Measurement, MeasurementStatus, RepoRef
from repoinsight.execution.policy import TEST_CODE_GLOBS

SOURCE = "sonarqube"

# Languages whose results we compare. Other files are excluded so that metrics stay
# comparable across repositories (see docs/decisions/0001-sonarqube-integration.md).
INCLUSIONS = ",".join(f"**/*.{ext}" for ext in ("py", "js", "jsx", "mjs", "cjs", "ts", "tsx"))
EXCLUSIONS = ",".join(
    (
        "**/node_modules/**",
        "**/vendor/**",
        "**/dist/**",
        "**/build/**",
        "**/.venv/**",
        "**/venv/**",
        "**/site-packages/**",
        "**/*.min.js",
    )
)

METRICS = (
    "ncloc",
    "files",
    "functions",
    "complexity",
    "cognitive_complexity",
    "duplicated_lines_density",
    "duplicated_blocks",
    "comment_lines_density",
    "bugs",
    "vulnerabilities",
    "code_smells",
    "security_hotspots",
    "sqale_index",
    "sqale_debt_ratio",
    "sqale_rating",
    "reliability_rating",
    "security_rating",
    "ncloc_language_distribution",
)


class SonarError(Exception):
    pass


def project_key(ref: RepoRef) -> str:
    # GitHub names are case-insensitive; Sonar keys are not. ':' and '.' are allowed.
    return f"gh:{ref.owner}:{ref.name}".lower()


class SonarQubeClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        timeout_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ):
        self._http = httpx.Client(
            base_url=base_url,
            auth=(token, ""),  # token as basic-auth login: supported by all recent versions
            timeout=timeout_s,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def _get(self, path: str, **params: Any) -> dict[str, Any]:
        try:
            resp = self._http.get(path, params=params)
        except httpx.HTTPError as exc:
            raise SonarError(f"network error talking to SonarQube: {exc!r}") from exc
        if resp.status_code >= 400:
            raise SonarError(f"SonarQube {path} -> HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.json()

    def system_status(self) -> str:
        return self._get("/api/system/status")["status"]

    def wait_for_task(self, task_id: str, timeout_s: float, poll_s: float = 2.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_s
        while True:
            task = self._get("/api/ce/task", id=task_id)["task"]
            if task["status"] == "SUCCESS":
                return task
            if task["status"] in ("FAILED", "CANCELED"):
                raise SonarError(f"CE task {task_id} {task['status']}: {task.get('errorMessage')}")
            if time.monotonic() > deadline:
                raise SonarError(f"CE task {task_id} still {task['status']} after {timeout_s}s")
            time.sleep(poll_s)

    def measures(self, key: str, metrics: tuple[str, ...]) -> dict[str, str]:
        data = self._get("/api/measures/component", component=key, metricKeys=",".join(metrics))
        return {m["metric"]: m["value"] for m in data["component"]["measures"] if "value" in m}

    def quality_gate(self, key: str) -> dict[str, Any]:
        return self._get("/api/qualitygates/project_status", projectKey=key)["projectStatus"]


@dataclass(frozen=True)
class ScannerConfig:
    scanner_bin: str
    host_url: str
    token: str
    timeout_s: int
    user_home: Path  # scanner cache (plugins, JRE); persisted between runs


def run_scanner(
    config: ScannerConfig,
    *,
    source_dir: Path,
    work_dir: Path,
    key: str,
    name: str,
    version: str,
    coverage_report: Path | None = None,
) -> str:
    """Run sonar-scanner and return the CE task id of the submitted report."""
    # The scanner reads sonar-project.properties from the project base dir unless told
    # otherwise; point it at an empty file we control.
    settings_file = work_dir / "scanner.properties"
    settings_file.write_text("")
    scanner_work = work_dir / "scannerwork"

    cmd = [
        config.scanner_bin,
        f"-Dproject.settings={settings_file}",
        f"-Dsonar.host.url={config.host_url}",
        f"-Dsonar.projectKey={key}",
        f"-Dsonar.projectName={name}",
        f"-Dsonar.projectVersion={version}",
        f"-Dsonar.projectBaseDir={source_dir}",
        "-Dsonar.sources=.",
        f"-Dsonar.working.directory={scanner_work}",
        f"-Dsonar.inclusions={INCLUSIONS}",
        f"-Dsonar.exclusions={EXCLUSIONS}",
        "-Dsonar.scm.disabled=true",  # tarballs carry no .git
        "-Dsonar.sourceEncoding=UTF-8",
    ]
    if coverage_report is not None:  # Cobertura XML produced by the sandbox test run
        cmd += [
            f"-Dsonar.python.coverage.reportPaths={coverage_report}",
            # Coverage of production code only: test files are not "uncovered code".
            f"-Dsonar.coverage.exclusions={','.join(TEST_CODE_GLOBS)}",
        ]
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(work_dir),
        "SONAR_USER_HOME": str(config.user_home),
        "SONAR_TOKEN": config.token,
    }
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            cmd, env=env, cwd=work_dir, capture_output=True, text=True, timeout=config.timeout_s
        )
    except subprocess.TimeoutExpired as exc:
        raise SonarError(f"sonar-scanner timed out after {config.timeout_s}s") from exc
    except FileNotFoundError as exc:
        raise SonarError(f"sonar-scanner not found: {config.scanner_bin}") from exc
    if proc.returncode != 0:
        tail = (proc.stdout + proc.stderr)[-2000:]
        raise SonarError(f"sonar-scanner exited with {proc.returncode}:\n{tail}")

    return _read_task_id(scanner_work / "report-task.txt")


def _read_task_id(report_task: Path) -> str:
    if not report_task.is_file():
        raise SonarError(f"scanner produced no {report_task.name}")
    for line in report_task.read_text().splitlines():
        if line.startswith("ceTaskId="):
            return line.split("=", 1)[1].strip()
    raise SonarError("ceTaskId missing from report-task.txt")


def _parse_value(raw: str) -> Any:
    try:
        number = float(raw)
    except ValueError:
        return raw  # e.g. ncloc_language_distribution "py=120;js=40"
    return int(number) if number.is_integer() else number


def to_measurements(
    raw_measures: dict[str, str],
    quality_gate: dict[str, Any],
    *,
    task_id: str,
    coverage_imported: bool = False,
) -> list[Measurement]:
    detail = {"ce_task_id": task_id}
    out = [
        Measurement(
            f"sonar.{m}",
            _parse_value(raw_measures[m]),
            MeasurementStatus.MEASURED,
            SOURCE,
            detail=detail,
        )
        if m in raw_measures
        else Measurement.unavailable(
            f"sonar.{m}", SOURCE, "not reported by SonarQube (language, configuration or no data)"
        )
        for m in METRICS
    ]
    # SonarQube reports coverage=0 when no coverage report was imported, so its value is
    # only trusted when we imported one (from the sandbox test run).
    if coverage_imported and "coverage" in raw_measures:
        coverage = Measurement(
            "sonar.coverage",
            _parse_value(raw_measures["coverage"]),
            MeasurementStatus.MEASURED,
            SOURCE,
            detail={**detail, "report": "pytest-cov, sandbox test run"},
        )
    else:
        coverage = Measurement.unavailable(
            "sonar.coverage",
            SOURCE,
            "no coverage report imported: tests were not executed in the sandbox",
        )
    out.append(coverage)
    out.append(
        Measurement(
            "sonar.quality_gate",
            quality_gate["status"],
            MeasurementStatus.MEASURED,
            SOURCE,
            detail={**detail, "conditions": quality_gate.get("conditions", [])},
        )
    )
    return out


class SonarQubeAnalyzer:
    """Static analysis step used by the pipeline."""

    def __init__(self, client: SonarQubeClient, config: ScannerConfig, task_timeout_s: int):
        self.client = client
        self.config = config
        self.task_timeout_s = task_timeout_s

    def analyze(
        self,
        ref: RepoRef,
        commit_sha: str,
        source_dir: Path,
        work_dir: Path,
        coverage_report: Path | None = None,
    ) -> list[Measurement]:
        key = project_key(ref)
        task_id = run_scanner(
            self.config,
            source_dir=source_dir,
            work_dir=work_dir,
            key=key,
            name=ref.full_name,
            version=commit_sha[:12],
            coverage_report=coverage_report,
        )
        self.client.wait_for_task(task_id, self.task_timeout_s)
        metrics = (*METRICS, "coverage") if coverage_report else METRICS
        return to_measurements(
            self.client.measures(key, metrics),
            self.client.quality_gate(key),
            task_id=task_id,
            coverage_imported=coverage_report is not None,
        )
