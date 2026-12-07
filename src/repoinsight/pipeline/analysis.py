"""End-to-end analysis of one repository.

Steps: GitHub metadata -> pin head commit -> README -> source archive -> static analysis.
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
from repoinsight.domain import AnalysisStatus, Measurement, MeasurementStatus, RepoRef
from repoinsight.static_analysis.sonarqube import SonarError
from repoinsight.storage import analyses as store
from repoinsight.storage.db import AnalysisRow
from repoinsight.storage.raw import RawStore

log = logging.getLogger(__name__)


class StaticAnalyzer(Protocol):
    def analyze(
        self, ref: RepoRef, commit_sha: str, source_dir: Path, work_dir: Path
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
    else:
        if readme is not None:
            svc.raw.put(analysis.id, "README.md", readme.encode())
        m = Measurement("readme.present", readme is not None, MeasurementStatus.MEASURED, "github")
    store.add_measurements(session, analysis, [m])


def _analyze_source(session: Session, analysis: AnalysisRow, ref: RepoRef, svc: Services) -> None:
    if svc.analyzer is None:
        store.add_measurements(
            session,
            analysis,
            [Measurement.unavailable("sonar.status", "sonarqube", "SonarQube is not configured")],
        )
        return

    svc.work_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"{analysis.id}-", dir=svc.work_root))
    try:
        archive = work / "source.tar.gz"
        svc.github.download_tarball(ref, analysis.commit_sha, archive, svc.limits.max_archive_bytes)
        source_dir = extract_tarball(
            archive,
            work / "src",
            max_bytes=svc.limits.max_extracted_bytes,
            max_members=svc.limits.max_archive_members,
        )
        archive.unlink()
        measurements = svc.analyzer.analyze(ref, analysis.commit_sha, source_dir, work)
    except (GitHubError, ArchiveRejected, SonarError) as exc:
        measurements = [Measurement.unavailable("sonar.status", "sonarqube", str(exc)[:2000])]
    else:
        measurements.append(
            Measurement("sonar.status", "ok", MeasurementStatus.MEASURED, "sonarqube")
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)
    store.add_measurements(session, analysis, measurements)
