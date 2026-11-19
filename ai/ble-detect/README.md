# ai/ble-detect — BLE AI 안경 탐지 비교 파이프라인 (공통 기반)

Jira **S15P31B104-213**. 같은 데이터·분할·특징·평가로 네 탐지 모델(rule, LightGBM, GRU, TCN)을 비교하기 위한 공통 코드.
계약: [`docs/CONTRACT.md`](docs/CONTRACT.md) · 데이터 현황·한계: [`docs/DATA_REPORT.md`](docs/DATA_REPORT.md) · 비교 결과: [`docs/RESULTS.md`](docs/RESULTS.md).
1세션 보정(방마다 1회 측정으로 학습, S15P31B104-236): [`docs/ONE_SESSION.md`](docs/ONE_SESSION.md).

> 원본(`~/aiglass/data/raw`)은 읽기 전용. 생성물 `data/`·`runs/` 에는 제3자 기기 토큰이 들어 있어 **gitignore** 이며 커밋하지 않는다.
> 보고·문서에는 집계만 적는다. 탐지 대상은 연구실 소유 GLASSES-X01ULTRA 1대뿐이다.

## 환경

```bash
cd ai/ble-detect
~/.local/bin/uv venv .venv --python 3.10
~/.local/bin/uv pip install --python .venv/bin/python -r requirements.txt   # 정확한 버전 고정, torch CPU 휠
~/.local/bin/uv pip install --python .venv/bin/python -e . --no-deps
```

전체 freeze 는 `requirements.lock.txt`. (`make venv` 동일)

## 실행 순서

```bash
PY=.venv/bin/python
$PY -m bledetect ingest                 # 원본 JSONL 58개 → data/obs/**.parquet + data/labels/*.parquet (약 90 s, 6 프로세스)
$PY -m bledetect validate               # 스키마·정답 표·누설 검사 → data/validate_report.json
$PY -m bledetect split                  # data/splits/default.json + lodo_*(6) + loeo_*(4)
$PY -m bledetect featurize --split default   # data/windows/default/{train,val,test} (약 3.5 분)
for m in rule rule_noname lgbm gru tcn; do                 # 학습(잠금 runs/.train.lock) → test·val 평가
  $PY -m bledetect train --model $m && $PY -m bledetect evaluate --model $m && $PY -m bledetect evaluate --model $m --subset val
done
$PY -m bledetect compare --models rule_noname,lgbm,gru,tcn,rule   # runs/compare/<stamp>/compare.md (VAL 임계값 → TEST, 예산별)
$PY -m bledetect replay --models rule_noname,lgbm,gru,tcn --session EXP-020-wknn-map/20261109T014415Z --speed 1
# 폴드: featurize/train/evaluate/compare 에 --split lodo_2026-11-13 (scripts/run_fold.sh 참고, LATEST_<split> 로 구분)
tail -n +1 -F ~/aiglass/data/raw/<EXP>/live/<최신>.jsonl | $PY -m bledetect live --source stdin --models rule
$PY -m pytest tests                     # 공통 테스트(합성 데이터, 임시 디렉터리)
```

합성 데이터(인터페이스 확인 전용, `data_status=synthetic`)는 실측과 다른 디렉터리에서:
`$PY -m bledetect synth --out data_synth/raw && $PY -m bledetect ingest --data-dir data_synth --raw-root data_synth/raw --sessions SYN-001-synthetic`.
실측과 합성은 섞이지 않는다(ingest·split·compare 가 거부).

## 재현성

- **데이터 버전**: `data/splits/<name>.json` 의 `data_version` = sha256(어댑터 버전 + 세션별 원본 SHA-256). 원본·어댑터가 바뀌면 `load_split` 이 실행을 거부한다. 창 캐시·학습 기록도 같은 값을 들고 다닌다.
- **seed**: 분할 `split.seed=20261114`, TRAIN 표본 `sampling.seed=20261114`(세션별로 crc32 를 더함), 부트스트랩 `evaluate.bootstrap_seed=7`. 모델 seed 는 각 모델 설정·fit 보고에 남긴다.
- **환경**: run manifest(`runs/<model>/<stamp>/run_manifest.json`)에 Python·torch 버전, CPU 수, RAM, GPU 유무, 스레드 상한, 배치 크기, 최대 RSS 를 기록한다.
- 기준 장비(2026-11-14): 20 스레드, RAM 15 GB, RTX 4050 Laptop 6 GB(현재 torch CPU 휠이라 미사용), Python 3.10.21.

## 구조

```
bledetect/
  adapter.py    원본 → 정규 관측·정답 표(스트리밍, 프로세스 풀)
  schema.py     관측 스키마, 클래스, 특징 금지 목록
  split.py      세션 단위 분할·폴드, 해시 확인
  features.py   공통 특징기(오프라인·replay·live 단일 경로)
  windows.py    WindowSet 생성·저장·로드
  interface.py  Detector / WindowBatch / WindowSet / Prediction
  alert.py      k-of-n 경보 후처리
  evaluate.py   공통 평가, runner.py train/evaluate, compare.py 비교표
  stream.py     replay/live(모델별 제한 큐), resources.py 학습 잠금·스레드
  synth.py      합성 JSONL, validate.py 검사
  models/       REGISTRY, _dummy, (rule|lgbm|gru|tcn 은 담당자 구현 자리)
configs/base.yaml, configs/resources.yaml, configs/models/*.yaml
tests/common/   공통 테스트, tests/models/<name>/ 담당자 테스트 자리
```
