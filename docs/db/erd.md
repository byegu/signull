# Signull 데이터 모델

요구사항 명세서 v0.9 기준. 테이블 24개, 컬럼 191개.

| 파일 | 용도 |
|---|---|
| [`schema.sql`](./schema.sql) | **실제 DB에 적용할 것.** PostgreSQL. Flyway 마이그레이션의 원본 |
| [`erdcloud-import.sql`](./erdcloud-import.sql) | **ERD Cloud에 붙여넣을 것.** 생성 파일이므로 직접 고치지 않는다 |
| [`generate.py`](./generate.py) | 한글 논리명 매핑 + 위 파일 생성기 |

스키마를 고쳤으면 `python docs/db/generate.py` 를 돌려 두 파일을 다시 만드세요.
매핑에 없는 컬럼이 하나라도 있으면 실패합니다.

### 왜 파일이 두 개인가

ERD Cloud는 **MySQL 파서**입니다. PostgreSQL DDL을 그대로 넣었더니
컬럼 정의만 남고 **PK·FK·UNIQUE·COMMENT가 전부 버려졌습니다**(관계선 0개).

`erdcloud-import.sql`은 같은 내용을 ERD Cloud가 읽는 형태로 바꾼 것입니다.

- 논리명을 `COMMENT ON` 대신 컬럼 뒤 인라인 `COMMENT '좌석 표시명'` 으로
- PK·UNIQUE·FK를 `CREATE TABLE` 밖 `ALTER TABLE` 로 분리
- `CHECK` 제약은 제외 (ERD Cloud가 쓰지 않음)

두 파일의 제약 75개가 이름까지 일치하는지는 생성 때마다 대조합니다.

## 관계도

```mermaid
erDiagram
    organization ||--o{ app_user : "소속"
    organization ||--o{ exam_room : "보유"
    organization ||--o{ exam : "운영"

    exam_room ||--o{ room_photo : "촬영"
    exam_room ||--o{ room_layout : "배치 버전"
    room_layout ||--o{ seat : "좌석"
    room_layout ||--o{ zone : "수거함·감독관 구역"
    room_layout ||--o{ sensor_placement : "센서 설치 위치"
    sensor_node ||--o{ sensor_placement : "설치됨"

    exam ||--o{ exam_room_session : "고사실 배정"
    exam_room ||--o{ exam_room_session : "사용됨"
    room_layout ||--o{ exam_room_session : "버전 고정"
    exam ||--o{ allowed_device : "허용 기기"

    exam_room_session ||--o{ baseline : "기준선 측정"
    baseline ||--o{ baseline_signal : "신규 신호 후보"

    exam_room_session ||--o{ observation : "원시 관측"
    sensor_node ||--o{ observation : "수신"
    exam_room_session ||--o{ device_track : "추정 기기 묶음"
    exam_room ||--o{ location_model : "위치 모델"
    room_layout ||--o{ location_model : "호환 배치"

    exam_room_session ||--o{ analysis_window : "분석 창"
    device_track ||--o{ analysis_window : "대상"
    location_model ||--o{ analysis_window : "사용 모델"
    analysis_window ||--o{ position_candidate : "위치 후보"
    seat ||--o{ position_candidate : "좌석 후보"
    zone ||--o{ position_candidate : "구역 후보"

    exam_room_session ||--o{ detection_event : "탐지 사건"
    device_track ||--o{ detection_event : "대상"
    detection_event ||--o{ event_evidence : "근거"
    analysis_window ||--o{ event_evidence : "참조"
    detection_event ||--o{ event_action : "조치 이력"
    app_user ||--o{ event_action : "행위자"

    exam_room_session ||--o{ sensor_fault : "센서 장애"
    sensor_node ||--o{ sensor_fault : "대상"

    exam_room_session ||--o{ exam_report : "종료 요약"
```

## ERD Cloud 색 규칙

색은 DDL로 넘어가지 않습니다. ERD Cloud에서 테이블을 선택해 직접 지정하세요.
`schema.sql`의 주석 구획과 1:1로 맞춰뒀습니다.

| 기능 영역 | 색 | 테이블 |
|---|---|---|
| 1. 계정과 조직 | `#94A3B8` 회색 | `organization` `app_user` |
| 2. 고사실과 배치 | `#3B82F6` 파랑 | `exam_room` `room_photo` `room_layout` `seat` `zone` |
| 3. 센서 | `#14B8A6` 청록 | `sensor_node` `sensor_placement` |
| 4. 시험과 세션 | `#8B5CF6` 보라 | `exam` `exam_room_session` |
| 5. 기준선과 예외 | `#F59E0B` 주황 | `baseline` `baseline_signal` `allowed_device` |
| 6. 관측과 분석 | `#22C55E` 초록 | `observation` `device_track` `location_model` `analysis_window` `position_candidate` |
| 7. 사건과 조치 | `#EF4444` 빨강 | `detection_event` `event_evidence` `event_action` `sensor_fault` |
| 8. 리포트 | `#A16207` 갈색 | `exam_report` |

색을 고른 기준은 **데이터의 수명**입니다. 왼쪽 회색·파랑·청록은 시험 전에 세팅하고 거의 안 변하는 것,
가운데 보라·주황은 시험 단위로 생기는 것, 초록·빨강은 시험 중에 초 단위로 쌓이는 것,
갈색은 끝나고 남는 것입니다. 색만 봐도 "이건 얼마나 자주 쓰이나"가 보입니다.

`exam_room_session`(보라)이 가운데 허브입니다. 초록·빨강 계열 테이블은 거의 전부 여기에 매달립니다.

## 설계가 명세서에서 온 지점

명세서 2.4 "공통 처리 원칙"이 스키마 모양을 거의 다 결정했습니다.

### 공용 배치를 고쳐도 과거 시험이 바뀌면 안 된다 (FR-B05)

`exam_room`(마스터) → `room_layout`(버전) → `seat`/`zone`/`sensor_placement`로 나누고,
`exam_room_session`이 **특정 `room_layout_id`를 박아둡니다.**

좌석을 `exam_room`에 직접 달았으면 배치를 수정하는 순간 지난주 리포트의 좌표가 같이 바뀝니다.

### 알림 확인·전달·현장 결과는 서로 다른 행위다 (FR-H03/H05/H06)

`event_action` 한 테이블에 `action_type`으로 구분해 **행을 쌓습니다.** 정정도 기존 행을 지우지 않고 `CORRECTION` 행을 추가합니다(FR-H08).

`detection_event`에 `acknowledged_at`, `relayed_at` 같은 컬럼을 두면 "문구 복사 = 전달 완료"처럼 단계가 섞이고, 누가 언제 뭘 했는지가 남지 않습니다.

### 근거 없는 좌석을 표시하지 않는다 (FR-G03/G08)

`position_candidate`에 행이 **없으면** 그게 "위치 미확인"입니다. `analysis_window`에 `seat_id`를 직접 두면 NULL이 "미확인"인지 "아직 계산 전"인지 구분이 안 됩니다. `unresolved_reason`에 사유가 남습니다.

### 수신되지 않은 RSSI는 0이 아니라 결측이다

`observation.rssi`, `baseline_signal.rssi_avg`에 `NOT NULL`을 걸지 않았습니다.

### 센서 장애는 탐지 의심과 섞이지 않는다 (FR-D05/H09)

`sensor_fault`를 `detection_event`와 완전히 분리했습니다. `exam_report`에서도 `fault_total`을 따로 셉니다.

### 노드 관측 시각과 서버 수신 시각은 다르다 (NFR-08)

`observation.observed_at` / `received_at` 두 개를 둡니다. 시계 오차와 순서 역전을 추적하려면 둘 다 필요합니다.

### 한 시험의 허용이 다른 시험에 승계되지 않는다 (FR-E04)

`allowed_device`가 `exam_id`에 매달립니다. `organization`이나 `exam_room`에 달면 지난 시험에서 허용한 공유기가 조용히 다음 시험에도 허용됩니다.

## 미결정 사항이 스키마에 남긴 자리

명세서 3.2의 결정이 나면 아래가 바뀝니다. 지금은 `VARCHAR`로 열어뒀습니다.

| 미결정 | 영향 |
|---|---|
| D01 역할 발급 | `app_user.role`, `approval_status` |
| D04 알림 등급 (3단계/4단계) | `detection_event.severity` |
| D05 기준선 승인 기준 | `baseline.status` 전이 규칙 |
| D09 데이터 보존 | `observation`, `room_photo`의 만료·삭제 정책 |
| D10 종료 경계 | 늦게 도착한 `observation`의 처리 |

`severity` 같은 걸 지금 PostgreSQL ENUM으로 박으면 등급이 바뀔 때 마이그레이션이 필요합니다. 값이 확정되면 그때 `CHECK` 제약으로 조이면 됩니다.

## 뺀 것

**`audit_log`** — 명세서 NFR-09(감사 추적)에서 왔지만 중복이 컸습니다.
시험 시작·종료는 `exam_room_session`에, 예외 등록·해제는 `allowed_device`에,
기준선 승인은 `baseline`에, 결과 정정은 `event_action`에 이미 남습니다.

`audit_log`만 커버하던 건 **권한 변경**과 **삭제처럼 흔적이 안 남는 변경** 둘입니다.
D09(데이터 보존)가 미결정이라 보존 기간도 못 정하는 상태라 일단 뺐습니다.
필요해지면 다시 넣되, 그때는 위 두 가지로 범위를 좁혀야 커지지 않습니다.

## 아직 안 넣은 것

- **인덱스** — `observation(session_id, observed_at)`처럼 명백한 것도 실제 쿼리 패턴을 보고 넣는 게 낫습니다
- **파티셔닝** — `observation`이 가장 빨리 커집니다. 선택 도입 기술의 TimescaleDB를 쓸지 정해지면 그때
- **사진 분석 작업 테이블** — `room_photo.analysis_status`로 버티다가 재시도 이력이 필요해지면 분리
