"""Job processing: analyses are queued as 'pending' rows in PostgreSQL and claimed by
workers with SELECT ... FOR UPDATE SKIP LOCKED. No message broker is needed at this
scale; the dashboard/API only has to insert a row to submit work.
"""

import logging
import time
import uuid

from sqlalchemy.orm import sessionmaker

from repoinsight.collection.github import GitHubClient
from repoinsight.config import Settings
from repoinsight.domain import AnalysisStatus
from repoinsight.execution.client import SandboxClient
from repoinsight.pipeline.analysis import Limits, Services, run_analysis
from repoinsight.static_analysis.sonarqube import ScannerConfig, SonarQubeAnalyzer, SonarQubeClient
from repoinsight.storage import analyses as store
from repoinsight.storage.db import AnalysisRow
from repoinsight.storage.raw import RawStore

log = logging.getLogger(__name__)


def build_services(settings: Settings) -> Services:
    github_token = settings.github_token.get_secret_value() if settings.github_token else None
    analyzer = None
    if settings.sonar_token:
        token = settings.sonar_token.get_secret_value()
        analyzer = SonarQubeAnalyzer(
            SonarQubeClient(settings.sonar_url, token),
            ScannerConfig(
                scanner_bin=settings.sonar_scanner_bin,
                host_url=settings.sonar_url,
                token=token,
                timeout_s=settings.sonar_scanner_timeout_s,
                user_home=settings.sonar_user_home.resolve(),
            ),
            task_timeout_s=settings.sonar_task_timeout_s,
        )
    return Services(
        github=GitHubClient(settings.github_api_url, github_token),
        analyzer=analyzer,
        sandbox=(
            SandboxClient(settings.spool_dir.resolve(), settings.execution_wait_s)
            if settings.execution_enabled
            else None
        ),
        raw=RawStore(settings.raw_data_dir),
        work_root=settings.work_dir.resolve(),
        limits=Limits(
            max_archive_bytes=settings.max_archive_bytes,
            max_extracted_bytes=settings.max_extracted_bytes,
            max_archive_members=settings.max_archive_members,
            max_readme_bytes=settings.max_readme_bytes,
        ),
    )


def process_next(session_factory: sessionmaker, svc: Services) -> uuid.UUID | None:
    """Claim and run one pending analysis. Returns its id, or None if the queue is empty."""
    with session_factory.begin() as session:
        analysis = store.claim_next_pending(session)
        if analysis is None:
            return None
        analysis_id = analysis.id  # claim is committed: other workers now skip it

    with session_factory() as session:
        try:
            run_analysis(session, session.get(AnalysisRow, analysis_id), svc)
            session.commit()
        except Exception as exc:
            log.exception("analysis %s crashed", analysis_id)
            session.rollback()
            analysis = session.get(AnalysisRow, analysis_id)
            store.finish_analysis(analysis, AnalysisStatus.FAILED, f"internal error: {exc!r}")
            session.commit()
    return analysis_id


def run_worker(session_factory: sessionmaker, svc: Services, poll_s: float = 5.0) -> None:
    log.info("worker started")
    while True:
        if process_next(session_factory, svc) is None:
            time.sleep(poll_s)
