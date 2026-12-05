# Knowledge Capsule — 24dddef

- 커밋: 24dddef69a608d959cb8b3cf26ce96547965beda · Ignore blank notes and trim whitespace · VC-ERE Demo · 2026-01-01T00:00:00Z
- 저장소: demo-notes · 루트 6ce837d
- 테스트 증거: demo-notes:results/unittest.json (real) · OK · ran 3 · passed 3 · subtests_passed 0 · failures 0 · errors 0 · skipped 0 · expected_failures 0 · unexpected_successes 0
- 실행: vcere 0.7.2 · Python 3.14.6
- 생성: vcere 0.7.2 · 계약 v0.7 (public preview)
- 시작 수준: L2 · 문항 수준: L1

![증거 사슬](evidence.svg)

## L1 · AI에게 개발을 맡긴 사람 · 무슨 일이 있었고, 작동하는가?

- 커밋 24dddef에서 파일 3개가 바뀌었고, 테스트 3개가 모두 통과했습니다. <sub>commit:24dddef69a608d959cb8b3cf26ce96547965beda, tests:demo-notes:results/unittest.json</sub>

## L2 · AI에게 개발을 맡긴 사람 · 왜, 어디가 바뀌었는가?

- 커밋 제목은 'Ignore blank notes and trim whitespace'입니다. <sub>commit:24dddef69a608d959cb8b3cf26ce96547965beda</sub>
- 파일 3개가 바뀌었습니다(추가 2개, 수정 1개). <sub>commit:24dddef69a608d959cb8b3cf26ce96547965beda, file:notes.py, file:tests/\_\_init\_\_.py, file:tests/test\_notes.py</sub>
- 바뀐 영역은 (최상위), tests입니다. <sub>file:notes.py, file:tests/\_\_init\_\_.py, file:tests/test\_notes.py</sub>
- 커밋 메시지가 밝힌 이유는 'Pasted note lists include separators and trailing spaces. Normalize them before counting.'입니다. <sub>commit:24dddef69a608d959cb8b3cf26ce96547965beda</sub>
- 테스트 3개가 모두 통과했습니다. <sub>tests:demo-notes:results/unittest.json</sub>

## L3 · AI에게 개발을 맡긴 사람 · 코드 수준의 증거는 무엇인가?

- notes.py: 수정, +2 −1줄. <sub>file:notes.py, commit:24dddef69a608d959cb8b3cf26ce96547965beda</sub>
- tests/\_\_init\_\_.py: 추가, +0 −0줄. <sub>file:tests/\_\_init\_\_.py, commit:24dddef69a608d959cb8b3cf26ce96547965beda</sub>
- tests/test\_notes.py: 추가, +12 −0줄. <sub>file:tests/test\_notes.py, commit:24dddef69a608d959cb8b3cf26ce96547965beda</sub>
- 테스트 tests.test\_notes.NoteCounts.test\_blank\_lines\_are\_ignored: ok. <sub>test:tests.test\_notes.NoteCounts.test\_blank\_lines\_are\_ignored, tests:demo-notes:results/unittest.json</sub>
- 테스트 tests.test\_notes.NoteCounts.test\_case\_insensitivity: ok. <sub>test:tests.test\_notes.NoteCounts.test\_case\_insensitivity, tests:demo-notes:results/unittest.json</sub>
- 테스트 tests.test\_notes.NoteCounts.test\_distinct\_notes: ok. <sub>test:tests.test\_notes.NoteCounts.test\_distinct\_notes, tests:demo-notes:results/unittest.json</sub>
- 테스트 증거의 분류는 real입니다. <sub>tests:demo-notes:results/unittest.json</sub>

## 이해도 확인 (1문항 · L1)

커밋 24dddef의 테스트 결과는 무엇입니까?

- A. OK
- B. FAILED
- C. NO TESTS RAN

시작 수준 L2 · 응답 없음 → 다음 권장 수준 **L2**

## 출처 상태

- adaptive\_rule: release-defined
- level\_definitions: release-defined
- test\_evidence: real
