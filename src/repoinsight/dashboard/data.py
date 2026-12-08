"""Shape stored analyses into tables for the dashboard. No Streamlit here: testable.

Rules carried from the project brief:
- unavailable values stay empty (NaN / "—" with the reason), never 0;
- every displayed value keeps its status, source and collection time;
- values RepoInsight derives (e.g. per-1k-lines ratios) are labelled "computed".
"""

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

import pandas as pd

from repoinsight.dashboard.catalog import CATALOG, PER_KLOC, Metric, Section, metric
from repoinsight.domain import MeasurementStatus
from repoinsight.storage.db import AnalysisRow, MeasurementRow

RATING_LETTERS = {1: "A", 2: "B", 3: "C", 4: "D", 5: "E"}
UNAVAILABLE = "—"


def is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _duration(minutes: float) -> str:
    # SonarQube counts a day of remediation as 8 hours.
    if minutes < 60:
        return f"{minutes:.0f} min"
    if minutes < 8 * 60:
        return f"{minutes / 60:.1f} h"
    return f"{minutes / (8 * 60):.1f} d"


def format_value(m: Metric, value: Any) -> str:
    if value is None:
        return UNAVAILABLE
    if m.rating and is_number(value):
        return RATING_LETTERS.get(round(value), str(value))
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if m.key == "sonar.sqale_index" and is_number(value):
        return _duration(value)
    if isinstance(value, dict):
        total = sum(v for v in value.values() if is_number(v)) or 1
        parts = sorted(value.items(), key=lambda kv: -kv[1] if is_number(kv[1]) else 0)
        return ", ".join(f"{k} {v / total:.0%}" if is_number(v) else f"{k} {v}" for k, v in parts)
    if isinstance(value, list):
        return ", ".join(map(str, value)) or "none"
    if m.key.endswith("_at") and isinstance(value, str):
        return value[:10]  # ISO timestamp -> date
    if is_number(value):
        text = f"{value:,.0f}" if float(value).is_integer() else f"{value:,.1f}"
        return f"{text} {m.unit}".strip()
    return str(value)


def _note(row: MeasurementRow, m: Metric) -> str:
    detail = row.detail or {}
    if row.status == MeasurementStatus.UNAVAILABLE:
        return detail.get("reason", "not available")
    return _evidence(detail) or m.help


def _evidence(detail: dict) -> str | None:
    """Why a rule-based result is positive (see documentation/readme.py)."""
    match detail.get("method"):
        case "heading":
            return f'heading "{detail.get("heading", "")}"'
        case "command" | "link":
            return f'{detail["method"]} "{detail.get("match", "")}"'
        case "introduction":
            return f"introduction paragraph ({detail.get('words')} words)"
    return None


def by_key(analysis: AnalysisRow) -> dict[str, MeasurementRow]:
    return {row.key: row for row in analysis.measurements}


def measurement_table(analysis: AnalysisRow, section: Section | None = None) -> pd.DataFrame:
    """One row per measurement, in catalog order, with full provenance."""
    rows = by_key(analysis)
    known = [k for k in CATALOG if k in rows]
    unknown = sorted(k for k in rows if k not in CATALOG)
    records = []
    for key in known + unknown:
        row, m = rows[key], metric(key)
        if section is not None and m.section != section:
            continue
        records.append(
            {
                "Metric": m.label,
                "Value": format_value(m, row.value),
                "Status": row.status,
                "Source": row.source,
                "Collected": row.collected_at,
                "Note": _note(row, m),
                "Key": key,
            }
        )
    return pd.DataFrame(
        records, columns=["Metric", "Value", "Status", "Source", "Collected", "Note", "Key"]
    )


def numeric_value(analysis: AnalysisRow, key: str) -> float | None:
    """Value as a number if it was obtained and is numeric; None otherwise (never 0)."""
    row = by_key(analysis).get(key)
    if row is None or row.status == MeasurementStatus.UNAVAILABLE or not is_number(row.value):
        return None
    return float(row.value)


def per_kloc(analysis: AnalysisRow, key: str) -> float | None:
    """Computed: value per 1,000 lines of code; None if either input is unavailable."""
    value, ncloc = numeric_value(analysis, key), numeric_value(analysis, "sonar.ncloc")
    if value is None or not ncloc:
        return None
    return value / ncloc * 1000


def primary_language(analysis: AnalysisRow) -> str | None:
    row = by_key(analysis).get("github.primary_language")
    return row.value if row is not None and isinstance(row.value, str) else None


def comparison_frame(analyses: Iterable[AnalysisRow]) -> pd.DataFrame:
    """One row per analysis: raw measured values plus computed per-1k-lines ratios."""
    records = []
    for a in analyses:
        record: dict[str, Any] = {
            "Repository": a.repository.full_name if a.repository else a.requested_full_name,
            "Commit": (a.commit_sha or "")[:7],
            "Analysed": a.finished_at,
            "Language": primary_language(a),
        }
        for key in ("sonar.ncloc", "sonar.duplicated_lines_density", "sonar.sqale_debt_ratio"):
            record[metric(key).label] = numeric_value(a, key)
        for key in ("sonar.sqale_rating", "sonar.reliability_rating", "sonar.security_rating"):
            value = numeric_value(a, key)
            record[metric(key).label] = None if value is None else RATING_LETTERS.get(round(value))
        for key in PER_KLOC:
            record[f"{metric(key).label} / 1k lines"] = per_kloc(a, key)
        records.append(record)
    frame = pd.DataFrame.from_records(records)
    numeric = [c for c in frame.columns if c.endswith("/ 1k lines")] + [
        metric(k).label
        for k in ("sonar.ncloc", "sonar.duplicated_lines_density", "sonar.sqale_debt_ratio")
    ]
    frame[numeric] = frame[numeric].astype("float64")  # None -> NaN: a gap, not 0
    return frame


def history_frame(analyses: Iterable[AnalysisRow], key: str) -> pd.DataFrame:
    """Value of `key` over completed analyses (unavailable -> NaN, plotted as a gap)."""
    records = [
        {
            "Analysed": a.finished_at,
            "Commit": (a.commit_sha or "")[:7],
            "Value": numeric_value(a, key),
        }
        for a in analyses
    ]
    frame = pd.DataFrame.from_records(records, columns=["Analysed", "Commit", "Value"])
    frame["Value"] = frame["Value"].astype("float64")
    return frame


def numeric_keys(analyses: Iterable[AnalysisRow]) -> list[str]:
    """Catalog keys that have at least one numeric value, for metric pickers."""
    present = {row.key for a in analyses for row in a.measurements if is_number(row.value)}
    return [k for k in CATALOG if k in present]


def age(ts: datetime | None, now: datetime) -> str:
    if ts is None:
        return ""
    if ts.tzinfo is None:  # SQLite drops the timezone; stored values are UTC
        ts = ts.replace(tzinfo=UTC)
    seconds = max(0, int((now - ts).total_seconds()))
    for unit, size in (("d", 86400), ("h", 3600), ("min", 60)):
        if seconds >= size:
            return f"{seconds // size} {unit} ago"
    return f"{seconds} s ago"
