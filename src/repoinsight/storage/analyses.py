"""Persistence operations for analyses, repositories and measurements."""

import uuid
from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from repoinsight.domain import AnalysisStatus, Measurement, RepoRef, utcnow
from repoinsight.storage.db import AnalysisRow, MeasurementRow, RepositoryRow


def create_analysis(session: Session, ref: RepoRef) -> AnalysisRow:
    analysis = AnalysisRow(requested_full_name=ref.full_name, status=AnalysisStatus.PENDING)
    session.add(analysis)
    session.flush()
    return analysis


def get_analysis(session: Session, analysis_id: uuid.UUID) -> AnalysisRow | None:
    return session.get(AnalysisRow, analysis_id)


def claim_next_pending(session: Session) -> AnalysisRow | None:
    """Atomically take the oldest pending analysis; safe with several workers (Postgres)."""
    analysis = session.scalar(
        select(AnalysisRow)
        .where(AnalysisRow.status == AnalysisStatus.PENDING)
        .order_by(AnalysisRow.requested_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if analysis is None:
        return None
    analysis.status = AnalysisStatus.RUNNING
    analysis.started_at = utcnow()
    session.flush()
    return analysis


def resolve_repository(session: Session, github_id: int, owner: str, name: str) -> RepositoryRow:
    """Find the repository by GitHub id (stable across renames), else create it."""
    repo = session.scalar(select(RepositoryRow).where(RepositoryRow.github_id == github_id))
    if repo is None:
        repo = RepositoryRow(github_id=github_id)
        session.add(repo)
    repo.owner, repo.name = owner, name
    repo.full_name = f"{owner}/{name}".lower()
    session.flush()
    return repo


def add_measurements(
    session: Session, analysis: AnalysisRow, measurements: Iterable[Measurement]
) -> None:
    for m in measurements:
        session.add(
            MeasurementRow(
                analysis_id=analysis.id,
                key=m.key,
                value=m.value,
                status=m.status,
                source=m.source,
                collected_at=m.collected_at,
                detail=m.detail,
            )
        )
    session.flush()


def finish_analysis(
    analysis: AnalysisRow, status: AnalysisStatus, error: str | None = None
) -> None:
    analysis.status = status
    analysis.error = error
    analysis.finished_at = utcnow()


def list_analyses(session: Session, limit: int = 20) -> list[AnalysisRow]:
    return list(
        session.scalars(select(AnalysisRow).order_by(AnalysisRow.requested_at.desc()).limit(limit))
    )


def count_by_status(session: Session) -> dict[str, int]:
    rows = session.execute(select(AnalysisRow.status, func.count()).group_by(AnalysisRow.status))
    return {status: n for status, n in rows}


def list_repositories(session: Session) -> list[RepositoryRow]:
    """Repositories with at least one analysis, alphabetically."""
    return list(session.scalars(select(RepositoryRow).order_by(RepositoryRow.full_name)))


def completed_analyses(session: Session, repository_id: int | None = None) -> list[AnalysisRow]:
    """Completed analyses with their measurements loaded, oldest first."""
    query = (
        select(AnalysisRow)
        .where(AnalysisRow.status == AnalysisStatus.COMPLETED)
        .options(selectinload(AnalysisRow.measurements), selectinload(AnalysisRow.repository))
        .order_by(AnalysisRow.finished_at)
    )
    if repository_id is not None:
        query = query.where(AnalysisRow.repository_id == repository_id)
    return list(session.scalars(query))


def latest_completed_per_repository(session: Session) -> dict[int, AnalysisRow]:
    """Most recent completed analysis of each repository, keyed by repository id."""
    latest: dict[int, AnalysisRow] = {}
    for analysis in completed_analyses(session):  # oldest first: later ones overwrite
        if analysis.repository_id is not None:
            latest[analysis.repository_id] = analysis
    return latest


def find_active_analysis(session: Session, full_name: str) -> AnalysisRow | None:
    """A pending or running analysis of the same repository, to avoid queueing duplicates."""
    return session.scalar(
        select(AnalysisRow)
        .where(
            func.lower(AnalysisRow.requested_full_name) == full_name.lower(),
            AnalysisRow.status.in_([AnalysisStatus.PENDING, AnalysisStatus.RUNNING]),
        )
        .limit(1)
    )
