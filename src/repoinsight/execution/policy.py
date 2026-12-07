"""Decide, from the extracted source tree, whether and how to run a project's tests.

Trusted host-side policy: the repository's content only selects among fixed options
(which requirements files exist, which extras/dependency groups are declared). It never
supplies a command. Python only for now.
"""

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

# Names projects commonly use for test dependencies, as extras or PEP 735 groups.
TEST_DEPENDENCY_NAMES = ("test", "tests", "testing")
_REQUIREMENTS = re.compile(r"^requirements[\w.-]{0,80}\.txt$")
_TEST_REQUIREMENT_HINT = re.compile(r"test|dev", re.IGNORECASE)
_TEST_FILE = re.compile(r"^(test_.*|.*_test)\.py$")
# Test code, excluded from coverage: coverage describes production code only.
TEST_CODE_GLOBS = ("**/test_*.py", "**/*_test.py", "**/tests/**", "**/conftest.py")


def is_test_code(relative_path: str) -> bool:
    parts = relative_path.replace("\\", "/").split("/")
    return bool(_TEST_FILE.match(parts[-1])) or parts[-1] == "conftest.py" or "tests" in parts[:-1]


_SKIP_DIRS = {".git", ".tox", ".nox", "node_modules", "venv", ".venv", "site-packages"}
_MAX_FILES_SCANNED = 20_000


@dataclass(frozen=True)
class TestPlan:
    requirements: list[str] = field(default_factory=list)
    install_project: bool = False
    extras: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)

    def job(self) -> dict:
        return {
            "requirements": self.requirements,
            "install_project": self.install_project,
            "extras": self.extras,
            "groups": self.groups,
        }


class NotTestable(Exception):
    """The tree has no Python tests we know how to run; the message says why."""


def has_python_tests(source: Path) -> bool:
    scanned = 0
    for path in source.rglob("*.py"):
        if _SKIP_DIRS.intersection(path.relative_to(source).parts):
            continue
        scanned += 1
        if scanned > _MAX_FILES_SCANNED:
            return False
        if _TEST_FILE.match(path.name):
            return True
    return False


def _declared_test_names(pyproject: Path) -> tuple[list[str], list[str]]:
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return [], []
    project = data.get("project")
    extras = project.get("optional-dependencies") if isinstance(project, dict) else None
    return _test_names(extras), _test_names(data.get("dependency-groups"))


def _test_names(declared: object) -> list[str]:
    if not isinstance(declared, dict):
        return []
    return [name for name in TEST_DEPENDENCY_NAMES if name in declared]


def plan_tests(source: Path) -> TestPlan:
    if not has_python_tests(source):
        raise NotTestable("no Python test files (test_*.py / *_test.py) found")
    requirements = sorted(
        p.name
        for p in source.iterdir()
        if p.is_file() and not p.is_symlink() and _REQUIREMENTS.match(p.name)
    )
    # Base requirements first, then test/dev ones (they often `-r` the base file).
    requirements.sort(key=lambda n: bool(_TEST_REQUIREMENT_HINT.search(n)))
    pyproject = source / "pyproject.toml"
    installable = pyproject.is_file() or (source / "setup.py").is_file()
    extras, groups = _declared_test_names(pyproject) if pyproject.is_file() else ([], [])
    return TestPlan(
        requirements=requirements, install_project=installable, extras=extras, groups=groups
    )
