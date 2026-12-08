"""Repository structure: which project files exist in the extracted tree (contexte.md §4.2).

Only file *names* are inspected; no file content is read and nothing is executed. The
tree was already validated by `collection.archive` (no links, bounded size and count).
Values are `computed` by RepoInsight from the pinned commit.
"""

import os
import re
from pathlib import Path

from repoinsight.domain import Measurement, MeasurementStatus

SOURCE = "repoinsight"

# Vendored or generated directories: their files are not the project's own.
_SKIP_DIRS = {
    ".git",
    "node_modules",
    "vendor",
    "third_party",
    "venv",
    ".venv",
    "site-packages",
    ".tox",
    ".nox",
}

_LICENSE = re.compile(r"^(?:licen[cs]e|copying|unlicense)(?:[-._].*)?$", re.I)
_CONTRIBUTING = re.compile(r"^contributing(?:\.\w+)?$", re.I)
_CHANGELOG = re.compile(r"^(?:changelog|changes|history|news|releases?)(?:\.\w+)?$", re.I)
_ENV_EXAMPLE = re.compile(r"^(?:\.env\.(?:example|sample|template|dist)|\.?env\.example)$", re.I)
_DOCS_DIRS = {"docs", "doc", "documentation"}
_REQUIREMENTS = re.compile(r"^requirements[\w.-]*\.txt$", re.I)

_CI = {  # path relative to the root -> CI system
    ".gitlab-ci.yml": "GitLab CI",
    ".travis.yml": "Travis CI",
    ".circleci/config.yml": "CircleCI",
    "azure-pipelines.yml": "Azure Pipelines",
    "Jenkinsfile": "Jenkins",
    "appveyor.yml": "AppVeyor",
    ".appveyor.yml": "AppVeyor",
    ".drone.yml": "Drone",
    "bitbucket-pipelines.yml": "Bitbucket Pipelines",
    ".woodpecker.yml": "Woodpecker",
}
_MANIFESTS = {
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "Pipfile",
    "environment.yml",
    "package.json",
    "deno.json",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "Gemfile",
    "composer.json",
    "mix.exs",
    "Package.swift",
}
_LOCKFILES = {
    "uv.lock",
    "poetry.lock",
    "Pipfile.lock",
    "pdm.lock",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "bun.lock",
    "bun.lockb",
    "deno.lock",
    "Cargo.lock",
    "go.sum",
    "Gemfile.lock",
    "composer.lock",
    "mix.lock",
    "Package.resolved",
    "gradle.lockfile",
}
# File names, at the root or one directory down (e.g. docker/Dockerfile, .devcontainer/).
_CONTAINER = re.compile(
    r"^(?:Dockerfile(?:\..+)?|.+\.Dockerfile|Containerfile"
    r"|(?:docker-)?compose(?:\.[\w-]+)?\.ya?ml|\.?devcontainer\.json)$"
)
_TASK_RUNNERS = {
    "Makefile",
    "makefile",
    "GNUmakefile",
    "justfile",
    "Justfile",
    "Taskfile.yml",
    "tox.ini",
    "noxfile.py",
    "Rakefile",
}

# Test files across the languages RepoInsight meets most.
_TEST_NAME = re.compile(
    r"^(?:test_.+\.py|tests?\.(?:py|[cm]?[jt]sx?)|.+_test\.(?:py|go|rb)"
    r"|.+\.(?:test|spec)(?:-d)?\.[cm]?[jt]sx?"
    r"|.+Tests?\.(?:java|kt|cs)|.+_spec\.rb|conftest\.py)$"
)
_TEST_DIRS = {"test", "tests", "__tests__", "spec"}
_CODE_EXT = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".rs", ".rb",
    ".java", ".kt", ".cs", ".php", ".c", ".cc", ".cpp", ".h", ".swift", ".ex", ".exs",
}  # fmt: skip


KEYS = (
    "repo.file_count",
    "repo.test_file_count",
    "repo.license_files",
    "repo.contributing_files",
    "repo.changelog_files",
    "repo.docs_dirs",
    "repo.env_example_files",
    "repo.ci",
    "repo.dependency_manifests",
    "repo.lockfiles",
    "repo.container_files",
    "repo.task_runners",
)


def unavailable(reason: str) -> list[Measurement]:
    return [Measurement.unavailable(key, SOURCE, reason) for key in KEYS]


def _is_test_file(rel: tuple[str, ...]) -> bool:
    name = rel[-1]
    if _TEST_NAME.match(name):
        return True
    return Path(name).suffix in _CODE_EXT and bool(_TEST_DIRS.intersection(rel[:-1]))


def inspect_tree(source: Path) -> list[Measurement]:
    files: list[tuple[str, ...]] = []
    for dirpath, dirnames, filenames in os.walk(source):  # does not follow links
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        rel_dir = Path(dirpath).relative_to(source).parts
        files += [(*rel_dir, f) for f in filenames]

    paths = {"/".join(rel) for rel in files}
    root = {rel[0] for rel in files if len(rel) == 1}

    def at(dirs: tuple[str, ...], pattern: re.Pattern[str]) -> list[str]:
        return sorted(
            "/".join(rel)
            for rel in files
            if (len(rel) == 1 and "" in dirs or len(rel) == 2 and rel[0] in dirs)
            and pattern.match(rel[-1])
        )

    ci = {system for path, system in _CI.items() if path in paths}
    if any(
        len(rel) == 3 and rel[:2] == (".github", "workflows") and rel[2].endswith((".yml", ".yaml"))
        for rel in files
    ):
        ci.add("GitHub Actions")
    if ".woodpecker" in {rel[0] for rel in files if len(rel) > 1}:
        ci.add("Woodpecker")

    docs_dirs = sorted({rel[0] for rel in files if len(rel) > 1 and rel[0].lower() in _DOCS_DIRS})
    test_files = [rel for rel in files if _is_test_file(rel)]

    values = {
        "repo.file_count": len(files),
        "repo.test_file_count": len(test_files),
        "repo.license_files": at(("",), _LICENSE),
        "repo.contributing_files": at(("", ".github", "docs"), _CONTRIBUTING),
        "repo.changelog_files": at(("", "docs"), _CHANGELOG),
        "repo.docs_dirs": docs_dirs,
        "repo.env_example_files": at(("",), _ENV_EXAMPLE),
        "repo.ci": sorted(ci),
        "repo.dependency_manifests": sorted(
            name for name in root if name in _MANIFESTS or _REQUIREMENTS.match(name)
        ),
        "repo.lockfiles": sorted(root & _LOCKFILES),
        "repo.container_files": sorted(
            "/".join(rel) for rel in files if len(rel) <= 2 and _CONTAINER.match(rel[-1])
        ),
        "repo.task_runners": sorted(root & _TASK_RUNNERS),
    }
    return [
        Measurement(key, value, MeasurementStatus.COMPUTED, SOURCE, detail={"method": "file names"})
        for key, value in values.items()
    ]
