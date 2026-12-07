"""Runtime settings, read from environment variables (see .env.example)."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # env_ignore_empty: `SONAR_TOKEN=` (as in .env.example) means "not set", not "".
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    database_url: str = "postgresql+psycopg://repoinsight:repoinsight@localhost:5432/repoinsight"

    github_token: SecretStr | None = None
    github_api_url: str = "https://api.github.com"

    sonar_url: str = "http://localhost:9000"
    sonar_token: SecretStr | None = None
    sonar_scanner_bin: str = "sonar-scanner"
    sonar_scanner_timeout_s: int = 900
    sonar_task_timeout_s: int = 600
    # Scanner cache (downloaded analyzers); reused across analyses.
    sonar_user_home: Path = Path("data/cache/sonar")

    # Raw collected documents (GitHub JSON, README) — kept for traceability.
    raw_data_dir: Path = Path("data/raw")
    # Scratch space for downloaded/extracted source code; wiped after each analysis.
    work_dir: Path = Path("data/work")

    # Guards for downloading and extracting untrusted archives.
    max_archive_bytes: int = 200 * 1024 * 1024
    max_extracted_bytes: int = 1024 * 1024 * 1024
    max_archive_members: int = 50_000
    max_readme_bytes: int = 1024 * 1024

    # Isolated execution of tests (Firecracker microVMs run by the `executor` service).
    # Off by default: without it, repository code is never executed anywhere.
    execution_enabled: bool = False
    spool_dir: Path = Path("data/spool")  # shared with the executor container
    # How long the worker waits for a result: the executor's own VM limit (1200 s)
    # plus queueing behind other jobs.
    execution_wait_s: int = 1800


@lru_cache
def get_settings() -> Settings:
    return Settings()
