import pytest

from repoinsight.domain import (
    InvalidRepositoryUrl,
    Measurement,
    MeasurementStatus,
    RepoRef,
    parse_github_url,
)


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/psf/requests",
        "https://github.com/psf/requests/",
        "https://github.com/psf/requests.git",
        "http://www.github.com/psf/requests",
        "  https://github.com/psf/requests  ",
    ],
)
def test_parse_accepts_repository_root(url):
    assert parse_github_url(url) == RepoRef("psf", "requests")


@pytest.mark.parametrize(
    "url",
    [
        "https://gitlab.com/psf/requests",
        "https://github.com.evil.com/psf/requests",
        "https://github.com/psf",
        "https://github.com/psf/requests/tree/main",
        "https://github.com/psf/requests?tab=readme",
        "https://user:pass@github.com/psf/requests",
        "https://github.com:8443/psf/requests",
        "git@github.com:psf/requests.git",
        "file:///etc/passwd",
        "https://github.com/-bad/requests",
        "https://github.com/psf/..",
    ],
)
def test_parse_rejects_everything_else(url):
    with pytest.raises(InvalidRepositoryUrl):
        parse_github_url(url)


def test_measurement_unavailable_has_no_value():
    m = Measurement.unavailable("sonar.coverage", "sonarqube", "no coverage report")
    assert m.value is None and m.status is MeasurementStatus.UNAVAILABLE


def test_measurement_rejects_missing_value_disguised_as_measured():
    with pytest.raises(ValueError):
        Measurement("github.stars", None, MeasurementStatus.MEASURED, "github")
    with pytest.raises(ValueError):
        Measurement("github.stars", 0, MeasurementStatus.UNAVAILABLE, "github")
