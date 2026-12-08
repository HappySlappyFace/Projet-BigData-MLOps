# Architecture

Status: describes what is implemented (phases 1–2 and the first dashboard) and where the
later phases plug in. Later-phase parts are marked *planned*.

## Components

```
                 ┌──────────────┐   queue analysis    ┌────────────────────┐
  user ─────────▶│  dashboard   │────────────────────▶│                    │
  (browser)      │  (Streamlit) │◀── read results ────│    PostgreSQL      │
                 └──────────────┘                     │  repositories      │
  user ─────────▶  CLI (repoinsight submit/show/list) │  analyses (= queue)│
                                                      │  measurements      │
                 ┌──────────────┐  claim job (SKIP    │                    │
                 │    worker    │◀─ LOCKED) / store ─▶│                    │
                 │              │                     └────────────────────┘
                 │  collection ─┼──▶ GitHub REST API
                 │  archive    ─┼──▶ tarball of the pinned commit (safe extraction)
                 │  sonarqube  ─┼──▶ sonar-scanner ──▶ SonarQube server ──▶ its own PostgreSQL
                 │              │◀── Web API: CE task, measures, quality gate
                 └──────────────┘
```

All services run from `compose.yaml`. The application image (`infra/docker/app.Dockerfile`)
is shared by `migrate`, `worker` and `dashboard`; the command selects the role.

| Service | Role | Credentials it receives |
|---|---|---|
| `postgres` | platform data and job queue | — |
| `sonarqube` + `sonar-db` | static analysis engine and its own database | — |
| `migrate` | one-shot `alembic upgrade head` before the app starts | database |
| `worker` | runs analyses | database, `GITHUB_TOKEN`, `SONAR_TOKEN` (non-admin) |
| `dashboard` | web UI on port 8501 | database only |

Published ports are bound to `127.0.0.1`; exposing them on a server goes through a
reverse proxy (*planned*, `infra/deploy/`).

## Analysis flow (`pipeline/analysis.py`)

1. A request is stored as an `analyses` row with status `pending` (dashboard or CLI).
   The URL is validated first (`domain.parse_github_url`): only `https://github.com/<owner>/<name>`.
2. A worker claims the oldest pending row (`FOR UPDATE SKIP LOCKED`) and marks it `running`.
3. **GitHub metadata** — repository, languages, head commit SHA. Failure here (404,
   private, rate limit, network) fails the analysis with the error recorded.
4. **README** — fetched and stored raw; presence recorded as `readme.present`. Then
   analysed by explicit rules (`documentation/readme.py`): which sections exist
   (`readme.has_installation`, `…_usage`, `…_tests`, …), each positive result with its
   evidence (the heading, an install/test command, or a link), plus text features
   (words outside code, headings, code blocks, links, images). Values are `computed`.
   These rules are also the baseline for the documentation model (phase 3).
5. **Source** — tarball of the *pinned commit* (not the moving branch), size-limited
   download, extraction that rejects path traversal, absolute paths, links and device
   files, with total-size and member-count limits (`collection/archive.py`).
6. **Structure** — file names only, nothing read or executed
   (`static_analysis/structure.py`): license, contributing guide, changelog, docs
   directory, `.env` example, CI configuration, dependency manifests and lock files,
   container files, task runners, test files (`repo.*`, `computed`).
7. **SonarQube** — `sonar-scanner` analyses the extracted files, the worker waits for the
   Compute Engine task, then reads measures and the Quality Gate.
8. Results are stored as measurements; the work directory is deleted; status becomes
   `completed` (or `failed` with the reason).

With isolated execution enabled, step 6 is followed by **tests in a Firecracker
microVM** (`execution/`, `sandbox/`, [ADR 0003](decisions/0003-isolated-execution.md)):
the worker plans the run (`execution/policy.py`), hands the source to the `executor`
container through a spool volume, and parses the VM's output strictly
(`execution/results.py`). Measurements `tests.*` and `build.install_status` come from
source `sandbox`; the coverage report goes to the SonarQube scan with test files excluded.

Steps 4–7 degrade instead of failing: an error becomes an `unavailable` measurement with
its reason, so a partial report is still honest.

## Data model (`storage/db.py`)

- `repositories` — identified by GitHub's numeric id (names can change); one row per repo.
- `analyses` — one per request: status, timestamps, error, **commit SHA analysed**.
  Re-analysing a repository adds a row, which gives the history.
- `measurements` — `key`, JSON `value`, `status`, `source`, `collected_at`, `detail`.
  Statuses: `measured` (GitHub/SonarQube), `computed` (RepoInsight, e.g. issues per
  1,000 lines, README sections, project files), `predicted` (ML, *planned*), `unavailable` (value `NULL`, reason in `detail`).
- Raw API payloads are kept on disk per analysis (`storage/raw.py`) for traceability.

## SonarQube integration

See [ADR 0001](decisions/0001-sonarqube-integration.md). In short: Community Edition,
one SonarQube project per GitHub repository (`gh:<owner>:<name>`), one project version
per analysed commit; Python and JS/TS only for now; the repository's own
`sonar-project.properties` is ignored; the scanner runs with a minimal environment; the
worker's token is non-admin. Coverage is `measured` only when the sandbox produced a
report covering production code; otherwise it is `unavailable` with the reason.

## Dashboard (`dashboard/`)

Four pages, all reading the `measurements` table:

- **Analyze** — submit a URL (validated, duplicates of a pending/running analysis are
  refused), queue counters and recent analyses, auto-refreshing.
- **Report** — one analysis: Quality Gate, ratings, then tabs per dimension with value,
  status, source, date and note for every measurement.
- **Compare** — latest analysis of several repositories; counts normalised per 1,000
  lines; warns when primary languages differ.
- **History** — one metric across a repository's analyses (one point per commit).

`catalog.py` holds labels, groups and descriptions of measurement keys; `data.py` shapes
data (unit-tested); `views.py` renders.

## Where later phases plug in (*planned*)

| Phase | Addition | Location |
|---|---|---|
| 3 — documentation ML | trained classifier on the README features above, compared with the rules; classifier (Good/Medium/Poor) producing `predicted` measurements | `documentation/`, `ml/`, `data/annotations/` |
| 4 — assessment | scores with documented weights; evidence-backed recommendations | `assessment/` |
| 5 — MLOps | MLflow tracking and registry; drift and data-quality monitoring; retraining triggers | `ml/`, `monitoring/`, MLflow service in compose |
| 6 — deployment | reverse proxy, TLS, VPS setup and KVM checks | `infra/deploy/` |

Orchestration and streaming: the Postgres queue is enough today; Kafka or Airflow are
added only when a trigger in [ADR 0002](decisions/0002-postgres-as-job-queue.md) is met.
