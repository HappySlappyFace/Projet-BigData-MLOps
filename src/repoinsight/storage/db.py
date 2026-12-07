"""Relational schema (PostgreSQL in production; SQLite works for unit tests).

Schema changes go through Alembic: `alembic revision --autogenerate -m "..."`.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    create_engine,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from repoinsight.domain import AnalysisStatus, utcnow

# none_as_null: Python None is stored as SQL NULL, not the JSON literal 'null'.
JSONValue = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


class RepositoryRow(Base):
    """A GitHub repository, identified by its stable GitHub id (names can change)."""

    __tablename__ = "repositories"

    id: Mapped[int] = mapped_column(primary_key=True)
    github_id: Mapped[int] = mapped_column(BigInteger, unique=True)  # ids are nearing 2**31
    owner: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(100))
    full_name: Mapped[str] = mapped_column(String(201), index=True)  # lower-cased
    first_seen_at: Mapped[datetime] = mapped_column(default=utcnow)

    analyses: Mapped[list["AnalysisRow"]] = relationship(back_populates="repository")


class AnalysisRow(Base):
    """One analysis request, pinned to a commit once collection starts."""

    __tablename__ = "analyses"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    requested_full_name: Mapped[str] = mapped_column(String(201))
    repository_id: Mapped[int | None] = mapped_column(ForeignKey("repositories.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default=AnalysisStatus.PENDING, index=True)
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    requested_at: Mapped[datetime] = mapped_column(default=utcnow)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(Text)

    repository: Mapped[RepositoryRow | None] = relationship(back_populates="analyses")
    measurements: Mapped[list["MeasurementRow"]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan"
    )


class MeasurementRow(Base):
    __tablename__ = "measurements"
    __table_args__ = (UniqueConstraint("analysis_id", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    analysis_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("analyses.id"), index=True)
    key: Mapped[str] = mapped_column(String(128))
    value: Mapped[Any] = mapped_column(JSONValue, nullable=True)
    status: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(32))
    collected_at: Mapped[datetime]
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSONValue)

    analysis: Mapped[AnalysisRow] = relationship(back_populates="measurements")


def make_session_factory(database_url: str) -> sessionmaker:
    engine = create_engine(database_url, pool_pre_ping=True)
    return sessionmaker(engine, expire_on_commit=False)
