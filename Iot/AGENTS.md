# Iot/ 지침

적용 범위: `Iot/` 전체. 작업 전 대상 폴더의 `AGENTS.md`(예: `firmware/AGENTS.md`, `docs/experiments/AGENTS.md`, `docs/devices/AGENTS.md`)를 읽는다.

- 분석은 `make`(tools/)로 실행하고 결과와 근거를 기록한다. 측정값을 지어내지 않는다.
- 개인 식별·추적, 통신 내용 수집을 하지 않는다. 대상은 연구실 소유 안경·기준 송신원이다.
- MAC/BD_ADDR, 페이로드, SSID, 기기 이름 원문을 출력·저장하지 않는다. 주소는 실험 키 HMAC 토큰으로만 다룬다.
- 실험 키(`~/.config/aiglass/keys/`)와 실측 원본(`data/raw/<EXP>/` 의 jsonl·csv)은 git 에 올리지 않는다(`.gitignore`). 커밋 전에 `make privacy-check` — 설정에 없는 기기 토큰(제3자)이 든 결과·문서는 올리지 않는다.
- 폴더별 규칙: `data/AGENTS.md`, `docs/knowledge/AGENTS.md`, `docs/experiments/AGENTS.md`, `docs/devices/AGENTS.md`, `docs/templates/AGENTS.md`, `results/AGENTS.md`, `reports/AGENTS.md`, `tools/AGENTS.md`, `firmware/AGENTS.md`.
- 실험 수치는 코드에 박지 않고 `docs/experiments/<EXP>/config.json` 에서 읽는다.
- `tools/` 는 표준 라이브러리만 쓴다. 외부 패키지를 추가하려면 먼저 합의한다.
- 이 폴더는 실험실 저장소에서 `make export-iot` 로 내보낸다. 관리하는 경로(README.md)를 여기서 고치면 다음 내보내기 때 덮인다.
