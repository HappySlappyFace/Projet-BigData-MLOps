# ADR 0001 — SonarQube integration

**Status:** accepted (2026-12-07).

## Context

RepoInsight needs static code quality indicators (bugs, vulnerabilities, code smells,
duplication, complexity, maintainability). SonarQube provides them as an external tool;
RepoInsight collects and interprets its results. SonarQube is not our ML model.

The analysed code is untrusted: it must not be executed, and it must not be able to
influence where the scanner sends results or what credentials it can reach.

## Decision

- **Edition:** SonarQube Community Edition (free, self-hosted, Docker image pinned in
  `compose.yaml`). Limits accepted: main-branch analysis only, one Compute Engine task at
  a time.
- **Scanner:** `sonar-scanner` CLI bundled in the application image, version pinned and
  SHA-256 verified at build time. It parses files; it never runs the project.
- **Project mapping:** one SonarQube project per GitHub repository, key
  `gh:<owner>:<name>` (lower-cased); `sonar.projectVersion` = analysed commit SHA, so
  SonarQube's history lines up with RepoInsight's analyses.
- **Languages:** Python and JavaScript/TypeScript only (`sonar.inclusions`); vendored,
  build output and dependency folders excluded. Metrics are only compared between
  repositories where this scope is comparable.
- **Isolation of the scanner:**
  - the repository's own `sonar-project.properties` is ignored (`project.settings` points
    to an empty file we control), so it cannot redirect the host URL or change scope;
  - the scanner process receives only `PATH`, `HOME`, `SONAR_USER_HOME`, `SONAR_TOKEN`;
  - SCM detection is disabled (tarballs contain no `.git`).
- **Results:** after the upload, the worker polls the CE task
  (`/api/ce/task`) until it finishes, then reads `/api/measures/component` and
  `/api/qualitygates/project_status`. Each metric becomes a `measured` measurement; a
  metric SonarQube does not report for that project becomes `unavailable` with a reason.
- **Coverage:** always `unavailable` for now. SonarQube reports `0.0` when no coverage
  report is imported, and none can be produced until tests run in the isolated sandbox.
- **Credentials:** `infra/sonarqube/bootstrap.sh` replaces the default admin password and
  creates `repoinsight-worker` with only the `scan` and `provisioning` permissions. The
  worker uses that user's token; admin credentials stay with the operator.

## Consequences

- Results are reproducible per commit and traceable (CE task id stored in `detail`).
- Compiled languages (Java, C#, C/C++) need a build before analysis; adding them requires
  the sandbox and is deferred.
- Community Edition processes one analysis at a time: more workers do not increase
  SonarQube throughput.
- SonarQube needs about 2–3 GB of RAM with its database and `vm.max_map_count >= 262144`
  on the host; this constrains the choice of VPS.

## Alternatives considered

- **SonarCloud:** hosted and free for public repos, but analyses are tied to GitHub
  organisations/CI configuration we do not control for arbitrary repositories.
- **Language-specific linters only (ruff, ESLint, radon):** lighter, but no unified
  metric model, ratings or Quality Gate across languages. They could complement
  SonarQube later as additional `measured` sources.
