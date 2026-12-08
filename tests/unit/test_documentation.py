from repoinsight.documentation.readme import FEATURE_KEYS, analyze_readme, readme_unavailable
from repoinsight.domain import MeasurementStatus


def by_key(text: str) -> dict:
    return {m.key: m for m in analyze_readme(text)}


def sections(text: str) -> set[str]:
    return {
        k.removeprefix("readme.has_")
        for k, m in by_key(text).items()
        if k.startswith("readme.has_") and m.value
    }


FULL = """\
# Demo

[![CI](https://github.com/o/demo/actions/workflows/ci.yml/badge.svg)](https://github.com/o/demo/actions)

## Features
- fast

## Requirements
Python 3.12+

## Installation
```bash
pip install demo
```

## Configuration
Set `DEMO_HOME`.

## Usage
```python
import demo
```

## API reference
See the docs.

## Running the tests
```bash
pytest
```

## Contributing
PRs welcome.

## License
MIT
"""


def test_all_sections_found_by_heading():
    assert sections(FULL) == {
        "features",
        "prerequisites",
        "installation",
        "configuration",
        "usage",
        "documentation",
        "tests",
        "contributing",
        "license",
    }
    m = by_key(FULL)
    assert m["readme.has_installation"].detail == {"method": "heading", "heading": "installation"}
    assert all(x.status == MeasurementStatus.COMPUTED for x in m.values())
    assert m["readme.code_block_count"].value == 3
    assert m["readme.heading_count"].value == 10
    assert m["readme.image_count"].value == 1
    assert m["readme.link_count"].value == 1  # the badge's image URL is not a link


def test_missing_sections_are_false_with_method_recorded():
    m = by_key("# Tool\n\nShort.\n")
    assert m["readme.has_installation"].value is False
    assert m["readme.has_installation"].detail["method"] == "rules"
    assert m["readme.has_overview"].value is False  # too short to be an introduction


def test_evidence_without_heading():
    text = """\
# Tool

Tool converts spreadsheets into tidy data frames for analysis and reporting pipelines.

```
$ pip install tool
$ python -m pytest
```

See [how to contribute](CONTRIBUTING.md). Licensed under the MIT license.
"""
    m = by_key(text)
    assert m["readme.has_installation"].detail == {"method": "command", "match": "pip install"}
    assert m["readme.has_tests"].detail["method"] == "command"
    assert m["readme.has_contributing"].detail["method"] == "link"
    assert m["readme.has_license"].detail["method"] == "link"
    # everything before the first section heading is introduction (code excluded)
    assert m["readme.has_overview"].detail == {"method": "introduction", "words": 21}


def test_reference_style_link_counts_as_evidence():
    text = "# X\n\nSee the [guide][c].\n\n[c]: https://example.org/contributing/\n"
    assert "contributing" in sections(text)


def test_code_blocks_are_not_prose():
    text = "# X\n\n```\n# Installation\nfoo bar baz\n```\n"
    m = by_key(text)
    assert m["readme.has_installation"].value is False  # '# Installation' is a comment in code
    assert m["readme.heading_count"].value == 1
    assert m["readme.word_count"].value == 0  # 'X' is a heading
    assert m["readme.code_block_count"].value == 1


def test_command_in_prose_is_not_evidence():
    assert "installation" not in sections("# X\n\nNobody should pip install this.\n")


def test_unterminated_fence_is_still_code():
    m = by_key("# X\n\n```\n## Usage\n")
    assert m["readme.has_usage"].value is False


def test_rst_and_setext_headings():
    rst = """\
=====
Title
=====

Installation
------------

.. code-block:: bash

    tox -e py312

Usage
~~~~~

.. image:: https://img.example/badge.svg
"""
    m = by_key(rst)
    assert m["readme.has_installation"].value and m["readme.has_usage"].value
    assert m["readme.has_tests"].detail == {"method": "command", "match": "tox"}
    assert m["readme.code_block_count"].value == 1
    assert m["readme.image_count"].value == 1
    assert m["readme.link_count"].value == 0


def test_list_followed_by_rule_is_not_a_heading():
    assert by_key("- item\n---\n")["readme.heading_count"].value == 0


def test_html_and_french_headings():
    text = '<h2 align="center">Installation</h2>\n\n## Utilisation\n\n## Licence\n'
    assert {"installation", "usage", "license"} <= sections(text)


def test_heading_words_must_match_whole_words():
    # 'latest' contains 'test', 'contests' contains 'test' too
    assert "tests" not in sections("# X\n\n## Latest news\n\n## Contests\n")


def test_numbered_and_decorated_headings():
    assert "installation" in sections("# X\n\n## 1. **Installation** :rocket:\n")


def test_unavailable_covers_every_key():
    keys = {m.key for m in analyze_readme("# X")}
    unavailable = readme_unavailable("repository has no README")
    assert {m.key for m in unavailable} == keys
    assert all(m.value is None and m.status == MeasurementStatus.UNAVAILABLE for m in unavailable)
    assert set(FEATURE_KEYS) <= keys
