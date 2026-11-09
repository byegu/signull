# knowledge/ 지침

적용 범위: `knowledge/` 아래 문서. 전체 규칙은 루트 `AGENTS.md`.

- 문장마다 근거 종류를 구분한다: **출처**(링크·서지), **관찰**(실험 ID 표기, 예: `EXP-001`), **추정/미확인**.
- 특정 제품의 신호 특징(Company ID, UUID, OUI 등)은 출처나 실험 근거 없이 적지 않는다. 모르면 "미확인".
- 서지 정보는 원문으로 확인한 뒤 `[확인 YYYY-MM-DD]` 를 붙인다. 기억에 의존해 쓴 항목은 확인 전까지 그대로 표시한다.
- 논문 요약은 `papers/_TEMPLATE.md` 형식으로 `papers/<저자-연도-키워드>.md` 에 쓴다. PDF 원문은 저장소에 넣지 않는다.
- 새 용어는 `glossary.md`, 링크는 `references.md` 에 추가한다. 지표 정의를 바꾸면 `tools/aiglass/evaluate.py` 의 `DEFINITIONS` 와 맞춘다.
- 추적·재식별 기법 자료는 위험 이해와 데이터 설계 목적으로만 정리하고, 실행 절차를 옮겨 적지 않는다.
