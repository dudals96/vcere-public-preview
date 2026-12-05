"""Knowledge Capsule (schema capsule-3): build, check, render as Markdown, write JSON + Markdown + SVG.

capsule-3 (contract v0.7, DTAUQ capsule-3-all) adds `commit.source`, the name and root commits of
the repository the commit was read from; every v0.7 capsule has it, own or foreign. capsule-2 (contract v0.6, DTAUQ) added the commit's top-level entries and the adaptation's start level. capsule-1 and capsule-2
capsules written by vcere 0.5.x and 0.6.x stay as history and are not checked by this version; render_markdown still
renders a capsule-2 capsule exactly as 0.6.3 did.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict

from . import __version__
from .evidence import (SHA_RE, STATUS_KO, TEST_COUNTS, CommitEvidence, FileChange, SourceIdentity, TestEvidence,
                       TestRecord, check_results, escape_text, is_count, is_text)
from .explain import LEVELS, explain
from .output import bad_file_name, write_files
from .quiz import LABELS, LEVEL_NAMES, START_LEVEL, adapt, make_question, recommend
from .svg import ROOT_SHORT, check_svg, render_svg

SCHEMA = "capsule-3"
CONTRACT = "v0.7 (public preview)"
COMMIT_KEYS = ("sha", "short", "subject", "body", "author", "date", "files", "top_level", "source")
SOURCE_KEYS = ("name", "roots", "shallow")
PROVENANCE = {"level_definitions": "release-defined", "adaptive_rule": "release-defined"}
ADAPTATION_KEYS = ("response", "correct", "recommended_level", "status", "start_level")
TESTS_KEYS = ("source", "classification", "runner", "python", "status", "started", "records") + TEST_COUNTS
_HANGUL = re.compile("[가-힣]")


def build_capsule(commit: CommitEvidence, tests: TestEvidence, answer: str | None = None,
                  level: str = START_LEVEL) -> dict:
    """The capsule as JSON-native data, so the object that is checked is exactly the one that is written.

    level is the reader's start level; the question is asked there and the recommendation starts from it."""
    question = make_question(commit, tests, level)
    return json.loads(json.dumps({
        "schema": SCHEMA,
        "generator": f"vcere {__version__}",
        "contract": CONTRACT,
        "commit": asdict(commit),
        "tests": asdict(tests),
        "levels": explain(commit, tests),
        "quiz": question,
        "adaptation": adapt(question, answer, level),
        "provenance": {**PROVENANCE, "test_evidence": tests.classification},
    }))


def _keys(obj, keys: tuple[str, ...], where: str, errors: list[str]) -> bool:
    if not isinstance(obj, dict):
        errors.append(f"{where} must be an object")
        return False
    if set(obj) != set(keys):
        errors.append(f"{where} keys must be {', '.join(sorted(keys))}")
        return False
    return True


def _str(value, where: str, errors: list[str], empty_ok: bool = False) -> bool:
    if not isinstance(value, str) or (not empty_ok and not value) or "\x00" in value:
        errors.append(f"{where} must be a {'' if empty_ok else 'non-empty '}string without NUL")
        return False
    return True


def _check_source(s, errors: list[str]) -> None:
    """Shape of commit.source (contract v0.7, DTAUQ name-root); the repository is never opened."""
    if not _keys(s, SOURCE_KEYS, "commit.source", errors):
        return
    if not is_text(s["name"]) or bad_file_name(s["name"]):
        errors.append("commit.source.name must be a directory name in escaped form, not empty or starting with a dot")
    roots = s["roots"]
    if not isinstance(roots, list) or not roots or not all(isinstance(r, str) and SHA_RE.fullmatch(r) for r in roots) \
            or roots != sorted(set(roots)):
        errors.append("commit.source.roots must be a non-empty sorted list of distinct full object ids")
    if not isinstance(s["shallow"], bool):
        errors.append("commit.source.shallow must be true or false")


def _check_commit(c, errors: list[str]) -> set[str]:
    if not _keys(c, COMMIT_KEYS, "commit", errors):
        return set()
    _check_source(c["source"], errors)
    if not isinstance(c["sha"], str) or not SHA_RE.fullmatch(c["sha"]):
        errors.append("commit.sha must be a full hexadecimal object id")
        return set()
    if not isinstance(c["short"], str) or len(c["short"]) < 4 or not c["sha"].startswith(c["short"]):
        errors.append("commit.short must be a prefix of commit.sha")
    for key in ("subject", "author", "date"):
        _str(c[key], f"commit.{key}", errors)
    _str(c["body"], "commit.body", errors, empty_ok=True)
    refs = {f"commit:{c['sha']}"}
    if not isinstance(c["files"], list):
        errors.append("commit.files must be a list")
        return refs
    for i, f in enumerate(c["files"]):
        if not _keys(f, ("path", "status", "added", "deleted"), f"commit.files[{i}]", errors):
            continue
        if _str(f["path"], f"commit.files[{i}].path", errors):
            if f"file:{f['path']}" in refs:
                errors.append(f"commit.files[{i}]: duplicate path")
            refs.add(f"file:{f['path']}")
        if not isinstance(f["status"], str) or f["status"] not in STATUS_KO:
            errors.append(f"commit.files[{i}].status must be one of {', '.join(STATUS_KO)}")
        binary = f["added"] is None and f["deleted"] is None
        if not binary and not (is_count(f["added"]) and is_count(f["deleted"])):
            errors.append(f"commit.files[{i}]: added/deleted must both be counts or both be null")
    # collect_commit sorts by path; L3 and the explanation read that order (VC-QA-053, DTAUQ reject)
    paths = [f.get("path") for f in c["files"] if isinstance(f, dict)]
    if all(isinstance(p, str) for p in paths) and paths != sorted(paths):
        errors.append("commit.files must be sorted by path")
    top = c["top_level"]
    if not isinstance(top, list) or not all(isinstance(e, str) and e and "/" not in e and "\x00" not in e
                                            for e in top) or top != sorted(set(top)):
        errors.append("commit.top_level must be the sorted, distinct names of top-level tree entries")
    else:   # a file the commit adds, modifies or retypes is in its tree
        for i, f in enumerate(c["files"]):
            if isinstance(f, dict) and isinstance(f.get("path"), str) and f.get("status") in ("A", "M", "T") \
                    and f["path"].split("/", 1)[0] not in top:
                errors.append(f"commit.files[{i}]: its top-level entry is missing from commit.top_level")
    return refs


def _check_tests(t, errors: list[str]) -> set[str]:
    if not _keys(t, TESTS_KEYS, "tests", errors):
        return set()
    for key in ("source", "runner", "python"):
        if not is_text(t[key]) or not t[key]:
            errors.append(f"tests.{key} must be a non-empty string in escaped form")
    refs = {f"tests:{t['source']}"} if is_text(t["source"]) else set()
    if t["classification"] not in ("real", "fixture"):
        errors.append("tests.classification must be real or fixture")
    problems = check_results(t, "tests")
    errors.extend(problems)
    if not problems:
        refs |= {f"test:{test_id}" for test_id in t["started"]} | {f"test:{r['test_id']}" for r in t["records"]}
    return refs


def _check_sentence(s, where: str, known: set[str], errors: list[str]) -> None:
    if not _keys(s, ("text", "refs"), where, errors):
        return
    if not _str(s["text"], f"{where}.text", errors) or not _HANGUL.search(s["text"]):
        errors.append(f"{where}: text must be Korean")
    refs = s["refs"]
    if not isinstance(refs, list) or not refs:
        errors.append(f"{where}: text and at least one evidence ref required")
        return
    for r in refs:
        if not isinstance(r, str) or r not in known:
            errors.append(f"{where}: unknown evidence ref {r!r}")


def _check_levels(levels, known: set[str], errors: list[str]) -> None:
    if not isinstance(levels, list) or [lv.get("level") if isinstance(lv, dict) else None for lv in levels] != \
            [level for level, _, _ in LEVELS]:
        errors.append("levels must be L1, L2, L3 in order")
        return
    for lv, (level, audience, focus) in zip(levels, LEVELS):
        if not _keys(lv, ("level", "audience", "focus", "sentences"), level, errors):
            continue
        if (lv["audience"], lv["focus"]) != (audience, focus):
            errors.append(f"{level}: audience/focus must be {audience}/{focus}")
        sentences = lv["sentences"]
        if not isinstance(sentences, list) or not sentences:
            errors.append(f"{level} must have at least one sentence")
            continue
        if level == "L1":
            text = sentences[0].get("text") if isinstance(sentences[0], dict) else None
            if len(sentences) != 1 or not isinstance(text, str) or not text.endswith(".") \
                    or any(text.count(mark) for mark in ("\n", "?", "!", "'", '"')) or text.count(".") != 1:
                errors.append("L1 must be exactly one sentence")
        for i, s in enumerate(sentences):
            _check_sentence(s, f"{level} sentence {i}", known, errors)


def _check_quiz(capsule: dict, known: set[str], errors: list[str]) -> None:
    """Shape of the question and the adaptive rule; the question itself is regenerated in check_capsule."""
    q, a = capsule["quiz"], capsule["adaptation"]
    if not _keys(a, ADAPTATION_KEYS, "adaptation", errors):
        return
    start = a["start_level"]
    if not isinstance(start, str) or start not in LEVEL_NAMES:
        errors.append(f"adaptation.start_level must be one of {', '.join(LEVEL_NAMES)}")
        return
    if not _keys(q, ("level", "text", "choices", "answer", "refs"), "quiz", errors):
        return
    if q["level"] not in (start, "L1"):
        errors.append(f"quiz.level must be the start level {start} or the L1 fallback")
    if not _str(q["text"], "quiz.text", errors) or not _HANGUL.search(q["text"]):
        errors.append("quiz.text must be Korean")
    choices = q["choices"]
    if (not isinstance(choices, list) or not 2 <= len(choices) <= len(LABELS)
            or not all(isinstance(ch, dict) and set(ch) == {"id", "text"} and isinstance(ch["text"], str)
                       for ch in choices)
            or [ch["id"] for ch in choices] != list(LABELS[:len(choices)])
            or len({ch["text"] for ch in choices}) != len(choices)):
        errors.append(f"quiz.choices must be two to {len(LABELS)} distinct {{id, text}} choices labelled in order")
        return
    by_id = {ch["id"]: ch["text"] for ch in choices}
    if not isinstance(q["answer"], str) or q["answer"] not in by_id:
        errors.append("quiz answer must be one of its choices")
    if not isinstance(q["refs"], list) or not q["refs"] or any(not isinstance(r, str) or r not in known
                                                               for r in q["refs"]):
        errors.append("quiz.refs must be known evidence refs")
    if a["status"] == "unanswered":
        expected = {"response": None, "correct": None, "recommended_level": start, "status": "unanswered",
                    "start_level": start}
    elif a["status"] == "answered" and isinstance(a["response"], str) and a["response"] in by_id:
        correct = a["response"] == q["answer"]
        expected = {"response": a["response"], "correct": correct, "recommended_level": recommend(start, correct),
                    "status": "answered", "start_level": start}
    else:
        expected = None
    if a != expected:
        errors.append("adaptation does not follow the rule: correct -> one level above the start, wrong -> one "
                      "below, unanswered -> the start (L1 and L3 are the ends)")


def evidence_from_capsule(capsule: dict) -> tuple[CommitEvidence, TestEvidence]:
    """The evidence records a checked capsule was built from; a history capsule without commit.source gives None."""
    c, t = capsule["commit"], capsule["tests"]
    s = c.get("source")
    commit = CommitEvidence(**{**c, "files": tuple(FileChange(**f) for f in c["files"]),
                               "top_level": tuple(c["top_level"]),
                               "source": None if s is None else SourceIdentity(**{**s, "roots": tuple(s["roots"])})})
    tests = TestEvidence(**{**t, "started": tuple(t["started"]),
                            "records": tuple(TestRecord(**r) for r in t["records"])})
    return commit, tests


def check_capsule(capsule) -> list[str]:
    """Stdlib contract check; returns the list of violations (empty = valid). Never raises on malformed input.

    After the shape checks, the explanation and the question are generated again from the capsule's own evidence
    and must be identical: the text is the deterministic template, not merely Korean text with refs (VC-QA-018).
    """
    errors: list[str] = []
    try:
        _check(capsule, errors)
        if not errors:
            commit, tests = evidence_from_capsule(capsule)
            if capsule["levels"] != json.loads(json.dumps(explain(commit, tests))):
                errors.append("levels differ from the explanation generated from the capsule evidence")
            level = capsule["adaptation"]["start_level"]
            if capsule["quiz"] != json.loads(json.dumps(make_question(commit, tests, level))):
                errors.append("quiz differs from the question generated from the capsule evidence")
    except (TypeError, AttributeError, KeyError, IndexError, ValueError, RecursionError) as e:
        errors.append(f"malformed capsule: {type(e).__name__}")   # a shape the checks above did not foresee
    return errors


def _check(capsule, errors: list[str]) -> None:
    if not _keys(capsule, ("schema", "generator", "contract", "commit", "tests", "levels", "quiz", "adaptation",
                           "provenance"), "capsule", errors):
        return
    if capsule["schema"] != SCHEMA:
        errors.append(f"schema must be {SCHEMA}")
    if capsule["contract"] != CONTRACT:
        errors.append(f"contract must be {CONTRACT}")
    _str(capsule["generator"], "generator", errors)
    known = _check_commit(capsule["commit"], errors) | _check_tests(capsule["tests"], errors)
    _check_levels(capsule["levels"], known, errors)
    _check_quiz(capsule, known, errors)
    tests = capsule["tests"] if isinstance(capsule["tests"], dict) else {}
    if capsule["provenance"] != {**PROVENANCE, "test_evidence": tests.get("classification")}:
        errors.append("provenance must match the contract and tests.classification")
    try:   # a checked capsule can always be written as UTF-8 (VC-QA-031)
        json.dumps(capsule, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        errors.append("capsule text must encode as UTF-8 (no lone surrogates)")


# Markdown output: untrusted evidence text is neutralised for both Markdown and inline HTML.
_MD_SPECIAL = re.compile(r"([\\`*_\[\]!|~])")
# spaces a renderer drops (start, end) or HTML collapses (runs); a single space between other characters is kept
_MD_SPACES = re.compile(r"^ +| +$| {2,}")


def _md(text) -> str:
    # escape_text is one-to-one, so distinct strings never display alike (VC-QA-052, DTAUQ escape);
    # the spaces a renderer would drop or collapse are shown as \x20, which unescape_text still decodes, so the
    # rendered text stays one-to-one (DTAUQ edge-runs, space-only)
    text = _MD_SPACES.sub(lambda m: "\\x20" * len(m.group()), escape_text(str(text)))
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return _MD_SPECIAL.sub(r"\\\1", text)


# a heading or list marker at the start of a block; the renderer would consume it (VC-QA-055)
_MD_BLOCK = re.compile(r"^(?=[#+-])|^\d{1,9}(?=[.)])")


def _md_block(text) -> str:
    # _md for text that starts a Markdown block (a sentence's list item, the question): the marker gets a backslash,
    # which the renderer removes, so the rendered text is still _md's (DTAUQ lead-block)
    return _MD_BLOCK.sub(lambda m: m.group() + "\\", _md(text), count=1)


def render_markdown(capsule: dict, svg_name: str) -> str:
    c, t, a = capsule["commit"], capsule["tests"], capsule["adaptation"]
    counts = " · ".join(f"{k} {t[k]}" for k in TEST_COUNTS)
    out = [f"# Knowledge Capsule — {_md(c['short'])}", "",
           f"- 커밋: {_md(c['sha'])} · {_md(c['subject'])} · {_md(c['author'])} · {_md(c['date'])}"]
    if "source" in c:   # capsule-3; a capsule-2 capsule renders as it did in 0.6.3
        s = c["source"]
        out.append(f"- 저장소: {_md(s['name'])} · 루트 {_md(s['roots'][0][:ROOT_SHORT])}"
                   + (f" 외 {len(s['roots']) - 1}개" if len(s["roots"]) > 1 else "")
                   + (" · 얕은 clone 경계" if s["shallow"] else ""))
    out += [f"- 테스트 증거: {_md(t['source'])} ({_md(t['classification'])}) · {_md(t['status'])} · "
           f"{counts}",
           f"- 실행: {_md(t['runner'])} · Python {_md(t['python'])}",
           f"- 생성: {_md(capsule['generator'])} · 계약 {_md(capsule['contract'])}",
           f"- 시작 수준: {_md(a['start_level'])} · 문항 수준: {_md(capsule['quiz']['level'])}", "",
           f"![증거 사슬]({_md(svg_name)})", ""]
    for lv in capsule["levels"]:
        out += [f"## {_md(lv['level'])} · {_md(lv['audience'])} · {_md(lv['focus'])}", ""]
        out += [f"- {_md_block(s['text'])} <sub>{_md(', '.join(s['refs']))}</sub>" for s in lv["sentences"]]
        out.append("")
    q = capsule["quiz"]
    out += [f"## 이해도 확인 (1문항 · {_md(q['level'])})", "", _md_block(q["text"]), ""]
    out += [f"- {_md(ch['id'])}. {_md(ch['text'])}" for ch in q["choices"]]
    answered = "응답 없음" if a["response"] is None else f"응답 {_md(a['response'])} · {'정답' if a['correct'] else '오답'}"
    out += ["", f"시작 수준 {_md(a['start_level'])} · {answered} → "
                f"다음 권장 수준 **{_md(a['recommended_level'])}**", "",
            "## 출처 상태", ""]
    # sorted like the JSON file, so rendering the saved JSON reproduces this Markdown (VC-QA-026)
    out += [f"- {_md(k)}: {_md(v)}" for k, v in sorted(capsule["provenance"].items())]
    return "\n".join(out) + "\n"


def write_capsule(capsule: dict, out_dir: str, root: str, root_fd: int | None = None) -> dict:
    """Write <sha>.json, <sha>.md and <sha>.svg inside root; refuses a capsule that fails its check.

    The SVG is rendered here from the checked capsule's own evidence, so it always corresponds to it (VC-QA-020).
    """
    errors = check_capsule(capsule)
    if errors:
        raise ValueError("capsule check failed: " + "; ".join(errors))
    commit, tests = evidence_from_capsule(capsule)
    level = capsule["adaptation"]["start_level"]
    svg = render_svg(commit, tests, level)
    errors = check_svg(svg, commit, tests, level)
    if errors:
        raise ValueError("svg check failed: " + "; ".join(errors))
    sha = capsule["commit"]["sha"]
    names = {ext: f"{sha}.{ext}" for ext in ("json", "md", "svg")}
    paths = write_files(root, out_dir, {
        names["json"]: json.dumps(capsule, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        names["md"]: render_markdown(capsule, names["svg"]),
        names["svg"]: svg,
    }, root_fd=root_fd)
    return {ext: paths[name] for ext, name in names.items()}


def make_capsule_files(commit: CommitEvidence, tests: TestEvidence, out_dir: str, answer: str | None = None, *,
                       root: str, root_fd: int | None = None, level: str = START_LEVEL) -> dict:
    return write_capsule(build_capsule(commit, tests, answer, level), out_dir, root, root_fd)
