"""Dashboard pages. Data shaping lives in `data.py`; this module only renders."""

from datetime import UTC, datetime

import altair as alt
import pandas as pd
import streamlit as st
from sqlalchemy.orm import sessionmaker

from repoinsight.config import get_settings
from repoinsight.dashboard import data
from repoinsight.dashboard.catalog import PER_KLOC, Section, metric
from repoinsight.domain import AnalysisStatus, InvalidRepositoryUrl, parse_github_url
from repoinsight.storage import analyses as store
from repoinsight.storage.db import AnalysisRow, make_session_factory

# Reference palette (dataviz skill): categorical slot 1, light / dark steps.
SERIES_1 = {"light": "#257de0", "dark": "#338ced"}

PROVENANCE_HELP = (
    "**measured**: reported by GitHub or SonarQube · **computed**: derived by RepoInsight "
    "· **predicted**: output of a trained model · **unavailable**: could not be obtained "
    "(the note says why). An unavailable value is never treated as zero."
)

MEASUREMENT_COLUMNS = {
    "Metric": st.column_config.TextColumn(width="medium"),
    "Value": st.column_config.TextColumn(width="medium"),
    "Status": st.column_config.TextColumn(width="small"),
    "Source": st.column_config.TextColumn(width="small"),
    "Collected": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm", width="small"),
    "Note": st.column_config.TextColumn(width="large"),
    "Key": None,  # hidden
}


@st.cache_resource
def session_factory() -> sessionmaker:
    """One engine/pool per dashboard process, shared by all browser sessions."""
    return make_session_factory(get_settings().database_url)


def _series_color() -> str:
    return SERIES_1["dark" if st.context.theme.type == "dark" else "light"]


def _repo_label(a: AnalysisRow) -> str:
    return a.repository.full_name if a.repository else a.requested_full_name


# --- Analyze ---------------------------------------------------------------------------


def analyze(sessions: sessionmaker) -> None:
    st.title("Analyze a repository")
    st.caption(
        "Submit a public GitHub repository. The worker collects its metadata and README, "
        "downloads the exact commit and runs SonarQube static analysis. "
        "No code from the repository is executed."
    )
    with st.form("submit", clear_on_submit=True, border=False):
        url = st.text_input("Repository URL", placeholder="https://github.com/owner/name")
        if st.form_submit_button("Analyze", type="primary", icon=":material/play_arrow:"):
            _submit(sessions, url)
    _queue(sessions)


def _submit(sessions: sessionmaker, url: str) -> None:
    try:
        ref = parse_github_url(url)
    except InvalidRepositoryUrl as exc:
        st.error(str(exc), icon=":material/error:")
        return
    with sessions.begin() as session:
        active = store.find_active_analysis(session, ref.full_name)
        if active is not None:
            st.info(
                f"{ref.full_name} is already {active.status}; it was not queued again.",
                icon=":material/info:",
            )
            return
        store.create_analysis(session, ref)
    st.success(
        f"{ref.full_name} queued. It appears below and refreshes automatically.",
        icon=":material/check_circle:",
    )


@st.fragment(run_every=5)
def _queue(sessions: sessionmaker) -> None:
    with sessions() as session:
        counts = store.count_by_status(session)
        recent = store.list_analyses(session, limit=25)

    cols = st.columns(4)
    for col, status in zip(cols, AnalysisStatus, strict=True):
        col.metric(status.capitalize(), counts.get(status, 0))

    st.subheader("Recent analyses")
    if not recent:
        st.info("No analyses yet. Submit a repository above.", icon=":material/info:")
        return
    now = datetime.now(UTC)
    table = pd.DataFrame(
        [
            {
                "Repository": a.requested_full_name,
                "Status": a.status,  # plain text: dataframes don't render icon codes
                "Commit": (a.commit_sha or "")[:7],
                "Requested": data.age(a.requested_at, now),
                "Duration (s)": (a.finished_at - a.started_at).total_seconds()
                if a.finished_at and a.started_at
                else None,
                "Error": a.error or "",
            }
            for a in recent
        ]
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={
            "Duration (s)": st.column_config.NumberColumn(format="%.0f"),
            "Error": st.column_config.TextColumn(width="large"),
        },
    )
    if counts.get(AnalysisStatus.PENDING) and not counts.get(AnalysisStatus.RUNNING):
        st.caption(
            ":material/warning: Analyses are pending but none is running: "
            "check that the worker is up (`docker compose ps worker`)."
        )


# --- Report ----------------------------------------------------------------------------


def _pick_repository(sessions: sessionmaker, key: str) -> list[AnalysisRow] | None:
    """Repository selector; returns that repository's completed analyses (oldest first)."""
    with sessions() as session:
        latest = store.latest_completed_per_repository(session)
    if not latest:
        st.info("No completed analysis yet. Start one from **Analyze**.", icon=":material/info:")
        return None
    options = sorted(latest, key=lambda rid: _repo_label(latest[rid]))
    repo_id = st.selectbox(
        "Repository", options, format_func=lambda rid: _repo_label(latest[rid]), key=key
    )
    with sessions() as session:
        return store.completed_analyses(session, repository_id=repo_id)


def report(sessions: sessionmaker) -> None:
    st.title("Repository report")
    analyses = _pick_repository(sessions, key="report_repo")
    if analyses is None:
        return
    newest_first = list(reversed(analyses))
    analysis = st.selectbox(
        "Analysis",
        newest_first,
        format_func=lambda a: f"{a.finished_at:%Y-%m-%d %H:%M} UTC · commit {a.commit_sha[:7]}",
    )

    name = _repo_label(analysis)
    st.markdown(
        f"**[{name}](https://github.com/{name})** at commit "
        f"[`{analysis.commit_sha[:7]}`](https://github.com/{name}/tree/{analysis.commit_sha})"
    )
    st.caption(PROVENANCE_HELP)

    _headline(analysis)

    tabs = st.tabs([s.value for s in Section] + ["All values"])
    for tab, section in zip(tabs, Section, strict=False):
        with tab:
            _section(analysis, section)
    with tabs[-1]:
        st.dataframe(
            data.measurement_table(analysis),
            hide_index=True,
            width="stretch",
            column_config={**MEASUREMENT_COLUMNS, "Key": st.column_config.TextColumn()},
        )


def _headline(analysis: AnalysisRow) -> None:
    rows = data.by_key(analysis)
    gate = rows.get("sonar.quality_gate")
    cols = st.columns(4)
    with cols[0]:
        st.caption("Quality Gate (SonarQube)")
        if gate is None or gate.value is None:
            st.badge("Not evaluated", icon=":material/remove:", color="gray")
        elif gate.value == "OK":
            st.badge("Passed", icon=":material/check_circle:", color="green")
        else:
            st.badge(f"Failed ({gate.value})", icon=":material/cancel:", color="red")
    for col, key in zip(
        cols[1:],
        ("sonar.reliability_rating", "sonar.security_rating", "sonar.sqale_rating"),
        strict=True,
    ):
        m = metric(key)
        row = rows.get(key)
        col.metric(
            m.label,
            data.format_value(m, row.value if row else None),
            help="SonarQube rating, A (best) to E (worst).",
        )

    failed = [
        c
        for c in ((gate.detail or {}).get("conditions", []) if gate else [])
        if c.get("status") == "ERROR"
    ]
    if failed:
        st.warning(
            "Quality Gate conditions not met: "
            + "; ".join(
                f"{metric('sonar.' + str(c.get('metricKey'))).label} = {c.get('actualValue')} "
                f"(threshold {c.get('comparator')} {c.get('errorThreshold')})"
                for c in failed
            ),
            icon=":material/warning:",
        )


_NOT_YET = {
    Section.DOCUMENTATION: (
        "README content analysis (sections such as installation, usage, tests) and the "
        "documentation quality model are not implemented yet: only the presence of a "
        "README is measured."
    ),
    Section.TESTS: (
        "Tests and builds are not executed: this requires the isolated VM sandbox, which "
        "is not enabled. Coverage is therefore unavailable, not zero."
    ),
}


def _section(analysis: AnalysisRow, section: Section) -> None:
    if section in _NOT_YET:
        st.info(_NOT_YET[section], icon=":material/info:")
    if section == Section.CODE_QUALITY:
        st.caption(
            "No issue of a category means none was detected by the SonarQube rules that "
            "ran, not that the code is free of such issues."
        )
    table = data.measurement_table(analysis, section)
    if table.empty:
        st.caption("No measurements in this section.")
        return
    st.dataframe(table, hide_index=True, width="stretch", column_config=MEASUREMENT_COLUMNS)


# --- Compare ---------------------------------------------------------------------------


def compare(sessions: sessionmaker) -> None:
    st.title("Compare repositories")
    st.caption(
        "Latest completed analysis of each repository. Totals grow with project size, so "
        "issue counts and complexity are compared **per 1,000 lines of code** "
        "(computed by RepoInsight from SonarQube values)."
    )
    with sessions() as session:
        latest = store.latest_completed_per_repository(session)
    if len(latest) < 2:
        st.info("At least two analysed repositories are needed.", icon=":material/info:")
        return
    by_label = {_repo_label(a): a for a in latest.values()}
    chosen = st.multiselect(
        "Repositories", sorted(by_label), default=sorted(by_label)[:5], max_selections=12
    )
    if len(chosen) < 2:
        st.caption("Select at least two repositories.")
        return
    selected = [by_label[label] for label in chosen]

    languages = {data.primary_language(a) or "unknown" for a in selected}
    if len(languages) > 1:
        st.warning(
            f"Mixed primary languages ({', '.join(sorted(languages))}): SonarQube applies "
            "different rules per language, so these values are only roughly comparable.",
            icon=":material/warning:",
        )

    frame = data.comparison_frame(selected)
    st.dataframe(
        frame,
        hide_index=True,
        width="stretch",
        column_config={
            "Analysed": st.column_config.DatetimeColumn(format="YYYY-MM-DD"),
            "Lines of code": st.column_config.NumberColumn(format="localized"),
            "Duplicated lines": st.column_config.NumberColumn("Duplicated lines (%)"),
            "Debt ratio": st.column_config.NumberColumn("Debt ratio (%)"),
            **{
                c: st.column_config.NumberColumn(format="%.2f")
                for c in frame.columns
                if c.endswith("/ 1k lines")
            },
        },
    )

    key = st.selectbox(
        "Chart", PER_KLOC, format_func=lambda k: f"{metric(k).label} per 1,000 lines"
    )
    column = f"{metric(key).label} / 1k lines"
    plotted = frame[["Repository", "Commit", column]].rename(columns={column: "Value"})
    missing = plotted[plotted["Value"].isna()]["Repository"].tolist()
    plotted = plotted.dropna(subset=["Value"])
    if plotted.empty:
        st.caption("No repository has this value.")
    else:
        color = _series_color()
        base = alt.Chart(plotted, title=f"{metric(key).label} per 1,000 lines of code").encode(
            x=alt.X("Value:Q", title=None),
            y=alt.Y("Repository:N", sort="-x", title=None, axis=alt.Axis(labelLimit=320)),
            tooltip=[
                alt.Tooltip("Repository:N"),
                alt.Tooltip("Commit:N"),
                alt.Tooltip("Value:Q", format=".2f", title="per 1k lines"),
            ],
        )
        bars = base.mark_bar(color=color, cornerRadiusEnd=4, size=18)
        # Direct value labels: a measured 0 has no visible bar, so it needs its number.
        labels = base.mark_text(align="left", dx=6).encode(text=alt.Text("Value:Q", format=".2f"))
        chart = (bars + labels).properties(height=alt.Step(30))
        st.altair_chart(chart, width="stretch")
    if missing:
        st.caption(f"Not plotted (value unavailable, not zero): {', '.join(missing)}")


# --- History ---------------------------------------------------------------------------


def history(sessions: sessionmaker) -> None:
    st.title("History")
    st.caption("How a repository's measurements evolve across analyses (one point per commit).")
    analyses = _pick_repository(sessions, key="history_repo")
    if analyses is None:
        return

    keys = data.numeric_keys(analyses)
    if not keys:
        st.caption("No numeric measurements for this repository.")
        return
    default = keys.index("sonar.code_smells") if "sonar.code_smells" in keys else 0
    key = st.selectbox("Metric", keys, index=default, format_func=lambda k: metric(k).label)
    m = metric(key)
    frame = data.history_frame(analyses, key)

    if len(frame) < 2:
        st.info(
            "Only one analysis so far: re-analyse the repository later (or after new "
            "commits) to see its evolution.",
            icon=":material/info:",
        )
    else:
        title = f"{m.label}{f' ({m.unit})' if m.unit else ''}"
        color = _series_color()
        base = alt.Chart(frame.dropna(subset=["Value"]), title=title).encode(
            x=alt.X("Analysed:T", title=None),
            y=alt.Y("Value:Q", title=None, scale=alt.Scale(zero=False)),
            tooltip=[
                alt.Tooltip("Analysed:T", format="%Y-%m-%d %H:%M", title="Analysed (UTC)"),
                alt.Tooltip("Commit:N"),
                alt.Tooltip("Value:Q", format=",.2f", title=m.label),
            ],
        )
        chart = base.mark_line(color=color, strokeWidth=2) + base.mark_point(
            color=color, filled=True, size=70
        )
        st.altair_chart(chart, width="stretch")
    if frame["Value"].isna().any():
        st.caption("Analyses where this value was unavailable are left out (not plotted as 0).")

    st.dataframe(
        frame,
        hide_index=True,
        width="stretch",
        column_config={
            "Analysed": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm"),
            "Value": st.column_config.NumberColumn(m.label, format="plain"),
        },
    )
