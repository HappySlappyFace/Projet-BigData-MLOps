"""Parse what the sandbox VM wrote, then map it to measurements.

Everything in the output disk was produced inside the VM, next to untrusted code, so it
is treated as hostile: streamed (never extracted to disk), only known member names,
regular files only, size caps, and XML refused if it declares a DTD/entities.
"""

import json
import re
import tarfile
import xml.etree.ElementTree as ET  # Element type only; parsing goes through defusedxml
from dataclasses import dataclass, field
from pathlib import Path

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring as safe_fromstring

from repoinsight.domain import Measurement, MeasurementStatus
from repoinsight.execution.policy import is_test_code

SOURCE = "sandbox"
_CAPS = {"result.json": 256 * 1024, "junit.xml": 8 * 1024 * 1024, "coverage.xml": 8 * 1024 * 1024}
_LOG = re.compile(r"^logs/[a-z0-9_.-]{1,96}\.txt$")
_LOG_CAP = 512 * 1024
_MAX_MEMBERS = 64


class OutputRejected(Exception):
    """The VM's output is malformed or violates the format; nothing from it is trusted."""


@dataclass
class RawResult:
    result: dict
    files: dict[str, bytes] = field(default_factory=dict)


def read_output(path: Path) -> RawResult:
    files: dict[str, bytes] = {}
    try:
        with path.open("rb") as dev, tarfile.open(fileobj=dev, mode="r|") as tar:
            for i, member in enumerate(tar):
                if i >= _MAX_MEMBERS:
                    raise OutputRejected("too many members in sandbox output")
                cap = _CAPS.get(member.name) or (_LOG_CAP if _LOG.match(member.name) else None)
                if cap is None or not member.isfile() or member.name in files:
                    raise OutputRejected(f"unexpected member in sandbox output: {member.name!r}")
                if member.size > cap:
                    raise OutputRejected(f"{member.name} exceeds {cap} bytes")
                files[member.name] = tar.extractfile(member).read(cap)
    except (tarfile.TarError, OSError) as exc:
        raise OutputRejected(f"unreadable sandbox output: {exc}") from exc
    if "result.json" not in files:
        raise OutputRejected("result.json missing from sandbox output")
    try:
        result = json.loads(files.pop("result.json"))
    except ValueError as exc:
        raise OutputRejected(f"invalid result.json: {exc}") from exc
    if not isinstance(result, dict) or not isinstance(result.get("steps"), list):
        raise OutputRejected("result.json has no steps list")
    return RawResult(result, files)


def parse_xml(data: bytes) -> ET.Element:
    """Any DTD is refused (whatever the encoding), so no entity expansion or XXE."""
    try:
        return safe_fromstring(data, forbid_dtd=True)
    except DefusedXmlException as exc:
        raise OutputRejected(f"XML with DTD/entity declarations refused: {exc}") from exc
    except ET.ParseError as exc:
        raise OutputRejected(f"invalid XML: {exc}") from exc


@dataclass(frozen=True)
class JUnitCounts:
    tests: int
    failures: int
    errors: int
    skipped: int
    time_s: float

    @property
    def passed(self) -> int:
        return max(self.tests - self.failures - self.errors - self.skipped, 0)


def junit_counts(data: bytes) -> JUnitCounts:
    root = parse_xml(data)
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    if root.tag not in ("testsuite", "testsuites"):
        raise OutputRejected(f"unexpected JUnit root element {root.tag!r}")

    def total(attr: str, cast=int):
        try:
            return sum(cast(s.get(attr, 0) or 0) for s in suites)
        except ValueError as exc:
            raise OutputRejected(f"non-numeric JUnit attribute {attr}") from exc

    return JUnitCounts(
        total("tests"), total("failures"), total("errors"), total("skipped"), total("time", float)
    )


def rebase_coverage(data: bytes, source_dir: Path) -> bytes:
    """Point the Cobertura <source> at the host copy of the code so SonarQube can match
    file paths (the VM ran the tests from its own /work/src)."""
    root = parse_xml(data)
    if root.tag != "coverage":
        raise OutputRejected("coverage.xml is not a Cobertura report")
    measured = {c.get("filename", "") for c in root.iter("class")}
    if not any(name and not is_test_code(name) for name in measured):
        # e.g. the tests imported an installed copy of the package instead of the source
        # tree: a coverage figure computed from such a report would be meaningless.
        raise OutputRejected("coverage report measured no production code (only tests)")
    sources = root.find("sources")
    if sources is None:
        sources = ET.SubElement(root, "sources")
    for old in list(sources):
        sources.remove(old)
    ET.SubElement(sources, "source").text = str(source_dir)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _step(raw: RawResult, name: str) -> dict | None:
    return next(
        (s for s in raw.result["steps"] if isinstance(s, dict) and s.get("name") == name), None
    )


def to_measurements(raw: RawResult) -> list[Measurement]:
    """tests.* and build.* measurements. The guest's exit codes decide the status;
    JUnit gives the counts; nothing is inferred from log text."""
    steps = [s for s in raw.result["steps"] if isinstance(s, dict)]
    install = [s for s in steps if str(s.get("name", "")).startswith("install")]
    install_failed = next(
        (s for s in install if s.get("timed_out") or s.get("exit_code") != 0), None
    )
    tests = _step(raw, "tests")

    out = [
        Measurement(
            "build.install_status",
            "not_needed" if not install else ("failed" if install_failed else "ok"),
            MeasurementStatus.MEASURED,
            SOURCE,
            detail={"steps": [s.get("name") for s in install]},
        )
    ]
    if install_failed or tests is None:
        reason = (
            f"dependency installation failed ({install_failed.get('name')})"
            if install_failed
            else "the test step did not run"
        )
        status = "install_failed" if install_failed else "not_run"
        out.append(
            Measurement(
                "tests.status",
                status,
                MeasurementStatus.MEASURED,
                SOURCE,
                detail={"reason": reason},
            )
        )
        out += [Measurement.unavailable(k, SOURCE, reason) for k in _COUNT_KEYS]
        return out

    if tests.get("timed_out"):
        status = "timeout"
    else:
        # pytest exit codes: 0 all passed, 1 some failed, 5 no tests collected, else error.
        status = {0: "passed", 1: "failed", 5: "no_tests"}.get(tests.get("exit_code"), "error")
    out.append(
        Measurement(
            "tests.status",
            status,
            MeasurementStatus.MEASURED,
            SOURCE,
            detail={"exit_code": tests.get("exit_code"), "duration_s": tests.get("duration_s")},
        )
    )
    junit = raw.files.get("junit.xml")
    if junit is None:
        out += [Measurement.unavailable(k, SOURCE, "no JUnit report produced") for k in _COUNT_KEYS]
        return out
    counts = junit_counts(junit)
    values = {
        "tests.total": counts.tests,
        "tests.passed": counts.passed,
        "tests.failed": counts.failures,
        "tests.errors": counts.errors,
        "tests.skipped": counts.skipped,
        "tests.duration_s": round(counts.time_s, 2),
    }
    out += [Measurement(k, values[k], MeasurementStatus.MEASURED, SOURCE) for k in _COUNT_KEYS]
    return out


_COUNT_KEYS = (
    "tests.total",
    "tests.passed",
    "tests.failed",
    "tests.errors",
    "tests.skipped",
    "tests.duration_s",
)
