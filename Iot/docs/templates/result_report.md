# {{experiment_id}} 결과 보고서 (초안)

{{data_status_notice}}

| 항목 | 내용 |
|---|---|
| 제목 | {{title}} |
| 실험일 | {{date}} |
| 초안 생성 | {{generated_at}} (`make report`) |
| 분석 데이터 범위 | {{subset_info}} |
| 작성자 | |

## 1. 연구 질문과 가설

{{research_question}}

{{hypotheses}}

## 2. 대상 기기와 수집 장비

**대상 기기**

{{targets_table}}

**수집 장비**

{{observers_table}}

## 3. 실험 조건

{{conditions_table}}

**탐지·식별 규칙**

{{detector}}

## 4. 결과

### 5.1 탐지 (존재 여부)

{{detection_table}}

### 5.2 탐지 지연

{{latency_table}}

### 5.3 기종 식별

{{summary_table}}

{{classification_table}}

- `conditional`: 실제 양성이면서 탐지된 시행만으로 계산 (탐지와 분리한 식별 성능)
- `end_to_end`: 모든 평가 시행, 레이블에 `none` 포함 (탐지+식별 결합 성능)
- 혼동행렬: 결과 폴더의 `confusion_*.csv`

### 5.4 그래프

{{plots}}

### 5.5 지표 정의

{{definitions_table}}

## 5. 해석 (연구자 작성)

- 가설별 판정:
- 관측 방식 비교:
- 거리·상태·환경에 따른 차이:

## 6. 한계 (연구자 작성)

- 표본 수와 신뢰구간 폭:
- 통제 환경과 실제 환경의 차이:
- 펌웨어·앱 버전 의존성:
- 기타:

## 7. 다음 실험 (연구자 작성)

-

## 8. 재현 정보

{{run_info}}

재실행: `make report EXP={{experiment_id}}` (같은 원본·설정이면 같은 수치가 나와야 한다. 입력 해시는 `run_manifest.json` 참고)
