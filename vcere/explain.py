"""Korean explanation at three levels; every sentence carries at least one evidence ref.

The levels are depths of understanding for one reader, the person who directs AI-assisted development, each answering
that reader's question (contract v0.6, DTAUQ depth; the original planning text stays UNRESTORED):
L1 what happened and does it work, L2 why and where it changed, L3 the code-level evidence.
L1 is built from constrained facts only (short id, counts, test status) and never quotes evidence text, so it stays
one sentence whatever a commit subject or path contains (contract v0.4, DTAUQ, VC-QA-018). The
subject is quoted in L2.
"""
from __future__ import annotations

from .evidence import STATUS_KO, CommitEvidence, TestEvidence

READER = "AI에게 개발을 맡긴 사람"
LEVELS = (
    ("L1", READER, "무슨 일이 있었고, 작동하는가?"),
    ("L2", READER, "왜, 어디가 바뀌었는가?"),
    ("L3", READER, "코드 수준의 증거는 무엇인가?"),
)
L3_TEST_LIMIT = 20
ROOT_AREA = "(최상위)"   # the area of a file at the top level of the tree


def areas(commit: CommitEvidence) -> list[str]:
    """The changed areas, sorted: the top-level directory of each changed path, ROOT_AREA for a top-level file."""
    return sorted({f.path.split("/", 1)[0] if "/" in f.path else ROOT_AREA for f in commit.files})


def _s(text: str, *refs: str) -> dict:
    return {"text": text, "refs": list(refs)}


def _test_status(tests: TestEvidence) -> str:
    """Suite status (OK/FAILED/NO TESTS RAN) and individual passes are reported separately; a skip is never a pass."""
    others = ", ".join(f"{label} {n}개" for label, n in (("건너뜀", tests.skipped),
                                                         ("예상된 실패", tests.expected_failures)) if n)
    if tests.status == "FAILED":
        bad = [f"실패 {tests.failures}개", f"오류 {tests.errors}개"]
        if tests.unexpected_successes:
            bad.append(f"예상 밖 성공 {tests.unexpected_successes}개")
        head = f"테스트 {tests.ran}개 실행 결과가 FAILED입니다" if tests.ran else "실행된 테스트 없이 FAILED입니다"
        return f"{head}({', '.join(bad)}, 통과 {tests.passed}개{', ' + others if others else ''})"
    if tests.status == "NO TESTS RAN":
        return "실행된 테스트가 없습니다(NO TESTS RAN)"
    if tests.ran == 0:
        return f"실행된 테스트 없이 OK이고 {others}입니다"
    if tests.passed == tests.ran and not others:
        return f"테스트 {tests.ran}개가 모두 통과했습니다"
    return f"테스트 {tests.ran}개 실행 결과는 OK이고 통과 {tests.passed}개{', ' + others if others else ''}입니다"


def _level1(commit: CommitEvidence, tests: TestEvidence) -> list[dict]:
    changed = f"파일 {len(commit.files)}개가 바뀌었고" if commit.files else "바뀐 파일이 없고"
    return [_s(f"커밋 {commit.short}에서 {changed}, {_test_status(tests)}.", commit.ref, tests.ref)]


def _level2(commit: CommitEvidence, tests: TestEvidence) -> list[dict]:
    by_status: dict[str, int] = {}
    for f in commit.files:
        by_status[f.status] = by_status.get(f.status, 0) + 1
    breakdown = ", ".join(f"{STATUS_KO.get(k, k)} {v}개" for k, v in sorted(by_status.items()))
    file_refs = [f.ref for f in commit.files] or [commit.ref]
    changed = areas(commit)
    out = [_s(f"커밋 제목은 '{commit.subject}'입니다.", commit.ref),
           _s(f"파일 {len(commit.files)}개가 바뀌었습니다({breakdown or '변경 없음'}).", commit.ref, *file_refs)]
    if changed:
        out.append(_s(f"바뀐 영역은 {', '.join(changed)}입니다.", *file_refs))
    why = commit.body.splitlines()[0].strip() if commit.body else ""
    out.append(_s(f"커밋 메시지가 밝힌 이유는 '{why}'입니다." if why else "커밋 메시지 본문에 이유가 적혀 있지 않습니다.",
                  commit.ref))
    out.append(_s(f"{_test_status(tests)}.", tests.ref))
    return out


def _level3(commit: CommitEvidence, tests: TestEvidence) -> list[dict]:
    out = []
    for f in commit.files:
        lines = "바이너리" if f.added is None else f"+{f.added} −{f.deleted}줄"
        out.append(_s(f"{f.path}: {STATUS_KO.get(f.status, f.status)}, {lines}.", f.ref, commit.ref))
    for rec in tests.records[:L3_TEST_LIMIT]:
        # an empty id has its own wording; every other sentence starts with "테스트 <id>" (, VC-QA-037)
        name = f"테스트 {rec.test_id}" if rec.test_id else "id가 빈 문자열인 테스트"
        if rec.occurrence is not None and tests.started.count(rec.test_id) > 1:
            name += f"({tests.started[:rec.occurrence + 1].count(rec.test_id)}번째 실행)"
        if rec.kind == "subtest":
            text = f"{name}의 하위 테스트 {rec.params}: {rec.outcome}."
        elif rec.kind == "fixture":   # never empty, never repeated by occurrence (check_results)
            text = f"테스트 준비·정리 단계 {rec.test_id}: {rec.outcome}."
        else:
            text = f"{name}: {rec.outcome}."
        out.append(_s(text, rec.ref, tests.ref))
    if len(tests.records) > L3_TEST_LIMIT:
        out.append(_s(f"나머지 결과 {len(tests.records) - L3_TEST_LIMIT}개는 테스트 결과 파일에 있습니다.", tests.ref))
    out.append(_s(f"테스트 증거의 분류는 {tests.classification}입니다.", tests.ref))
    return out


def explain(commit: CommitEvidence, tests: TestEvidence) -> list[dict]:
    builders = (_level1, _level2, _level3)
    return [{"level": level, "audience": audience, "focus": focus, "sentences": build(commit, tests)}
            for (level, audience, focus), build in zip(LEVELS, builders)]
