"""Rule-based README analysis: which documentation sections exist, plus text features.

Explicit, reproducible grid (contexte.md §4.3): a section counts as present when a
heading names it, or, for a few sections, when the README contains unambiguous evidence
(an install command, a test command, a link to CONTRIBUTING/LICENSE). Code blocks are
separated from the explanatory text before anything is counted.

These rules are also the baseline the documentation ML model will have to beat.
Values are `computed` by RepoInsight; each positive result records its evidence.
"""

import re
from dataclasses import dataclass, field

from repoinsight.domain import Measurement, MeasurementStatus

SOURCE = "repoinsight"

# Heading patterns are matched against a normalised heading (lowercase, no markup).
# French variants are included: some analysed READMEs are in French.
_SECTIONS: dict[str, str] = {
    "overview": r"about|overview|introduction|description|what is|why|motivation|présentation"
    r"|à propos",
    "features": r"features?|highlights|capabilities|what it does|fonctionnalités",
    "prerequisites": r"prerequisites?|requirements?|dependencies|before you (?:begin|start)"
    r"|supported versions?|compatibility|prérequis|dépendances",
    "installation": r"install(?:ation|ing)?|set ?up|getting started|quick ?start"
    r"|build(?:ing)? from source|mise en place",
    "configuration": r"config(?:uration|uring)?|settings|environment variables?|options"
    r"|customi[sz](?:ation|ing)|paramétrage",
    "usage": r"usage|how to (?:use|run)|examples?|getting started|quick ?start|tutorial"
    r"|basic use|run(?:ning)? (?:it|locally|the (?:app|application|project|server))"
    r"|utilisation|exemples?|lancement|démarrage",
    "documentation": r"documentation|docs|api(?: reference)?|reference|user guide",
    "tests": r"tests?|testing|running (?:the )?tests|tests unitaires",
    "contributing": r"contribut(?:e|ing|ion)|development|developing|hacking",
    "license": r"licen[cs]es?|licence",
}
_SECTION_RES = {
    name: re.compile(rf"(?:^|\b)(?:{pattern})(?:\b|$)") for name, pattern in _SECTIONS.items()
}

# Evidence found in code blocks or inline code, for sections often written without a heading.
_INSTALL_CMD = re.compile(
    r"\b(?:pip3? install|uv (?:add|pip install|sync)|poetry (?:add|install)|pipx install"
    r"|conda install|npm (?:install|i)\b|yarn add|pnpm (?:add|install)|go (?:get|install)"
    r"|cargo (?:add|install)|gem install|composer (?:require|install)|brew install"
    r"|apt(?:-get)? install|docker pull|git clone)"
)
_TEST_CMD = re.compile(
    r"\b(?:pytest|python -m (?:pytest|unittest)|tox\b|nox\b|npm (?:run )?test|yarn test"
    r"|pnpm test|go test|cargo test|make test|mvn test|gradlew? test|rake (?:test|spec)|rspec)"
)
# Inline link, reference-style definition, or HTML link pointing at the file/page.
_LINK_TO = {
    "contributing": re.compile(
        r"\]\([^)]*contributing[^)]*\)|^\s*\[[^\]]+\]:\s*\S*contributing|href=\S*contributing",
        re.I | re.M,
    ),
    "license": re.compile(
        r"\]\([^)]*licen[cs]e[^)]*\)|^\s*\[[^\]]+\]:\s*\S*licen[cs]e|href=\S*licen[cs]e"
        r"|licensed under",
        re.I | re.M,
    ),
}
_INTRO_MIN_WORDS = 12

_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_RST_CODE = re.compile(r"^\.\. (?:code-block|code|sourcecode)::")
_ATX = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_UNDERLINE = re.compile(r"^\s*([=\-~^\"'`#*+:.])\1{2,}\s*$")
_HTML_HEADING = re.compile(r"<h([1-6])[^>]*>(.*?)</h\1>", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")
_MD_IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)[^)]*\)")
_HTML_IMAGE = re.compile(r"<img\b[^>]*>", re.I)
_RST_IMAGE = re.compile(r"^\.\. (?:image|figure)::", re.M)
_RST_IMAGE_LINE = re.compile(r"^\.\. (?:image|figure)::.*$", re.M)
_URL = re.compile(r"https?://[^\s)\]>\"'`]+")
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_WORD = re.compile(r"[^\W\d_][\w'-]*")
_LIST_OR_TABLE = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|\|)")


@dataclass
class _Parsed:
    prose: list[str] = field(default_factory=list)  # explanatory text, code removed
    code: list[str] = field(default_factory=list)  # one string per code block
    headings: list[tuple[int, str]] = field(default_factory=list)  # (level, raw text)
    intro_words: int = 0  # words of prose before the first level-2+ heading


def _split(text: str) -> _Parsed:
    """Separate code blocks from prose and collect headings (Markdown, RST, HTML)."""
    out = _Parsed()
    lines = text.replace("\r\n", "\n").split("\n")
    fence: str | None = None
    block: list[str] = []
    rst_block = False
    seen_section_heading = False
    underline_at = -1  # index of the current setext/RST heading's underline
    for i, line in enumerate(lines):
        if i == underline_at:  # '~~~~~' under a heading is not a code fence
            continue
        if fence is not None:  # inside a fenced code block
            if line.strip().startswith(fence):
                out.code.append("\n".join(block))
                fence, block = None, []
            else:
                block.append(line)
            continue
        if rst_block:  # RST code block: indented lines (or blank) after the directive
            if not line.strip() or line[:1].isspace():
                block.append(line)
                continue
            out.code.append("\n".join(block))
            rst_block, block = False, []
        if m := _FENCE.match(line):
            fence = m.group(1)[0] * 3
            continue
        if _RST_CODE.match(line):
            rst_block = True
            continue

        heading = None
        if m := _ATX.match(line):
            heading = (len(m.group(1)), m.group(2))
        elif (
            i + 1 < len(lines)
            and line.strip()
            and _UNDERLINE.match(lines[i + 1])
            and not _UNDERLINE.match(line)
            and not _LIST_OR_TABLE.match(line)
        ):
            heading = (1 if lines[i + 1].strip()[0] == "=" else 2, line.strip())
            underline_at = i + 1
        elif _UNDERLINE.match(line):
            continue  # the underline (or an RST overline / horizontal rule)
        if heading is not None:
            out.headings.append(heading)
            seen_section_heading |= heading[0] >= 2
            continue
        out.prose.append(line)
        if not seen_section_heading:
            out.intro_words += len(_words(line))
    if block:  # unterminated block: still code
        out.code.append("\n".join(block))

    prose = "\n".join(out.prose)
    for m in _HTML_HEADING.finditer(prose):
        out.headings.append((int(m.group(1)), _TAG.sub(" ", m.group(2))))
    return out


def _words(line: str) -> list[str]:
    line = _MD_IMAGE.sub(" ", line)
    line = _MD_LINK.sub(r"\1", line)
    line = _URL.sub(" ", _TAG.sub(" ", line))
    return _WORD.findall(line)


def _normalise(heading: str) -> str:
    heading = _MD_LINK.sub(r"\1", _TAG.sub(" ", heading))
    heading = re.sub(r"[*_`:#]|^\s*\d+(?:\.\d+)*[.)]?\s", " ", heading.lower())
    return " ".join(heading.split())


def analyze_readme(text: str) -> list[Measurement]:
    parsed = _split(text)
    prose = "\n".join(parsed.prose)
    code = "\n".join(parsed.code) + "\n" + "\n".join(_INLINE_CODE.findall(prose))
    headings = [(level, _normalise(h)) for level, h in parsed.headings]

    measurements = []
    for name, pattern in _SECTION_RES.items():
        evidence = next(
            ({"method": "heading", "heading": h} for _, h in headings if pattern.search(h)),
            None,
        )
        if evidence is None:
            evidence = _content_evidence(name, code, prose, parsed)
        measurements.append(
            Measurement(
                f"readme.has_{name}",
                evidence is not None,
                MeasurementStatus.COMPUTED,
                SOURCE,
                detail=evidence or {"method": "rules", "headings_checked": len(headings)},
            )
        )

    images = (
        len(_MD_IMAGE.findall(prose))
        + len(_HTML_IMAGE.findall(prose))
        + len(_RST_IMAGE.findall(prose))
    )
    without_images = _RST_IMAGE_LINE.sub(" ", _HTML_IMAGE.sub(" ", _MD_IMAGE.sub(" ", prose)))
    features = {
        "readme.word_count": sum(len(_words(line)) for line in parsed.prose),
        "readme.heading_count": len(headings),
        "readme.code_block_count": len(parsed.code),
        "readme.link_count": len(_URL.findall(without_images)),
        "readme.image_count": images,
    }
    measurements += [
        Measurement(key, value, MeasurementStatus.COMPUTED, SOURCE, detail={"method": "rules"})
        for key, value in features.items()
    ]
    return measurements


FEATURE_KEYS = (
    "readme.word_count",
    "readme.heading_count",
    "readme.code_block_count",
    "readme.link_count",
    "readme.image_count",
)


def readme_unavailable(reason: str) -> list[Measurement]:
    """No README to analyse: every README measurement is unavailable (never 0 or False)."""
    keys = [f"readme.has_{name}" for name in _SECTIONS] + list(FEATURE_KEYS)
    return [Measurement.unavailable(key, SOURCE, reason) for key in keys]


def _content_evidence(name: str, code: str, prose: str, parsed: _Parsed) -> dict | None:
    if name == "installation" and (m := _INSTALL_CMD.search(code)):
        return {"method": "command", "match": m.group(0)}
    if name == "tests" and (m := _TEST_CMD.search(code)):
        return {"method": "command", "match": m.group(0)}
    if name in _LINK_TO and (m := _LINK_TO[name].search(prose)):
        return {"method": "link", "match": m.group(0)[:200]}
    if name == "overview" and parsed.intro_words >= _INTRO_MIN_WORDS:
        return {"method": "introduction", "words": parsed.intro_words}
    return None
