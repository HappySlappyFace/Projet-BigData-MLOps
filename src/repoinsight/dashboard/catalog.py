"""How each measurement key is presented: label, report section, unit, direction.

Single source of presentation metadata for the dashboard. Keys not listed here are
still shown (in the provenance table), so new pipeline steps never disappear silently.
"""

from dataclasses import dataclass
from enum import StrEnum


class Section(StrEnum):
    OVERVIEW = "Overview"
    DOCUMENTATION = "Documentation"
    SETUP = "Getting started"
    CODE_QUALITY = "Code quality"
    MAINTAINABILITY = "Maintainability"
    TESTS = "Tests & build"


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    section: Section
    unit: str = ""
    # True: lower is better, False: higher is better, None: no direction (context only).
    lower_is_better: bool | None = None
    rating: bool = False  # SonarQube 1..5 rating, displayed as A..E
    help: str = ""


_METRICS = [
    # --- Overview (GitHub metadata: context, not quality judgements) --------------
    Metric("github.primary_language", "Primary language", Section.OVERVIEW),
    Metric("github.license", "License", Section.OVERVIEW),
    Metric("github.stars", "Stars", Section.OVERVIEW),
    Metric("github.forks", "Forks", Section.OVERVIEW),
    Metric("github.open_issues", "Open issues + PRs", Section.OVERVIEW),
    Metric("github.archived", "Archived", Section.OVERVIEW),
    Metric("github.default_branch", "Default branch", Section.OVERVIEW),
    Metric("github.created_at", "Created", Section.OVERVIEW),
    Metric("github.pushed_at", "Last push", Section.OVERVIEW),
    Metric("github.size_kb", "Repository size", Section.OVERVIEW, "KB"),
    Metric("github.topics", "Topics", Section.OVERVIEW),
    Metric("github.languages_bytes", "Languages (bytes)", Section.OVERVIEW),
    # --- Documentation ---------------------------------------------------------------
    Metric("readme.present", "README present", Section.DOCUMENTATION),
    # Sections detected by explicit rules (heading, or command/link evidence).
    *(
        Metric(f"readme.has_{name}", label, Section.DOCUMENTATION, help=help_)
        for name, label, help_ in (
            ("overview", "Project overview", "An intro paragraph also counts."),
            ("features", "Features", ""),
            ("prerequisites", "Prerequisites", ""),
            ("installation", "Installation", "An install command also counts."),
            ("configuration", "Configuration", ""),
            ("usage", "Usage / examples", ""),
            ("documentation", "Further documentation / API", ""),
            ("tests", "How to run tests", "A test command also counts."),
            ("contributing", "Contributing", "A link to CONTRIBUTING also counts."),
            ("license", "License", "A link to LICENSE also counts."),
        )
    ),
    Metric("readme.word_count", "Words outside code blocks", Section.DOCUMENTATION),
    Metric("readme.heading_count", "Headings", Section.DOCUMENTATION),
    Metric("readme.code_block_count", "Code blocks", Section.DOCUMENTATION),
    Metric("readme.link_count", "Links", Section.DOCUMENTATION),
    Metric("readme.image_count", "Images / badges", Section.DOCUMENTATION),
    # --- Getting started (files found in the analysed commit) ----------------------
    Metric("repo.dependency_manifests", "Dependency manifests", Section.SETUP),
    Metric(
        "repo.lockfiles",
        "Lock files",
        Section.SETUP,
        help="Pinned dependency versions make installs reproducible.",
    ),
    Metric("repo.env_example_files", "Example configuration (.env)", Section.SETUP),
    Metric("repo.container_files", "Container / dev environment", Section.SETUP),
    Metric("repo.task_runners", "Task runners", Section.SETUP),
    Metric("repo.docs_dirs", "Documentation directory", Section.SETUP),
    Metric("repo.contributing_files", "Contributing guide", Section.SETUP),
    Metric("repo.license_files", "License file", Section.SETUP),
    Metric("repo.file_count", "Files", Section.SETUP),
    # --- Code quality (SonarQube static analysis) ------------------------------------
    Metric("sonar.status", "Static analysis", Section.CODE_QUALITY),
    Metric("sonar.quality_gate", "Quality Gate", Section.CODE_QUALITY),
    Metric("sonar.bugs", "Bugs", Section.CODE_QUALITY, lower_is_better=True),
    Metric("sonar.vulnerabilities", "Vulnerabilities", Section.CODE_QUALITY, lower_is_better=True),
    Metric(
        "sonar.security_hotspots",
        "Security hotspots",
        Section.CODE_QUALITY,
        lower_is_better=True,
        help="Code to review manually; not necessarily a vulnerability.",
    ),
    Metric("sonar.code_smells", "Code smells", Section.CODE_QUALITY, lower_is_better=True),
    Metric(
        "sonar.reliability_rating",
        "Reliability rating",
        Section.CODE_QUALITY,
        lower_is_better=True,
        rating=True,
    ),
    Metric(
        "sonar.security_rating",
        "Security rating",
        Section.CODE_QUALITY,
        lower_is_better=True,
        rating=True,
    ),
    # --- Maintainability ---------------------------------------------------------------
    Metric(
        "sonar.sqale_rating",
        "Maintainability rating",
        Section.MAINTAINABILITY,
        lower_is_better=True,
        rating=True,
    ),
    Metric(
        "sonar.sqale_index",
        "Technical debt",
        Section.MAINTAINABILITY,
        "min",
        lower_is_better=True,
        help="SonarQube's estimated remediation effort for code smells.",
    ),
    Metric(
        "sonar.sqale_debt_ratio",
        "Debt ratio",
        Section.MAINTAINABILITY,
        "%",
        lower_is_better=True,
    ),
    Metric(
        "sonar.duplicated_lines_density",
        "Duplicated lines",
        Section.MAINTAINABILITY,
        "%",
        lower_is_better=True,
    ),
    Metric(
        "sonar.duplicated_blocks",
        "Duplicated blocks",
        Section.MAINTAINABILITY,
        lower_is_better=True,
    ),
    Metric(
        "sonar.cognitive_complexity",
        "Cognitive complexity",
        Section.MAINTAINABILITY,
        lower_is_better=True,
        help="Total for the project; grows with size, compare per 1k lines.",
    ),
    Metric(
        "sonar.complexity",
        "Cyclomatic complexity",
        Section.MAINTAINABILITY,
        lower_is_better=True,
        help="Total for the project; grows with size, compare per 1k lines.",
    ),
    Metric("sonar.comment_lines_density", "Comment lines", Section.MAINTAINABILITY, "%"),
    Metric("sonar.ncloc", "Lines of code", Section.MAINTAINABILITY),
    Metric("sonar.files", "Files", Section.MAINTAINABILITY),
    Metric("sonar.functions", "Functions", Section.MAINTAINABILITY),
    Metric("sonar.ncloc_language_distribution", "Lines per language", Section.MAINTAINABILITY),
    Metric("repo.ci", "Continuous integration", Section.MAINTAINABILITY),
    Metric("repo.changelog_files", "Changelog", Section.MAINTAINABILITY),
    # --- Tests & build: run in an isolated Firecracker microVM (source "sandbox") -----
    Metric(
        "repo.test_file_count",
        "Test files",
        Section.TESTS,
        help="Found by file name and location, in any language; not executed.",
    ),
    Metric("tests.status", "Test run", Section.TESTS),
    Metric("build.install_status", "Dependency installation", Section.TESTS),
    Metric("tests.total", "Tests", Section.TESTS),
    Metric("tests.passed", "Tests passed", Section.TESTS, lower_is_better=False),
    Metric("tests.failed", "Tests failed", Section.TESTS, lower_is_better=True),
    Metric("tests.errors", "Tests in error", Section.TESTS, lower_is_better=True),
    Metric("tests.skipped", "Tests skipped", Section.TESTS),
    Metric("tests.duration_s", "Test duration", Section.TESTS, "s"),
    Metric("sonar.coverage", "Test coverage", Section.TESTS, "%", lower_is_better=False),
]

CATALOG: dict[str, Metric] = {m.key: m for m in _METRICS}


def metric(key: str) -> Metric:
    """Catalog entry, or a generic one for keys the catalog does not know yet."""
    return CATALOG.get(key) or Metric(key, key, Section.OVERVIEW)


# Metrics that are meaningful across repositories of different sizes once divided by
# lines of code. Used by the comparison view (computed values, labelled as such).
PER_KLOC = (
    "sonar.bugs",
    "sonar.vulnerabilities",
    "sonar.code_smells",
    "sonar.security_hotspots",
    "sonar.cognitive_complexity",
    "sonar.complexity",
)
