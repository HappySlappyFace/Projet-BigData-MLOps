# RepoInsight — instructions for Claude

Full brief: `contexte.md` (French). Architecture: `docs/architecture.md`. Decisions: `docs/decisions/`.

## Goal (do not drift)

"Une plateforme intelligente d'évaluation de la qualité, de la maintenabilité et de la
facilité de prise en main des repositories GitHub." Not a SonarQube dashboard, not repo
recommendation, not topic modeling. Two-student project; soutenance in February.

## Non-negotiable rules

- Never execute code from an analysed repository on the host. Build/test execution only
  in an ephemeral Firecracker microVM (`sandbox/`, ADR 0003); if `/dev/kvm` is unavailable,
  keep `EXECUTION_ENABLED=false`. Never let pytest collect `tests/sandbox/payloads/` on the host.
- No tokens or platform secrets in execution environments or the scanner process.
- Never invent scores, SonarQube results or model metrics. A missing value is
  `Measurement.unavailable(reason)`, never 0.
- Keep roles separate: SonarQube = static analysis (measured), NLP = README features,
  ML = trained + evaluated model (predicted), rules = evidence-backed recommendations.
- Do not claim an ML model exists until it is trained and evaluated on identified data.
- Add technologies only for a demonstrated need (Kafka/Airflow: see ADR 0002 triggers).

## Code conventions

- One package `src/repoinsight`, one Docker image, roles chosen by command
  (`worker`, `migrate`, `dashboard`, CLI).
- Every stored value is a `Measurement` (`domain.py`): key, value, status
  (measured/computed/predicted/unavailable), source, collected_at, detail.
- Measurement keys are namespaced: `github.*`, `readme.*`, `repo.*`, `sonar.*`, `tests.*`,
  `build.*`. Dashboard labels and grouping live in `dashboard/catalog.py`.
- Rule-based results (`readme.has_*`, `repo.*`) are `computed` and record their evidence
  in `detail`; the README rules are the baseline the documentation ML model must beat.
- Schema changes: edit `storage/db.py`, then `uv run alembic revision --autogenerate`;
  CI runs `alembic check`.
- Dashboard: pure data shaping in `dashboard/data.py` (unit-tested), Streamlit rendering
  in `dashboard/views.py`. The dashboard holds no GitHub/SonarQube credentials.

## Commands

```bash
uv sync && uv run pytest -q
uv run ruff check . && uv run ruff format --check .
docker compose up -d --build
docker compose exec worker repoinsight submit https://github.com/<owner>/<name>
docker compose --profile sandbox up -d --build && uv run pytest -m sandbox tests/sandbox
```

Local Docker has no buildx: the Dockerfile must not use BuildKit-only syntax (`--mount`).
