from pathlib import Path

from repoinsight.domain import MeasurementStatus
from repoinsight.static_analysis.structure import KEYS, inspect_tree, unavailable


def make_tree(root: Path, files: list[str]) -> Path:
    for rel in files:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    return root


def values(root: Path) -> dict:
    return {m.key: m.value for m in inspect_tree(root)}


def test_detects_project_files(tmp_path):
    root = make_tree(
        tmp_path,
        [
            "LICENSE",
            ".github/CONTRIBUTING.md",
            "CHANGES.rst",
            "docs/index.md",
            ".env.example",
            ".github/workflows/ci.yml",
            ".gitlab-ci.yml",
            "pyproject.toml",
            "requirements-dev.txt",
            "uv.lock",
            "docker/Dockerfile",
            "compose.yaml",
            ".devcontainer/devcontainer.json",
            "Makefile",
            "src/pkg/__init__.py",
            "tests/test_pkg.py",
            "tests/helpers.py",
            "web/app.spec.ts",
            "web/app.ts",
        ],
    )
    v = values(root)
    assert v["repo.license_files"] == ["LICENSE"]
    assert v["repo.contributing_files"] == [".github/CONTRIBUTING.md"]
    assert v["repo.changelog_files"] == ["CHANGES.rst"]
    assert v["repo.docs_dirs"] == ["docs"]
    assert v["repo.env_example_files"] == [".env.example"]
    assert v["repo.ci"] == ["GitHub Actions", "GitLab CI"]
    assert v["repo.dependency_manifests"] == ["pyproject.toml", "requirements-dev.txt"]
    assert v["repo.lockfiles"] == ["uv.lock"]
    assert v["repo.container_files"] == [
        ".devcontainer/devcontainer.json",
        "compose.yaml",
        "docker/Dockerfile",
    ]
    assert v["repo.task_runners"] == ["Makefile"]
    assert v["repo.test_file_count"] == 3  # test_pkg.py, helpers.py (in tests/), app.spec.ts
    assert v["repo.file_count"] == 19
    assert all(m.status == MeasurementStatus.COMPUTED for m in inspect_tree(root))


def test_empty_results_are_empty_lists_not_missing(tmp_path):
    v = values(make_tree(tmp_path, ["main.py"]))
    assert v["repo.license_files"] == [] and v["repo.ci"] == []
    assert v["repo.test_file_count"] == 0 and v["repo.file_count"] == 1


def test_vendored_directories_are_ignored(tmp_path):
    root = make_tree(tmp_path, ["node_modules/x/test/a.test.js", "vendor/LICENSE", "a.py"])
    v = values(root)
    assert v["repo.file_count"] == 1 and v["repo.test_file_count"] == 0


def test_nested_files_do_not_count_as_root_files(tmp_path):
    root = make_tree(tmp_path, ["examples/demo/pyproject.toml", "examples/demo/LICENSE"])
    v = values(root)
    assert v["repo.dependency_manifests"] == [] and v["repo.license_files"] == []


def test_workflow_must_be_yaml_in_workflows_dir(tmp_path):
    root = make_tree(tmp_path, [".github/workflows/README.md", ".github/dependabot.yml"])
    assert values(root)["repo.ci"] == []


def test_unavailable_covers_every_key(tmp_path):
    produced = [m.key for m in inspect_tree(make_tree(tmp_path, ["a.py"]))]
    assert produced == list(KEYS)
    assert [m.key for m in unavailable("no source")] == list(KEYS)


def test_root_level_test_files(tmp_path):
    root = make_tree(tmp_path, ["index.js", "test.js", "index.test-d.ts", "tests.py"])
    assert values(root)["repo.test_file_count"] == 3
