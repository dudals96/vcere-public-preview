"""Static SVG of the evidence chain: commit -> changed files -> tests -> explanation levels.

Each level box shows the reader's question of that level, and marks the start level and the level the question was
asked at (contract v0.6). The commit box names the repository and the short id of its first root commit (contract
v0.7, DTAUQ name-root); evidence without a source draws the v0.6 box.

`check_svg` accepts only the static vocabulary `render_svg` emits and only the exact diagram of the given
evidence, so an empty or unrelated SVG cannot be paired with a capsule (VC-QA-020).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as _xml_escape

from .evidence import CommitEvidence, TestEvidence
from .explain import LEVELS
from .quiz import START_LEVEL, make_question

FILE_LIMIT = 8
ROOT_SHORT = 7   # characters of the first root commit id shown in the SVG and the Markdown header
ROOT_SEP = " · root "
NAME_CLIP = 28 - len(ROOT_SEP) - ROOT_SHORT   # the source line keeps the 28 characters of the subject line
COL_X = (20, 230, 470, 680)
BOX_W, BOX_H, GAP = 190, 34, 12
WIDTH = COL_X[-1] + BOX_W + 20


NS = "{http://www.w3.org/2000/svg}"
STYLE = ('text{font:12px sans-serif;fill:#1f2933}.sub{font-size:10px;fill:#52606d}'
         '.node{fill:#f5f7fa;stroke:#9aa5b1}.commit{fill:#e3f8ff;stroke:#2680c2}'
         '.tests{fill:#effcf6;stroke:#27ab83}.level{fill:#fffbea;stroke:#f0b429}'
         '.edge{stroke:#9aa5b1;stroke-width:1}')
ALLOWED = {
    "svg": {"width", "height", "viewBox", "role", "aria-label"},
    "title": set(),
    "style": set(),
    "rect": {"x", "y", "width", "height", "rx", "class"},
    "text": {"x", "y", "class"},
    "line": {"x1", "y1", "x2", "y2", "class"},
}
# Characters outside the XML 1.0 Char production cannot appear in a well-formed document, escaped or not.
_XML_INVALID = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def escape(text: str) -> str:
    return _xml_escape(_XML_INVALID.sub("\ufffd", text), {'"': "&quot;"})


def check_svg(svg: str, commit: CommitEvidence, tests: TestEvidence, start_level: str = START_LEVEL) -> list[str]:
    """Static-content check (well-formed, only the elements/attributes render_svg emits, the fixed stylesheet),
    then correspondence: the SVG must be the diagram render_svg draws for this evidence."""
    if "<!" in svg or "<?" in svg:
        return ["svg must not contain declarations, comments, CDATA or processing instructions"]
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as e:
        return [f"svg is not well-formed: {e}"]
    errors = []
    if root.tag != NS + "svg":
        errors.append("root element must be svg")
    for el in root.iter():
        name = el.tag[len(NS):] if el.tag.startswith(NS) else el.tag
        if name not in ALLOWED:
            errors.append(f"svg element not allowed: {el.tag}")
            continue
        for attr in el.attrib:
            if attr not in ALLOWED[name]:
                errors.append(f"svg attribute not allowed on {name}: {attr}")
        if name == "style" and (el.text or "") != STYLE:
            errors.append("svg stylesheet differs from the fixed one")
        if name in ("rect", "line") and (el.text or "").strip():
            errors.append(f"svg {name} must be empty")
    if not errors and svg != render_svg(commit, tests, start_level):
        errors.append("svg is not the evidence-chain diagram of this commit and test result")
    return errors


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def _box(x: int, y: int, w: int, label: str, sub: str = "", cls: str = "node", sub2: str = "") -> str:
    sub_el = f'<text x="{x + 8}" y="{y + 29}" class="sub">{escape(sub)}</text>' if sub else ""
    sub2_el = f'<text x="{x + 8}" y="{y + 41}" class="sub">{escape(sub2)}</text>' if sub2 else ""
    h = BOX_H + (10 if sub else 0) + (12 if sub2 else 0)
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" class="{cls}"/>'
            f'<text x="{x + 8}" y="{y + 16}">{escape(label)}</text>{sub_el}{sub2_el}')


def _edge(x1: int, y1: int, x2: int, y2: int) -> str:
    return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" class="edge"/>'


def render_svg(commit: CommitEvidence, tests: TestEvidence, start_level: str = START_LEVEL) -> str:
    files = [_clip(f.path, 26) for f in commit.files[:FILE_LIMIT]]
    if len(commit.files) > FILE_LIMIT:
        files.append(f"… +{len(commit.files) - FILE_LIMIT}개")
    rows = max(len(files), 3, 1)
    height = 60 + rows * (BOX_H + GAP)
    parts = []
    top = 50
    commit_y = top
    source = commit.source
    # only the name is clipped, so the root always shows (VC-QA-058)
    where = f"{_clip(source.name, NAME_CLIP)}{ROOT_SEP}{source.roots[0][:ROOT_SHORT]}" if source else ""
    parts.append(_box(COL_X[0], commit_y, BOX_W, f"commit {commit.short}", _clip(commit.subject, 28), "commit",
                      where))
    for i, name in enumerate(files):
        y = top + i * (BOX_H + GAP)
        parts.append(_edge(COL_X[0] + BOX_W, commit_y + 22, COL_X[1], y + BOX_H // 2))
        parts.append(_box(COL_X[1], y, BOX_W, name))
    tests_y = top
    parts.append(_box(COL_X[2], tests_y, BOX_W, f"tests {tests.status} · {tests.ran}개", tests.classification,
                      "tests"))
    for i in range(len(files)):
        parts.append(_edge(COL_X[1] + BOX_W, top + i * (BOX_H + GAP) + BOX_H // 2, COL_X[2], tests_y + 22))
    asked = make_question(commit, tests, start_level)["level"]
    for i, (level, _, focus) in enumerate(LEVELS):
        y = top + i * (BOX_H + GAP)
        marks = "".join(f" · {name}" for name, at in (("시작", start_level), ("문항", asked)) if level == at)
        parts.append(_edge(COL_X[2] + BOX_W, tests_y + 22, COL_X[3], y + BOX_H // 2))
        parts.append(_box(COL_X[3], y, BOX_W, f"설명 {level}{marks}", _clip(focus, 28), "level"))
    title = f"VC-ERE evidence chain for {commit.short}"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
            f'viewBox="0 0 {WIDTH} {height}" role="img" aria-label="{escape(title)}">'
            f'<title>{escape(title)}</title>'
            f'<style>{STYLE}</style>'
            f'<text x="{COL_X[0]}" y="28">{escape(title)}</text>'
            + "".join(parts) + "</svg>\n")
