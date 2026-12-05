"""One adaptive comprehension question (contract v0.6; the original rule is UNRESTORED).

The question checks the content of the level the reader starts at (DTAUQ level-fact):
L1 the test result, L2 a changed area among unchanged top-level entries, L3 the change kind of the first changed file.
A question that its evidence cannot build falls back to the L1 question, and its `level` says so.

No learner state (DTAUQ stateless): the start level is an option, and the recommendation is one level
above the start after a correct answer, one below after a wrong one (L1 and L3 are the ends), the start when unanswered.
"""
from __future__ import annotations

from .evidence import STATUS_KO, STATUSES, CommitEvidence, TestEvidence
from .explain import ROOT_AREA, areas

LEVEL_NAMES = ("L1", "L2", "L3")
START_LEVEL = "L2"
LABELS = "ABCD"
DISTRACTORS = 2


def _question(level: str, text: str, values: list[str], answer: str, refs: list[str]) -> dict:
    choices = [{"id": LABELS[i], "text": v} for i, v in enumerate(values)]
    return {"level": level, "text": text, "choices": choices, "answer": LABELS[values.index(answer)], "refs": refs}


def _level1(commit: CommitEvidence, tests: TestEvidence) -> dict:
    return _question("L1", f"커밋 {commit.short}의 테스트 결과는 무엇입니까?", list(STATUSES), tests.status,
                     [tests.ref])


def _level2(commit: CommitEvidence) -> dict | None:
    changed = areas(commit)
    if not changed:
        return None
    answer = changed[0]
    unchanged = [e for e in commit.top_level
                 if e != answer and not any(f.path == e or f.path.startswith(e + "/") for f in commit.files)]
    if not unchanged:
        return None
    files = [f.ref for f in commit.files if (f.path.split("/", 1)[0] if "/" in f.path else ROOT_AREA) == answer]
    return _question("L2", f"다음 중 커밋 {commit.short}에서 바뀐 영역은 무엇입니까?",
                     sorted([answer, *unchanged[:DISTRACTORS]]), answer, [commit.ref, *files])


def _level3(commit: CommitEvidence) -> dict | None:
    if not commit.files:
        return None
    first = commit.files[0]   # files are sorted by path
    return _question("L3", f"파일 {first.path}는 커밋 {commit.short}에서 어떻게 바뀌었습니까?",
                     list(STATUS_KO.values()), STATUS_KO[first.status], [first.ref, commit.ref])


def make_question(commit: CommitEvidence, tests: TestEvidence, level: str = START_LEVEL) -> dict:
    if level not in LEVEL_NAMES:
        raise ValueError(f"level must be one of {', '.join(LEVEL_NAMES)}")
    build = {"L2": _level2, "L3": _level3}.get(level)
    return (build(commit) if build else None) or _level1(commit, tests)


def recommend(start_level: str, correct: bool | None) -> str:
    i = LEVEL_NAMES.index(start_level)
    if correct is None:
        return start_level
    return LEVEL_NAMES[min(i + 1, len(LEVEL_NAMES) - 1)] if correct else LEVEL_NAMES[max(i - 1, 0)]


def adapt(question: dict, response: str | None, start_level: str = START_LEVEL) -> dict:
    if start_level not in LEVEL_NAMES:
        raise ValueError(f"level must be one of {', '.join(LEVEL_NAMES)}")
    if response is None:
        return {"response": None, "correct": None, "recommended_level": start_level, "status": "unanswered",
                "start_level": start_level}
    response = response.strip().upper()
    if response not in {c["id"] for c in question["choices"]}:
        raise ValueError(f"answer must be one of {', '.join(c['id'] for c in question['choices'])}")
    correct = response == question["answer"]
    return {"response": response, "correct": correct, "recommended_level": recommend(start_level, correct),
            "status": "answered", "start_level": start_level}
