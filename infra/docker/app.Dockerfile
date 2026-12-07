# RepoInsight application image: one image, several roles (worker, migrate, CLI;
# later api/dashboard), selected by the compose `command`.
#
# Build context: repository root.  `docker compose build` handles this.

ARG PYTHON_VERSION=3.12

# --- sonar-scanner CLI, pinned and checksum-verified -----------------------------
FROM debian:bookworm-slim AS scanner
ARG SONAR_SCANNER_VERSION=8.5.0.16571
ARG SONAR_SCANNER_SHA256=62a200079f5ed38682e59ce5fb507f75b7a3c8dd672cfaf647be15a2406422cd
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl unzip \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSLo /tmp/scanner.zip \
      "https://binaries.sonarsource.com/Distribution/sonar-scanner-cli/sonar-scanner-cli-${SONAR_SCANNER_VERSION}-linux-x64.zip" \
    && echo "${SONAR_SCANNER_SHA256}  /tmp/scanner.zip" | sha256sum -c - \
    && unzip -q /tmp/scanner.zip -d /opt \
    && mv /opt/sonar-scanner-${SONAR_SCANNER_VERSION}-linux-x64 /opt/sonar-scanner

# --- Python dependencies (cached layer) + project ----------------------------------
# Plain COPY (no BuildKit --mount) so the image builds with any Docker builder.
FROM python:${PYTHON_VERSION}-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
WORKDIR /app
# Dependencies first: this layer is reused until pyproject.toml/uv.lock change.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY README.md alembic.ini ./
COPY src ./src
COPY migrations ./migrations
RUN uv sync --locked --no-dev --no-editable

# --- Runtime -------------------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-bookworm
# uid/gid 999 fixed: the sandbox executor runs as the same uid on the shared spool.
RUN groupadd --system --gid 999 app \
    && useradd --system --uid 999 --gid 999 --create-home --home-dir /home/app app
COPY --from=scanner /opt/sonar-scanner /opt/sonar-scanner
COPY --from=build --chown=app:app /app /app
ENV PATH="/app/.venv/bin:/opt/sonar-scanner/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    SONAR_SCANNER_BIN=/opt/sonar-scanner/bin/sonar-scanner \
    RAW_DATA_DIR=/data/raw \
    WORK_DIR=/data/work \
    SONAR_USER_HOME=/data/cache/sonar
# /spool: shared with the sandbox executor (same uid 999), see compose.yaml.
RUN mkdir -p /data /spool && chown app:app /data /spool
WORKDIR /app
USER app
ENTRYPOINT ["repoinsight"]
CMD ["--help"]
