"""Command-line entry point: `repoinsight --help`."""

import logging
import uuid
from pathlib import Path

import typer

from repoinsight.config import get_settings
from repoinsight.domain import InvalidRepositoryUrl, parse_github_url
from repoinsight.pipeline.worker import build_services, process_next, run_worker
from repoinsight.storage import analyses as store
from repoinsight.storage.db import make_session_factory

app = typer.Typer(no_args_is_help=True, help="RepoInsight — GitHub repository assessment.")


def _sessions():
    return make_session_factory(get_settings().database_url)


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _submit(url: str) -> uuid.UUID:
    try:
        ref = parse_github_url(url)
    except InvalidRepositoryUrl as exc:
        raise typer.BadParameter(str(exc), param_hint="URL") from exc
    with _sessions().begin() as session:
        return store.create_analysis(session, ref).id


@app.command()
def submit(url: str) -> None:
    """Queue an analysis; a running worker will pick it up."""
    typer.echo(_submit(url))


@app.command()
def analyze(url: str) -> None:
    """Queue an analysis and run it immediately in this process."""
    analysis_id = _submit(url)
    sessions, svc = _sessions(), build_services(get_settings())
    # Jobs run oldest first: earlier pending jobs are processed before ours.
    while (done := process_next(sessions, svc)) is not None and done != analysis_id:
        pass
    show(str(analysis_id))


@app.command()
def migrate(revision: str = "head") -> None:
    """Apply database migrations (run from the repository root / image workdir)."""
    from alembic import command
    from alembic.config import Config

    ini = Path("alembic.ini")
    if not ini.is_file():
        raise typer.BadParameter(f"{ini.resolve()} not found; run from the project root")
    command.upgrade(Config(str(ini)), revision)


@app.command()
def worker(poll_seconds: float = 5.0) -> None:
    """Process queued analyses forever."""
    run_worker(_sessions(), build_services(get_settings()), poll_seconds)


@app.command()
def dashboard(
    host: str = typer.Option("127.0.0.1", help="Use 0.0.0.0 inside a container."),
    port: int = 8501,
) -> None:
    """Start the Streamlit dashboard."""
    import os
    import sys

    app_file = Path(__file__).parent / "dashboard" / "app.py"
    args = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(app_file),
        "--server.address",
        host,
        "--server.port",
        str(port),
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",  # no telemetry to Streamlit's servers
        "--client.toolbarMode",
        "viewer",  # hide the developer menu and "Deploy" button
    ]
    os.execv(sys.executable, args)  # noqa: S606 - fixed argv, no shell


@app.command()
def show(analysis_id: str) -> None:
    """Print an analysis and its measurements."""
    with _sessions()() as session:
        analysis = store.get_analysis(session, uuid.UUID(analysis_id))
        if analysis is None:
            raise typer.BadParameter("unknown analysis id")
        typer.echo(
            f"{analysis.id}  {analysis.requested_full_name}  status={analysis.status}  "
            f"commit={analysis.commit_sha}"
        )
        if analysis.error:
            typer.echo(f"error: {analysis.error}")
        for m in sorted(analysis.measurements, key=lambda m: m.key):
            value = m.value if m.value is not None else f"— ({(m.detail or {}).get('reason')})"
            typer.echo(f"  {m.key:<40} {m.status:<12} {value}")


@app.command("list")
def list_(limit: int = 20) -> None:
    """List recent analyses."""
    with _sessions()() as session:
        for a in store.list_analyses(session, limit):
            typer.echo(
                f"{a.id}  {a.status:<10} {a.requested_full_name}  {a.requested_at:%Y-%m-%d %H:%M}"
            )
