import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import streamlit as st
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from streamlit.testing.v1 import AppTest

from repoinsight.config import get_settings
from repoinsight.dashboard import data
from repoinsight.dashboard.catalog import CATALOG, Section, metric
from repoinsight.documentation.readme import analyze_readme
from repoinsight.domain import AnalysisStatus, Measurement, MeasurementStatus, RepoRef
from repoinsight.static_analysis.structure import inspect_tree
from repoinsight.storage import analyses as store
from repoinsight.storage.db import Base

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def measured(key, value, source="sonarqube"):
    return Measurement(key, value, MeasurementStatus.MEASURED, source)


def seed_analysis(session, full_name, github_id, sha, finished, measurements):
    owner, name = full_name.split("/")
    a = store.create_analysis(session, RepoRef(owner, name))
    a.repository = store.resolve_repository(session, github_id, owner, name)
    a.commit_sha = sha
    a.started_at = finished - timedelta(seconds=20)
    store.add_measurements(session, a, measurements)
    store.finish_analysis(a, AnalysisStatus.COMPLETED)
    a.finished_at = finished
    return a


def sonar(ncloc, smells, bugs=0, coverage_unavailable=True, language="Python"):
    ms = [
        measured("github.primary_language", language, "github"),
        measured("github.stars", 10, "github"),
        measured("readme.present", True, "github"),
        measured("sonar.ncloc", ncloc),
        measured("sonar.code_smells", smells),
        measured("sonar.bugs", bugs),
        measured("sonar.sqale_rating", 1),
        measured("sonar.sqale_index", 150),
        measured("sonar.duplicated_lines_density", 3.5),
        Measurement(
            "sonar.quality_gate",
            "OK",
            MeasurementStatus.MEASURED,
            "sonarqube",
            detail={"conditions": []},
        ),
    ]
    if coverage_unavailable:
        ms.append(Measurement.unavailable("sonar.coverage", "sonarqube", "no coverage report"))
    return ms


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'dash.db'}")
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def seeded(sessions):
    with sessions.begin() as s:
        seed_analysis(s, "pallets/itsdangerous", 1, "a" * 40, T0, sonar(1000, 10))
        seed_analysis(
            s, "pallets/itsdangerous", 1, "b" * 40, T0 + timedelta(days=1), sonar(1100, 8)
        )
        seed_analysis(s, "psf/requests", 2, "c" * 40, T0, sonar(4000, 40, language="Python"))
        # A failed and a pending analysis must not appear in reports.
        failed = store.create_analysis(s, RepoRef("ghost", "gone"))
        store.finish_analysis(failed, AnalysisStatus.FAILED, "repository not found")
        store.create_analysis(s, RepoRef("queued", "repo"))
    return sessions


# --- formatting --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("sonar.sqale_rating", 1, "A"),
        ("sonar.security_rating", 4.0, "D"),
        ("readme.present", False, "No"),
        ("sonar.sqale_index", 45, "45 min"),
        ("sonar.sqale_index", 150, "2.5 h"),
        ("sonar.sqale_index", 960, "2.0 d"),
        ("sonar.duplicated_lines_density", 3.5, "3.5 %"),
        ("github.stars", 3146, "3,146"),
        ("github.topics", ["a", "b"], "a, b"),
        ("github.topics", [], "none"),
        ("github.languages_bytes", {"Shell": 25, "Python": 75}, "Python 75%, Shell 25%"),
        ("github.pushed_at", "2025-06-14T20:35:46Z", "2025-06-14"),
        ("sonar.coverage", None, data.UNAVAILABLE),
    ],
)
def test_format_value(key, value, expected):
    assert data.format_value(metric(key), value) == expected


def test_unknown_key_gets_generic_metric():
    m = metric("doc.something_new")
    assert m.label == "doc.something_new"
    assert "doc.something_new" not in CATALOG


# --- tables --------------------------------------------------------------------------------


def test_measurement_table_keeps_provenance_and_unavailable_reason(seeded):
    with seeded() as s:
        analysis = store.completed_analyses(s)[0]
    table = data.measurement_table(analysis)
    coverage = table[table["Key"] == "sonar.coverage"].iloc[0]
    assert coverage["Value"] == data.UNAVAILABLE
    assert coverage["Status"] == "unavailable"
    assert coverage["Note"] == "no coverage report"
    assert set(table["Source"]) == {"github", "sonarqube"}

    tests_only = data.measurement_table(analysis, Section.TESTS)
    assert list(tests_only["Key"]) == ["sonar.coverage"]


def test_readme_and_structure_rows_show_their_evidence(sessions, tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "LICENSE").write_text("MIT")
    readme = "# Tool\n\n```\npip install tool\n```\n\n## Usage\nRun it.\n"
    with sessions.begin() as s:
        seed_analysis(
            s,
            "octo/tool",
            3,
            "d" * 40,
            T0,
            analyze_readme(readme) + inspect_tree(tmp_path / "src"),
        )
    with sessions() as s:
        analysis = store.completed_analyses(s)[0]
    docs = data.measurement_table(analysis, Section.DOCUMENTATION).set_index("Key")
    assert docs.loc["readme.has_installation", "Value"] == "Yes"
    assert docs.loc["readme.has_installation", "Note"] == 'command "pip install"'
    assert docs.loc["readme.has_usage", "Note"] == 'heading "usage"'
    assert docs.loc["readme.has_tests", "Value"] == "No"
    setup = data.measurement_table(analysis, Section.SETUP).set_index("Key")
    assert setup.loc["repo.license_files", "Value"] == "LICENSE"
    assert data.measurement_table(analysis).set_index("Key").loc["repo.ci", "Value"] == "none"
    assert not any(k not in CATALOG for k in data.measurement_table(analysis)["Key"])


def test_per_kloc_is_none_when_an_input_is_unavailable(seeded):
    with seeded() as s:
        analysis = store.completed_analyses(s)[0]
    assert data.per_kloc(analysis, "sonar.code_smells") == pytest.approx(10.0)
    assert data.per_kloc(analysis, "sonar.vulnerabilities") is None  # never measured
    assert data.numeric_value(analysis, "sonar.coverage") is None  # unavailable, not 0
    assert data.numeric_value(analysis, "readme.present") is None  # bool is not a number


def test_latest_per_repository_and_comparison(seeded):
    with seeded() as s:
        latest = store.latest_completed_per_repository(s)
    assert len(latest) == 2
    labels = {a.repository.full_name: a for a in latest.values()}
    assert labels["pallets/itsdangerous"].commit_sha == "b" * 40  # most recent one

    frame = data.comparison_frame(labels.values())
    row = frame.set_index("Repository").loc["psf/requests"]
    assert row["Code smells / 1k lines"] == pytest.approx(10.0)
    assert math.isnan(row["Vulnerabilities / 1k lines"])
    assert row["Maintainability rating"] == "A"


def test_history_frame_leaves_gaps_for_unavailable(seeded):
    with seeded() as s:
        repo_id = store.latest_completed_per_repository(s).keys()
        analyses = store.completed_analyses(s, repository_id=min(repo_id))
    smells = data.history_frame(analyses, "sonar.code_smells")
    assert list(smells["Value"]) == [10.0, 8.0]
    assert list(smells["Commit"]) == ["aaaaaaa", "bbbbbbb"]
    coverage = data.history_frame(analyses, "sonar.coverage")
    assert coverage["Value"].isna().all()
    assert "sonar.coverage" not in data.numeric_keys(analyses)
    assert "sonar.code_smells" in data.numeric_keys(analyses)


def test_find_active_analysis_ignores_finished(seeded):
    with seeded() as s:
        assert store.find_active_analysis(s, "Queued/Repo") is not None  # case-insensitive
        assert store.find_active_analysis(s, "ghost/gone") is None  # failed
        assert store.find_active_analysis(s, "psf/requests") is None  # completed


def test_age():
    now = T0 + timedelta(hours=3, minutes=5)
    assert data.age(T0, now) == "3 h ago"
    assert data.age(T0.replace(tzinfo=None), now) == "3 h ago"  # SQLite naive timestamps
    assert data.age(None, now) == ""


# --- rendering (Streamlit AppTest: runs the real pages without a browser) ----------------

APP = str(Path(data.__file__).with_name("app.py"))


@pytest.fixture
def app_env(seeded, tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'dash.db'}")
    get_settings.cache_clear()
    st.cache_resource.clear()  # the engine is cached per process
    yield
    get_settings.cache_clear()
    st.cache_resource.clear()


def run_page(page: str) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    if page != "analyze":
        at.switch_page(f"routes/{page}.py")
        at.run()
    assert not at.exception, at.exception
    return at


def test_analyze_page_lists_queue(app_env):
    at = run_page("analyze")
    assert at.title[0].value == "Analyze a repository"
    statuses = {m.label: m.value for m in at.metric}
    assert statuses["Completed"] == "3"
    assert statuses["Pending"] == "1"


def test_submit_rejects_bad_url_and_deduplicates(app_env, seeded):
    at = run_page("analyze")
    at.text_input[0].input("https://gitlab.com/a/b")
    at.button[0].click().run()
    assert any("github.com" in e.value for e in at.error)

    at.text_input[0].input("https://github.com/queued/repo")
    at.button[0].click().run()
    assert any("already pending" in i.value for i in at.info)

    at.text_input[0].input("https://github.com/psf/requests")
    at.button[0].click().run()
    assert any("queued" in s.value for s in at.success)
    with seeded() as s:
        assert store.find_active_analysis(s, "psf/requests") is not None


@pytest.mark.parametrize("page", ["report", "compare", "history"])
def test_pages_render(app_env, page):
    at = run_page(page)
    assert at.title


def test_report_shows_quality_gate_and_unavailable_coverage(app_env):
    at = run_page("report")
    assert any(m.label == "Maintainability rating" and m.value == "A" for m in at.metric)
    shown = " ".join(str(df.value.to_dict()) for df in at.dataframe)
    assert "no coverage report" in shown
