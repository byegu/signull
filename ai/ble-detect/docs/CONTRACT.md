# BLE AI 안경 탐지 비교 — 공통 계약 (고정)

- Jira: **S15P31B104-213** / 브랜치(예정): `feature/S15P31B104-213-ble-detect-compare` (이 문서 작성 시점에 git 조작 없음)
- 계약 버전: adapter `adapter-1.0.0`, featurizer `featurizer-1.0.0`, 패키지 `bledetect 0.1.0`
- 이 문서의 계약은 네 모델(rule, lgbm, gru, tcn) 담당자가 같은 조건에서 비교하기 위한 고정 규칙이다. 바꾸려면 공통 담당과 합의하고 버전을 올린다.

## 0. 확정 결정 (사용자 확정 2026-11-14, 오케스트레이터 전달)

1. 주변 기기 토큰은 **익명 OTHER 표본**으로만 쓴다. 토큰이 든 산출물은 gitignore 된 `data/`·`runs/` 에만 둔다. 보고·문서에는 집계만 적는다(토큰 값 금지).
2. 정답 = **세션 안에서 `x01` 이름 패턴으로 귀속된 토큰**. ML 입력에서 `name_pattern_id` 는 제외한다. 규칙 모델은 쓸 수 있으나 `uses_label_source=True` 이고 평가 보고서·비교표에 **CIRCULAR** 로 표시된다. 이름 패턴을 쓰지 않는 규칙 변형도 별도 model_id(예: `rule_noname`)로 평가할 수 있다(§8 레지스트리 변형 키).
3. 그 밖의 항목(아래 §1–§13)은 오케스트레이터가 승인한 계약 그대로다. 미결정: 실측 성공 기준, 최소 수신기 수, 실내/실외 라벨(없음).

## 1. 패키지·환경

- `ai/ble-detect/`, 파이썬 패키지 `bledetect`, 가상환경 `.venv`(`uv venv --python 3.10`).
- 정확한 버전: `requirements.txt`(직접 의존), `requirements.lock.txt`(전체 freeze). torch 는 CPU 휠(2.14.1+cpu). 모델이 작아 CPU 기준이며 GPU 를 쓰려면 CUDA 휠로 바꾸고 run manifest 에 남긴다.
- 생성물: `data/`(관측·정답·분할·창), `runs/`(학습·평가·replay). 둘 다 gitignore — 제3자 기기 토큰이 들어 있다.

## 2. 정규 관측 스키마 (`data/obs/<EXP>/<stem>.parquet`, 1행 = 한 수신기의 광고 보고 1건)

| 컬럼 | 내용 |
|---|---|
| session_id | `<EXP>/<파일 stem>` (원본 JSONL 1개 = 세션 1개) |
| experiment_id, receiver_id | 실험 ID, 수신기 ID(`observer_id`) |
| receiver_hw | `~/aiglass/devices/collectors/<id>.md` 의 칩셋 줄에서 뽑은 `ESP32-C3`/`ESP32-C5`, 못 찾으면 null |
| t_rx_dev_ms | 수신기 시계(`t_dev_ms`) |
| t_host_ms | 서버 도착 시각 |
| t_aligned_ms | 세션 상대 시각(아래 방법) |
| clock_offset_ms, uplink_delay_ms | 수신기 시계 오프셋과 업링크 지연을 따로. 추정 불가면 null |
| clock_source | (확장) `sync` / `obs_envelope` / `host` |
| boot_id | 수신기 부팅 ID(UDP 수집만; 직렬 EXP-010 은 null) |
| src_key | = device_token(실험별 HMAC). **묶음 키로만** 사용 — 특징 금지 |
| addr_kind, adv_props, adv_len(=ble_data_len), ad_types, flags, mfg_len, primary_phy, secondary_phy | DETAIL 필드(EXP-010 C5 만), 그 밖은 null |
| rssi_dbm, pdu_type, company_id, service_uuids, tx_power_dbm, channel | 원본 그대로(channel 은 항상 비어 null) |
| name_pattern_id | `"P<k>"` → 세션 `watch.name_patterns[k-1]` (예 `x01`). **정답 근거 필드** |
| adv_raw_hex, mfg_data_hex, service_data_hex, local_name | **항상 null** — 펌웨어가 원본 바이트·주소·이름을 수집하지 않는다. 만들어 넣지 않는다 |
| scan_mode, scan_cfg | 실험 config.json `observers[].settings` 에서(없으면 null) |
| detail, is_exact_dup | (확장) DETAIL 필드 존재 여부, 정확한 반복 보고 표시 |

- 결측은 null 이며 이 단계에서 채우지 않는다. `wifi` 관측·모델 출력 줄(`cls`, `loc`)은 입력으로 쓰지 않는다.
- **시간 정렬**: (수신기, 부팅) 마다 오프셋 off(t_dev) 를 추정한다. sync 표본 ≥3 이면 60 s 구간별 min(t_dev − t_ref) 에 직선을 맞춘 뒤 하한 포락선으로 이동(`sync`), 아니면 관측 줄의 구간별 max(t_dev − t_host) 상한 포락선(`obs_envelope`). 구간 3개 미만·10분 미만이면 상수. `t_aligned_ms = round(t_dev − off) − t0`, t0 = 세션 머리 줄 t_host_ms. `uplink_delay_ms = t_host − (t_dev − off)`. boot_id 가 없으면 t_dev 가 60 s 이상 역행할 때 구간을 나눈다. 오차는 전달 지연 흔들림 수준(수 ms–수십 ms)으로 남는다.
- **정확한 반복 보고**: 같은 수신기·같은 t_rx_dev_ms·같은 토큰·같은 내용·같은 RSSI → `is_exact_dup=True`(행은 남기고 특징기에서 뺀다). 같은 수신기·토큰·내용(RSSI 무관)이 20 ms 미만 간격으로 반복된 수는 ingest manifest `repeat_gap_hist` 에 보고.

## 3. 정답 표 (`data/labels/`, 특징 행렬과 합치지 않음 — `y` 로만)

- `src_labels.parquet`: (session_id, src_key) → `label` ∈ {`GLASSES-X01ULTRA`, `OTHER`, `UNLABELED`}, `label_source`, n_obs, n_pattern_match, `physical_device_id`(안경 = `X01ULTRA-unit1`, 1대뿐 → 개체 간 일반화 미검증).
  - 세션에 `name_pattern_id=="x01"` 관측이 하나라도 있으면 *귀속 세션*. 그 토큰 = GLASSES(`name_pattern_attribution`), 나머지 = OTHER(`attributed_session_not_matched` — "등록 안경이 아님"이지 "안경 없음"이 아님. 미지 기기 포함 가능).
  - 비귀속 세션의 모든 토큰 = UNLABELED → 지도 학습·평가에서 제외(안경이 있었을 수 있음. 관측 없음 ≠ 안경 없음).
- `intervals.parquet`: 세션 상대 구간. kind ∈ `marker_device_state`(마커가 장치 상태 어휘일 때, 다음 장치 상태 마커까지), `marker_other`(위치·pause 등), `trial`, `trial_unterminated`, `fp_session`. 컬럼: state, device_state, wearer_id, seat_id, trial_id, `indoor_outdoor`(항상 null — 라벨 없음, 공간 분류 성능 보고 금지), glasses_powered(off → False, 그 밖 장치 상태 → True, in_case/미상 → null).
- `sessions.parquet`: 세션별 sha256, 기간, 관측 수, 귀속 여부, 수신기 목록.
- 창 시각의 device_state 우선순위: trial > 장치 상태 마커 > fp_session.
- **실측 확인(2026-11-14)**: 귀속 세션 28개 모두에서 안경 토큰의 관측 100% 가 `name_pattern_id=x01` 을 가진다 → 이 필드는 정답과 1:1. ML 특징 금지(`LABEL_SOURCE_FIELDS`), 쓰는 탐지기는 `uses_label_source=True`.
- 특징 금지(`schema.FEATURE_DENYLIST`, 정규식): src_key/token, name_pattern, local_name, receiver_id/observer, boot_id, rssi(기본 실험), addr(주소 종류 `cat_addr_kind` 는 예외), mac, x/y·seat·wearer·position·loc, session_id, experiment, port. `n_receivers_seen` 처럼 수신기 *수* 는 허용.

## 4. 창 (window)

- 설정 `window`: `bin_s=1.0`, `window_s=10.0`, `hop_s=1.0` — **검증되지 않은 시작값**. `lateness_s=1.5`(C3 UDP 1 s 묶음), `tsl_cap_s=10`, `long_gap_s=1.0`.
- 예측 단위 = (session_id, src_key, window_end). 창 = (end − window_s, end], end 이하 관측만(인과). end 는 세션 상대 0 기준 hop 격자. 마지막 end = ceil(세션 최대 t_aligned / hop)·hop.
- 창은 해당 토큰의 **수신기별 관측 수 최댓값 ≥ `min_obs_in_window`(1)** 일 때만 만든다. **선택 효과**: 관측이 없는 창은 예측이 없을 뿐 음성이 아니다.
- TRAIN 만 결정적 표본 추출(`sampling`): 토큰별 상한 `max_train_windows_per_src=300`(안경은 `max_train_pos_windows_per_src=null`=전부), 이어서 OTHER ≤ `neg_pos_ratio(20)` × 안경. seed 고정. val/test 는 전부 유지(`max_eval_windows=3,000,000` 을 넘으면 결정적으로 자르고 manifest notes 에 기록 — 현재 미적용).

## 5. 다중 수신기 합치기

- 같은 광고를 k 대가 받으면 k 건의 보고이지 k 개 사건이 아니다. 개수형은 수신기별로 센 뒤 **max/median**(합하지 않음), `n_receivers_seen` 별도. 간격·변화율은 수신기 안의 연속 쌍으로만 계산한 뒤 수신기 간 median(최소 간격은 min). 비율형(`pdu_frac_*` 등)은 모든 보고의 분자·분모를 함께 센다.

## 6. 공통 특징기 `bledetect.features.Featurizer` (오프라인·replay·live 단일 경로 `_compute`)

- `fit(train_frames)`: TRAIN 세션 관측으로만 범주 어휘(빈도 ≥ `vocab_min_count=20`, 최대 `vocab_max_size=256`, 빈도순)와 시퀀스 특징 평균/표준편차(관측 칸만) 학습 → `data/windows/<split>/featurizer.json`.
- 범주형 `CATEGORICAL_FEATURES`(기본): `cat_company_id`, `cat_service_uuid_set`(정렬된 UUID 집합), `cat_pdu_type_last` — 창의 마지막 보고 값. 어휘 밖 → `__UNK__`, 결측 → `__NA__`. DETAIL 켜면 `cat_ad_types`, `cat_addr_kind`, `cat_flags`, `cat_primary_phy` 추가.
- 수치형(기본 31개): `n_obs_max_rx`, `n_obs_median_rx`, `n_receivers_seen`, `obs_rate_max_rx_hz`, `window_span_ms`, `time_since_last_obs_ms`, `obs_gap_{mean,std,min,max}_ms`, `obs_gap_long_frac`, `obs_gap_missing`, `content_change_rate`, `content_change_missing`, `pdu_switch_count`, `pdu_frac_<8종>`, `company_id_present_frac`, `service_uuid_present_frac`, `n_service_uuids_last`, `svc_has_16bit_last`, `svc_has_128bit_last`, `tx_power_present_frac`, `tx_power_last`, `tx_power_missing`. **`obs_gap_*` 은 관측 간격이지 광고 간격이 아니다**(스캔 듀티·누락이 섞임). 내용 서명은 pdu·company·서비스 UUID 집합·tx_power(+DETAIL 필드)로 만들며 이름 패턴·토큰·RSSI 는 넣지 않는다.
- `include_detail_features=false`(기본): DETAIL 필드는 EXP-010(C5) 에만 있어 실험·하드웨어와 겹친다. 켜면 `adv_len_*`, `mfg_len_*`, `ad_types_n_last`, `flags_present_frac`, `secondary_phy_present_frac`, `seq_adv_len_mean` 추가. `use_rssi=false`(기본) — 켜면 `rssi_*` 추가되고 금지 검사에서 rssi 가 풀린다(기본 실험 아님).
- 시퀀스: `seq [N, T=window_s/bin_s, F]`(`SEQ_FEATURES` 기본 9개: `seq_n_obs_max_rx_log`, `seq_n_receivers`, `seq_content_change_frac`, `seq_pdu_adv_ind_frac`, `seq_pdu_nonconn_frac`, `seq_pdu_ext_frac`, `seq_obs_gap_min_log`, `seq_tx_power_present_frac`, `seq_company_present_frac`), TRAIN 척도로 표준화, 관측 없는 칸은 0.
  - `mask[T]`: 1 = 그 bin 에 관측 ≥1, 0 = **실제 비관측**.
  - `pad[T]`: 1 = bin 이 세션 시작(t=0) 이전 = **패딩**(비관측과 다름).
  - `tsl[T]`: bin 끝에서 마지막 관측까지 시간 / `tsl_cap_s`(0–1, 창 이전 관측도 cap 안이면 사용).
- 변화·간격의 '이전 관측'은 cap 안일 때만 세어 버퍼 길이와 무관하게 같은 값이 나온다. 정수 누적합으로 계산해 **오프라인 창 == replay 창(비트 단위)** — 실측 EXP-018 시험 세션 69,703 창에서 불일치 0, 합성 세션 테스트로 고정.

## 7. 분할 `bledetect.split`

- 창을 만들기 **전에 세션 단위**로 나눈다(모든 수신기 함께, 창은 세션을 넘지 않음). `data/splits/<name>.json`: train/val/test 세션, `session_sha256`, `adapter_version`, `data_version`(= sha256(어댑터 버전 + 세션별 원본 sha256)), seed, warnings, excluded_unlabeled.
- `default`: 실험별로 섞어(seed 20261114) 0.6/0.2/0.2, 각 분할에 귀속 세션 ≥1. 폴드: `lodo_<날짜>`(6개), `loeo_<실험>`(4개).
- `load_split()` 은 현재 ingest manifest 와 해시·어댑터 버전·data_status 가 다르면 `SplitMismatch` 로 거부한다. 창 캐시도 data_version 이 다르면 거부.

## 8. 모델 인터페이스 `bledetect.interface`

```python
class Detector(ABC):
    model_id: str; version: str
    needs_training: bool
    uses_label_source: bool = False
    def __init__(self, cfg: dict | None = None)
    @abstractmethod
    def fit(self, train: WindowSet, val: WindowSet, cfg: dict, run_dir: Path) -> dict   # budget, seed, params, chosen_threshold
    @abstractmethod
    def predict(self, batch: WindowBatch) -> list[Prediction]                            # 같은 길이·같은 순서
    def save(self, path: Path) -> None
    @classmethod
    def load(cls, path: Path) -> "Detector"
    def describe(self) -> dict   # param_count, model_size_bytes, score_type, uses_label_source
    # 도우미: self.make_predictions(batch, scores, threshold, score_type, infer_ms_total, abstain=None, evidence=None)
```

- `WindowBatch`: `meta`(session_id, src_key, window_start, window_end, n_obs, n_receivers), `tabular`(DataFrame), `seq` float32 [N,T,F], `mask`, `tsl`, `pad` [N,T], `seq_features`, `raw_obs(i)` / `raw_obs_list()`(원 관측 DataFrame — 규칙 모델용), `slice(a,b)`. **y 없음.**
- `WindowSet(WindowBatch)`: + `y`(y_class, label_source, physical_device_id, device_state, glasses_powered, context_source), `y_binary`, `batches(size)`, `info`.
- `Prediction`: model_id, model_version, predicted_at, window_start, window_end, src_key, pred_class(`GLASSES-X01ULTRA`|`OTHER`|`ABSTAIN`), raw_score(**안경일수록 큼**), score_type(예 `rule_match_strength`, `uncalibrated_lgbm_prob`, `uncalibrated_softmax` — 보정 전 확률/confidence 라 부르지 않음), abstained(= pred_class==ABSTAIN), n_obs_used, infer_ms, evidence(JSON 문자열|None), session_id(확장).
- 레지스트리 `bledetect.models.REGISTRY`: `rule|lgbm|gru|tcn|_dummy` → `bledetect.models.<name>.detector:Detector`(지연 import). **변형 키**: REGISTRY 에 없는 키 X 는 `configs/models/X.yaml` 의 `base: <키>` 로 풀린다(설정은 base yaml 위에 덮어씀, model_id = X). 예: `configs/models/rule_noname.yaml` → `base: rule`, `use_name_pattern: false`(rule 담당자가 만든다). 변형도 `uses_label_source` 를 정확히 설정해야 한다.

## 9. 경보 후처리 `bledetect.alert` (공통)

- 토큰별로 window_end 순. 후보 = pred_class == GLASSES. 최근 `n=5` 중 `k=3` 후보 → 경보 시작.
- 해제: 연속 비후보 `release_after_n=5`, 또는 다음 창까지 공백(차 − hop) > `gap_release_s=30` (그때 투표 칸 비움).
- ABSTAIN: k-of-n 칸에서는 비후보, 해제 카운트는 늘리지도 0 으로 되돌리지도 않음.
- 수신 공백(창이 나오지 않음)은 음성 증거가 아니다 — 투표에 넣지 않고 `n_gaps`·`gap_ms_total` 로 따로 센다.
- 사건 = 시작~해제, 같은 토큰 사건 사이 < `merge_gap_s=10` 이면 합침. 기록 끝까지 열린 사건은 `censored`.

## 10. 평가 `bledetect.evaluate` (`python -m bledetect evaluate --model X`)

- 창: 클래스별 정밀도·재현율·F1(기권 제외 / 기권=놓침 둘 다), 혼동행렬(ABSTAIN 열), 기권율.
- 독립성: 겹치는 창은 독립이 아니다 → 토큰 층위(any-window, alert), 경보 사건 층위, **세션 단위 부트스트랩 95% CI**(기본 300회).
- 경보: `false_alarm_events_per_hour_other_tokens`(OTHER 토큰 경보 사건 / 평가 세션 기록 시간). 안경 부재가 문서화된 세션이 없어 **안경 부재 오경보율은 N/A**. device_state 별 창 재현율·경보 활성 비율. 첫 경보까지 시간(TTFA, 안경 토큰 첫 창 끝 기준; 성공만의 p50/p90/max 와 **놓친 세션 수·검열 시각** 함께).
- 지연: 창당(배치 시간/배치 크기) p50/p95, 배치 p50/p95, 최대 RSS, 모델 크기·파라미터 수. 이 값은 **모델 단독**. 네 모델 **동시** 지연은 replay `stream_stats.json`.
- 임계값 훑기(`threshold_sweep.csv`): 임계값 → 창 재현율·정밀도, 안경 토큰 탐지율, 오경보/h. `compare` 가 같은 오경보 예산(0.5/1/2/5/10 /h)에서 비교. **우승 모델을 선언하지 않는다.**
- `data_status != real` 이면 보고서에 경고, `compare` 는 data_status 가 섞이면 거부. `uses_label_source=True` 면 **CIRCULAR**.

## 11. 실행기

`python -m bledetect <cmd>` (얇은 `Makefile` 동일): `ingest`, `validate`, `split`, `featurize --split S`, `train --model X`, `evaluate --model X [--subset val|test]`, `compare --models a,b`, `replay --models a,b --session <EXP>/<stem> --speed N(0=최대) [--order aligned|host]`, `live --source udp:PORT|tcp:PORT|stdin --models a,b`, `synth --out DIR`.

- replay/live: 한 스트림 → bin 틱마다 특징기가 창을 한 번 → 같은 WindowBatch 를 **모델별 제한 큐**(`replay.queue_max=8`, `drop_policy=drop_oldest|block`)와 작업 스레드로 나눠 준다. 모델별 지연(큐 대기 포함/추론만), 버린 묶음, 최대 큐 깊이 기록. 출력 `runs/replay|live/<stamp>/predictions_<model>.parquet`, `alerts_<model>.parquet`, `stream_stats.json`.
- `--order aligned`(기본): 정렬 시각 순 → 오프라인과 같은 창. `--order host`: 도착 순 + `lateness_s` 대기, 늦게 온 관측은 `late_obs`.
- live 입력은 `make live` 가 쓰는 JSONL 줄 그대로. `Iot/`·수집기는 고치지 않는다. 예: `tail -n +1 -F ~/aiglass/data/raw/<EXP>/live/<최신>.jsonl | python -m bledetect live --source stdin --models rule,lgbm`. UDP/TCP 는 `127.0.0.1:<PORT>` 에서 JSONL 줄(데이터그램당 여러 줄 가능)을 받는다 — 수집기의 바이너리 UDP(17777)를 가로채지 않는다. live 의 시계 정렬은 누적 추정(OnlineClock)이라 오프라인과 초반 값이 다를 수 있다.

## 12. 자원 제어 `bledetect.resources`, `configs/resources.yaml`

- `train` 은 `runs/.train.lock`(flock) 을 잡는다 — 무거운 학습은 한 번에 하나. 다른 학습이 있으면 기다린다(`--no-wait` 면 실패).
- 상한: `lgbm_n_jobs: 8`, `torch_threads: 4`, `torch_device: auto`(cuda 가능하면 cuda — 현재 CPU 휠), RAM 8 GB 목표. 실제 스레드·하드웨어·배치 크기는 run manifest 에 기록.

## 13. 기준선

- `bledetect/models/_dummy`: 학습 창의 안경 비율을 상수 점수로(`mode: prior`, 임계값 없음 → 항상 OTHER) 또는 항상 ABSTAIN(`mode: abstain`). 파이프라인 확인용 — 비교 대상 아님.

## 모델 담당자 안내

1. **만들 파일**(본인 범위만): `bledetect/models/<name>/detector.py`(클래스 이름 `Detector`, `bledetect.interface.Detector` 상속), 필요하면 같은 폴더의 보조 모듈, `configs/models/<name>.yaml`(변형은 `<name>_<variant>.yaml` + `base: <name>`), 테스트 `tests/models/<name>/test_*.py`. 공통 코드(`bledetect/*.py`, `configs/base.yaml`)는 고치지 않는다 — 필요하면 공통 담당에게 요청.
2. **창 불러오기**:
   ```python
   from bledetect.config import load_config
   from bledetect.windows import load_windowset
   cfg = load_config()
   train = load_windowset(cfg, "default", "train")   # 해시·data_version 확인 포함
   val = load_windowset(cfg, "default", "val")
   X = train.tabular; y = train.y_binary              # 범주형은 pandas Categorical (LightGBM categorical_feature 로)
   seq, mask, pad, tsl = train.seq, train.mask, train.pad, train.tsl   # mmap; 필요한 부분만 np.asarray
   obs = train.raw_obs(0)                             # 규칙 모델용 원 관측(느림: 세션 파케이 지연 로드)
   ```
   test 는 `evaluate` 만 읽는다. 하이퍼파라미터·임계값은 **val 로만** 고른다.
3. **학습·평가**: `python -m bledetect train --model <name>` → `runs/<name>/<stamp>/`(학습 잠금 자동), `python -m bledetect evaluate --model <name>`, `python -m bledetect compare`. 폴드 확인: `featurize --split lodo_2026-11-13` 후 `train/evaluate --split lodo_2026-11-13`.
4. **fit 보고(dict)**: `budget`(벽시계 s, 에폭/트리 수, 탐색 횟수), `seed`, `params`, `chosen_threshold`(val 기준과 근거). 같은 seed 로 재현 가능해야 한다.
5. **예산 규칙**: 한 번의 학습은 `runs/.train.lock` 아래에서만; lgbm `n_jobs ≤ 8`, torch `set_num_threads ≤ 4`(실행기가 적용), RAM 8 GB 이하. 하이퍼파라미터 탐색 횟수·벽시계는 fit 보고에 남겨 모델 간 탐색 예산을 비교할 수 있게 한다. GPU(RTX 4050 6 GB)는 CUDA 휠 설치를 공통 담당과 합의한 뒤에만.
6. **금지**: `src_key`, `receiver_id`, `boot_id`, `session_id` 를 특징으로 쓰기, `name_pattern_id` 를 쓰면서 `uses_label_source=False` 로 두기, test 로 임계값 고르기, raw_score 를 '확률/confidence' 로 부르기(보정 전), 토큰 값을 문서·커밋에 넣기.
7. **predict 규칙**: 입력 묶음과 같은 길이·순서의 `Prediction` 목록. `self.make_predictions(...)` 사용 권장. 창 하나만 와도(실시간) 동작해야 한다. raw_score 는 안경일수록 큰 값.

## 변경 이력

| 날짜 | 변경 | 영향 |
|---|---|---|
| 2026-11-14 | 최초 고정(adapter-1.0.0, featurizer-1.0.0) | — |
| 2026-11-14 (통합) | `run_train` 이 fit cfg 에 `alert`, `window`, `evaluate`, `session_hours`(세션별 기록 시간 h, sessions.parquet duration_ms), `val_hours`, `val_sessions`, `split` 을 넘긴다. 모델은 이 dict 만 쓰고 base.yaml 재로드·경로 추측을 하지 않는다(tcn·lgbm 수정, 옛 cfg 용 대체 경로만 남김) | 재학습 시 VAL 오경보/h 분모가 세션 기간 기준으로 통일 |
| 2026-11-14 (통합) | run_manifest 에 `lock_wait_s`(학습 잠금 대기)와 `fit_s`(잠금 안 fit 시간)를 분리 기록, `val_hours` 추가 | — |
| 2026-11-14 (통합) | `WindowBatch.session_obs(session_id)`, `has_session_obs`, `session_obs_token` 공개 API 추가(오프라인 = 세션 전체, replay/live = 현재 버퍼). rule 엔진이 사적 속성(`raw_obs_fn._session`) 대신 사용 | replay 에서도 rule 빠른 경로 사용 |
| 2026-11-14 (통합) | `threshold_sweep` 을 꼬리 중심으로: 이산 점수(고유값 ≤256)는 고유값 전부, 연속 점수는 양성 분위수 41 ∪ OTHER 상단 꼬리 1−10^−k 30 ∪ [0,1] 점수 로짓 격자 sigmoid(−8…16) 49. `respect_abstain` 인자 추가 | 포화 점수(0.9999…) 모델의 예산 비교 가능 |
| 2026-11-14 (통합) | `compare` = 공정 비교(예산 0.5/1/2/5/10/20 /h, VAL 선택 → TEST 적용) + 각자 임계값 + 탐색 예산·자원 표. val 예측 필요(`evaluate --subset val`) | — |
| 2026-11-14 (통합) | 학습 기록 포인터를 분할별로: `runs/<model>/LATEST_<split>`(default 는 `LATEST` 도 갱신). evaluate/compare/replay 는 `--split` 의 포인터를 읽는다 | 폴드 학습이 default 결과를 덮지 않음 |
| 2026-11-14 (통합) | `_RawObsAccessor`(WindowSet.raw_obs / session_obs) 세션 캐시 2 → 1 | rule 계열 평가 메모리 절감(재측정: 변경 뒤 rule 7.1 GB, 변경 전 rule_noname 9.2 GB — 순수 A/B 아님) |
