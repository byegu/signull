# results/

`make metrics EXP=<ID> [SUBSET=<이름>]` 와 `make plot` 결과가 실험별로 저장된다. 작업 규칙: `AGENTS.md`.

```
results/<EXP>/
├── runs/<UTC시각>[__<SUBSET>]/   실행마다 새 폴더 (덮어쓰지 않음, git 제외)
├── latest/                       전체 데이터 최신 실행의 복사본
└── latest__<SUBSET>/             부분집합 최신 실행의 복사본
    ├── metrics.json                 요약·지표 정의·데이터 상태·subset (합성이면 notice 포함)
    ├── run_manifest.json            실험 ID·실행 명령·시각·환경·설정/입력 SHA-256
    ├── detection_metrics.csv        관측 방식 × 그룹별 TP/FP/TN/FN, 정밀도, 재현율, F1, 오탐률, 95% CI
    ├── latency.csv                  탐지 지연 요약(초)
    ├── classification_metrics.csv   기종별 정밀도·재현율·F1 (conditional / end_to_end)
    ├── confusion_*.csv              혼동행렬
    ├── predictions.csv              시행별 예측 (오류 분석용)
    ├── detection_summary.svg        관측 방식별 탐지 지표
    └── plots/<METRIC>__by_<BY>.svg/.csv   make plot 결과 (실행 폴더에도 같은 파일)
```

`EXP-0000-example` 결과는 **합성 데이터**로 계산 흐름만 보여 준다. 성능 근거로 인용하지 않는다.
