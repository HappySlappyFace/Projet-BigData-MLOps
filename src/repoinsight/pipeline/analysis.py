"""End-to-end analysis of one repository.

Steps: GitHub metadata -> pin head commit -> README (+ rule-based analysis) ->
source archive -> repository structure -> tests in the isolated sandbox (if enabled) ->
static analysis (with their coverage).
A failure of the metadata step fails the analysis; later steps degrade to 'unavailable'
measurements with the reason, so a partial report is still produced and stays honest.
"""

import json
import logging
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sqlalchemy.orm import Session

from repoinsight.collection.archive import ArchiveRejected, extract_tarball
from repoinsight.collection.github import GitHubClient, GitHubError, repository_measurements
from repoinsight.documentation.readme import analyze_readme, readme_unavailable
from repoinsight.domain import AnalysisStatus, Measurement, MeasurementStatus, RepoRef
from repoinsight.execution import results as sandbox_results
from repoinsight.execution.client import ExecutionError, SandboxClient
from repoinsight.execution.policy import NotTestable, plan_tests
from repoinsight.static_analysis import structure
from repoinsight.static_analysis.sonarqube import SonarError
from repoinsight.storage import analyses as store
from repoinsight.storage.db import AnalysisRow
from repoinsight.storage.raw import RawStore

log = logging.getLogger(__name__)


class StaticAnalyzer(Protocol):
    def analyze(
        self,
        ref: RepoRef,
        commit_sha: str,
        source_dir: Path,
        work_dir: Path,
        coverage_report: Path | None = None,
    ) -> list[Measurement]: ...


@dataclass(frozen=True)
class Limits:
    max_archive_bytes: int
    max_extracted_bytes: int
    max_archive_members: int
    max_readme_bytes: int


@dataclass
class Services:
    github: GitHubClient
    analyzer: StaticAnalyzer | None  # None when SonarQube is not configured
    sandbox: SandboxClient | None  # None when isolated execution is disabled
    raw: RawStore
    work_root: Path
    limits: Limits


def run_analysis(session: Session, analysis: AnalysisRow, svc: Services) -> None:
    """Execute every step for `analysis` (already marked running) and record the outcome.

    Unexpected exceptions propagate: the caller rolls back and marks the analysis failed.
    """
    owner, name = analysis.requested_full_name.split("/", 1)
    ref = RepoRef(owner, name)
    try:
        ref = _collect_metadata(session, analysis, ref, svc)
    except GitHubError as exc:
        store.finish_analysis(analysis, AnalysisStatus.FAILED, str(exc))
        return
    _collect_readme(session, analysis, ref, svc)
    _analyze_source(session, analysis, ref, svc)
    store.finish_analysis(analysis, AnalysisStatus.COMPLETED)


def _collect_metadata(
    session: Session, analysis: AnalysisRow, ref: RepoRef, svc: Services
) -> RepoRef:
    meta = svc.github.get_repository(ref)
    svc.raw.put(analysis.id, "github_repository.json", json.dumps(meta).encode())
    # Use the canonical name GitHub returns (handles renames and case differences).
    ref = RepoRef(meta["owner"]["login"], meta["name"])
    analysis.repository = store.resolve_repository(session, meta["id"], ref.owner, ref.name)

    languages = svc.github.get_languages(ref)
    analysis.commit_sha = svc.github.get_head_commit_sha(ref)
    store.add_measurements(session, analysis, repository_measurements(meta, languages))
    return ref


def _collect_readme(session: Session, analysis: AnalysisRow, ref: RepoRef, svc: Services) -> None:
    try:
        readme = svc.github.get_readme(ref, svc.limits.max_readme_bytes)
    except GitHubError as exc:
        m = Measurement.unavailable("readme.present", "github", str(exc))
        store.add_measurements(session, analysis, [m, *readme_unavailable(str(exc))])
        return
    present = readme is not None
    m = Measurement("readme.present", present, MeasurementStatus.MEASURED, "github")
    store.add_measurements(session, analysis, [m])
    if readme is None:
        store.add_measurements(session, analysis, readme_unavailable("repository has no README"))
        return
    svc.raw.put(analysis.id, "README.md", readme.encode())
    store.add_measurements(session, analysis, analyze_readme(readme))


def _analyze_source(session: Session, analysis: AnalysisRow, ref: RepoRef, svc: Services) -> None:
    """Download the pinned commit once: structure, tests (sandbox), then the static scan.

    Nothing from the tree is executed here; only the sandbox runs repository code.
    """
    svc.work_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"{analysis.id}-", dir=svc.work_root))
    try:
        try:
            source_dir = _fetch_source(analysis, ref, svc, work)
        except (GitHubError, ArchiveRejected) as exc:
            reason = f"source code unavailable: {exc}"[:2000]
            store.add_measurements(
                session,
                analysis,
                [
                    *structure.unavailable(reason),
                    Measurement.unavailable("tests.status", sandbox_results.SOURCE, reason)
                    if svc.sandbox
                    else _tests_disabled(),
                    _sonar_unavailable(reason if svc.analyzer else "SonarQube is not configured"),
                ],
            )
            return
        store.add_measurements(session, analysis, structure.inspect_tree(source_dir))
        coverage_report = _run_tests(session, analysis, source_dir, work, svc)
        _run_static_analysis(session, analysis, ref, source_dir, work, svc, coverage_report)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _fetch_source(analysis: AnalysisRow, ref: RepoRef, svc: Services, work: Path) -> Path:
    archive = work / "source.tar.gz"
    svc.github.download_tarball(ref, analysis.commit_sha, archive, svc.limits.max_archive_bytes)
    source_dir = extract_tarball(
        archive,
        work / "src",
        max_bytes=svc.limits.max_extracted_bytes,
        max_members=svc.limits.max_archive_members,
    )
    archive.unlink()
    return source_dir


def _run_tests(
    session: Session, analysis: AnalysisRow, source_dir: Path, work: Path, svc: Services
) -> Path | None:
    """Run the project's tests in the microVM. Returns a coverage report for SonarQube."""
    if svc.sandbox is None:
        store.add_measurements(session, analysis, [_tests_disabled()])
        return None
    try:
        plan = plan_tests(source_dir)
    except NotTestable as exc:
        store.add_measurements(
            session,
            analysis,
            [
                Measurement(
                    "tests.status",
                    "no_tests",
                    MeasurementStatus.COMPUTED,
                    "repoinsight",
                    detail={"reason": str(exc)},
                )
            ],
        )
        return None
    try:
        raw = svc.sandbox.run(source_dir, plan.job())
        measurements = sandbox_results.to_measurements(raw)
    except (ExecutionError, sandbox_results.OutputRejected) as exc:
        reason = f"sandbox run failed: {exc}"[:2000]
        store.add_measurements(
            session,
            analysis,
            [Measurement.unavailable("tests.status", sandbox_results.SOURCE, reason)],
        )
        return None

    # Keep what the VM produced (capped, untrusted text) for traceability.
    svc.raw.put(analysis.id, "sandbox_result.json", json.dumps(raw.result).encode())
    for name, data in raw.files.items():
        svc.raw.put(analysis.id, "sandbox_" + name.replace("/", "_"), data)
    store.add_measurements(session, analysis, measurements)

    coverage = raw.files.get("coverage.xml")
    if coverage is None:
        return None
    try:
        rewritten = sandbox_results.rebase_coverage(coverage, source_dir)
    except sandbox_results.OutputRejected:
        log.warning("analysis %s: unusable coverage report ignored", analysis.id)
        return None
    report = work / "coverage.xml"
    report.write_bytes(rewritten)
    return report


def _run_static_analysis(
    session: Session,
    analysis: AnalysisRow,
    ref: RepoRef,
    source_dir: Path,
    work: Path,
    svc: Services,
    coverage_report: Path | None,
) -> None:
    if svc.analyzer is None:
        store.add_measurements(
            session, analysis, [_sonar_unavailable("SonarQube is not configured")]
        )
        return
    try:
        measurements = svc.analyzer.analyze(
            ref, analysis.commit_sha, source_dir, work, coverage_report
        )
    except SonarError as exc:
        measurements = [_sonar_unavailable(str(exc)[:2000])]
    else:
        measurements.append(
            Measurement("sonar.status", "ok", MeasurementStatus.MEASURED, "sonarqube")
        )
    store.add_measurements(session, analysis, measurements)


def _sonar_unavailable(reason: str) -> Measurement:
    return Measurement.unavailable("sonar.status", "sonarqube", reason)


def _tests_disabled() -> Measurement:
    return Measurement.unavailable(
        "tests.status",
        sandbox_results.SOURCE,
        "isolated execution is disabled: repository code is never run outside the sandbox",
    )
