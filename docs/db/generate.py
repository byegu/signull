"""schema.sql 하나에서 두 가지를 만든다.

  1. schema.sql 뒤에 COMMENT ON (PostgreSQL 논리명) 을 붙인다
  2. erdcloud-import.sql (MySQL 문법 + 인라인 COMMENT) 을 쓴다

ERD Cloud 는 MySQL 파서라서 PostgreSQL 의 COMMENT ON 과
CREATE TABLE 안의 CONSTRAINT 를 읽지 못하고 통째로 버린다.
실제로 import 해보니 PK 0, FK 0, COMMENT 0 이 나왔다.

한글 이름을 한 곳(아래 TABLES/COLUMNS)에서만 관리하려고 생성기를 둔다.
스키마를 고친 뒤:  python docs/db/generate.py
매핑에 없는 컬럼이 하나라도 있으면 실패한다.
"""

import io
import re
import sys
from pathlib import Path

BASE = Path(__file__).parent
SCHEMA = BASE / "schema.sql"
ERDCLOUD = BASE / "erdcloud-import.sql"
MARKER = "-- ============================================================\n-- 논리명"

TABLES = {
    "organization": "소속기관",
    "app_user": "사용자",
    "exam_room": "고사실",
    "room_photo": "고사실 사진",
    "room_layout": "좌석 배치 버전",
    "seat": "좌석",
    "zone": "구역",
    "sensor_node": "수신 노드",
    "sensor_placement": "센서 설치 위치",
    "exam": "시험",
    "exam_room_session": "시험 고사실 세션",
    "baseline": "기준선 측정",
    "baseline_signal": "기준선 신규 신호",
    "allowed_device": "허용 기기",
    "observation": "무선 관측",
    "device_track": "추정 기기 묶음",
    "location_model": "위치 추정 모델",
    "analysis_window": "분석 시간 창",
    "position_candidate": "위치 후보",
    "detection_event": "탐지 사건",
    "event_evidence": "사건 근거",
    "event_action": "조치 이력",
    "sensor_fault": "센서 장애",
    "exam_report": "종료 요약 리포트",
}

# 여러 테이블에 같은 이름으로 나오는 컬럼. 한 번만 정의한다.
COMMON = {
    "created_at": "생성 일시",
    "updated_at": "수정 일시",
    "organization_id": "소속기관 ID",
    "exam_id": "시험 ID",
    "exam_room_id": "고사실 ID",
    "room_layout_id": "배치 버전 ID",
    "session_id": "세션 ID",
    "sensor_node_id": "수신 노드 ID",
    "device_track_id": "추정 기기 묶음 ID",
    "analysis_window_id": "분석 창 ID",
    "detection_event_id": "탐지 사건 ID",
    "baseline_id": "기준선 ID",
    "seat_id": "좌석 ID",
    "zone_id": "구역 ID",
    "location_model_id": "위치 모델 ID",
    "created_by": "생성자",
    "label": "표시명",
    "status": "상태",
    "version": "버전",
    "short_identifier": "단기 식별자",
    "signal_type": "신호 유형",
    "boot_id": "부팅 ID",
    "reason": "사유",
    "pos_x_m": "X 좌표(m)",
    "pos_y_m": "Y 좌표(m)",
    "first_seen_at": "최초 관측 일시",
    "last_seen_at": "마지막 수신 일시",
}

COLUMNS = {
    "organization": {"organization_id": "소속기관 ID", "name": "기관명"},
    "app_user": {
        "user_id": "사용자 ID", "login_id": "로그인 아이디", "password_hash": "비밀번호 해시",
        "name": "이름", "email": "이메일", "role": "역할", "approval_status": "승인 상태",
    },
    "exam_room": {"name": "고사실명", "width_m": "가로(m)", "depth_m": "세로(m)", "heading_deg": "방향(도)"},
    "room_photo": {
        "room_photo_id": "사진 ID", "shot_type": "촬영 구분", "file_key": "파일 키",
        "content_type": "파일 형식", "byte_size": "파일 크기(byte)",
        "analysis_status": "분석 상태", "failure_reason": "실패 사유",
        "uploaded_by": "업로드 사용자", "uploaded_at": "업로드 일시",
    },
    "room_layout": {"version_no": "버전 번호", "source": "생성 방식"},
    "seat": {"row_no": "행 번호", "col_no": "열 번호"},
    "zone": {"zone_type": "구역 유형", "polygon_json": "경계 좌표"},
    "sensor_node": {
        "node_uid": "노드 고유 ID", "model": "모델", "firmware_version": "펌웨어 버전",
        "capability_json": "지원 기능",
    },
    "sensor_placement": {
        "sensor_placement_id": "센서 설치 ID", "anchor_no": "수신점 번호", "height_m": "설치 높이(m)",
    },
    "exam": {
        "name": "시험명", "exam_date": "시험일",
        "scheduled_start": "예정 시작 일시", "scheduled_end": "예정 종료 일시",
    },
    "exam_room_session": {
        "proctor_display_name": "감독관 표시명", "proctor_extension": "감독관 내선",
        "proctor_radio_channel": "감독관 무전 채널", "readiness_status": "준비 상태",
        "detection_started_at": "탐지 시작 일시", "detection_ended_at": "탐지 종료 일시",
    },
    "baseline": {
        "baseline_type": "기준선 유형", "measured_from": "측정 시작 일시", "measured_to": "측정 종료 일시",
        "anchor_count": "참여 수신점 수", "capture_config": "수집 설정 버전",
        "observation_count": "관측 수", "approved_by": "승인자", "approved_at": "승인 일시",
    },
    "baseline_signal": {
        "baseline_signal_id": "기준선 신호 ID", "rssi_avg": "평균 RSSI",
        "observed_count": "관측 횟수", "review_status": "검토 상태",
    },
    "allowed_device": {
        "allowed_device_id": "허용 기기 ID", "valid_from": "유효 시작 일시", "valid_to": "유효 종료 일시",
        "registered_by": "등록자", "registered_at": "등록 일시", "revoked_at": "해제 일시",
    },
    "observation": {
        "observation_id": "관측 ID", "message_id": "메시지 ID",
        "observed_at": "노드 관측 일시", "received_at": "서버 수신 일시",
        "rssi": "RSSI", "band": "주파수 대역", "channel": "채널",
    },
    "device_track": {"grouping_reason": "묶음 근거", "confidence": "신뢰도 점수"},
    "location_model": {"algorithm": "알고리즘", "trained_at": "학습 일시"},
    "analysis_window": {
        "window_from": "분석 창 시작", "window_to": "분석 창 종료",
        "anchor_used": "참여 수신점 수", "anchor_missing": "누락 수신점 수",
        "quality": "품질", "unresolved_reason": "미추정 사유",
    },
    "position_candidate": {"position_candidate_id": "위치 후보 ID", "rank_no": "순위", "score": "점수"},
    "detection_event": {
        "severity": "등급", "rule_version": "판정 규칙 버전",
        "first_observed_at": "최초 관측 일시", "last_observed_at": "최종 관측 일시",
        "field_result": "현장 확인 결과",
    },
    "event_evidence": {"event_evidence_id": "사건 근거 ID"},
    "event_action": {
        "event_action_id": "조치 ID", "action_type": "조치 유형", "actor_id": "행위자",
        "acted_at": "조치 일시", "relay_channel": "전달 수단", "result_value": "결과 값", "memo": "메모",
    },
    "sensor_fault": {
        "sensor_fault_id": "센서 장애 ID", "fault_type": "장애 유형",
        "started_at": "발생 일시", "recovered_at": "복구 일시",
        "acknowledged_by": "확인자", "acknowledged_at": "확인 일시",
    },
    "exam_report": {
        "exam_report_id": "리포트 ID", "revision_no": "개정 번호", "closed_at": "종료 일시",
        "event_total": "전체 사건 수", "event_confirmed": "확인 사건 수",
        "event_cleared": "오탐 사건 수", "event_unhandled": "미처리 사건 수",
        "fault_total": "센서 장애 수", "condition_json": "측정 조건", "generated_at": "생성 일시",
    },
}


def korean(table, column):
    return COLUMNS.get(table, {}).get(column) or COMMON.get(column)


def main():
    raw = SCHEMA.read_text(encoding="utf-8")
    ddl = raw.split(MARKER)[0].rstrip() + "\n"  # 이전 실행이 붙인 논리명 블록은 버린다
    body = re.sub(r"--[^\n]*", "", ddl)

    tables = []
    missing = []
    for m in re.finditer(r"CREATE TABLE (\w+)\s*\((.*?)\n\);", body, re.S):
        name = m.group(1)
        if name not in TABLES:
            missing.append(f"{name} (테이블 논리명 없음)")
            continue
        cols = []
        for line in m.group(2).split("\n"):
            c = re.match(r"^\s*([a-z_]+)\s+([A-Z][\w()\s,]*?)\s*(NOT NULL)?\s*(DEFAULT .+?)?,?\s*$", line)
            if not c:
                continue
            col, typ, notnull, default = c.group(1), c.group(2).strip(), c.group(3), c.group(4)
            ko = korean(name, col)
            if not ko:
                missing.append(f"{name}.{col}")
            cols.append((col, typ, bool(notnull), (default or "").strip(), ko))
        tables.append((name, cols))

    if missing:
        print("논리명 누락:", *missing, sep="\n  ")
        return 1

    # --- 1. schema.sql 에 COMMENT ON 붙이기 ---
    lines = []
    for name, cols in tables:
        lines.append(f"COMMENT ON TABLE {name} IS '{TABLES[name]}';")
        for col, _, _, _, ko in cols:
            lines.append(f"COMMENT ON COLUMN {name}.{col} IS '{ko}';")
        lines.append("")
    header = (
        MARKER + " (PostgreSQL)\n"
        "--\n"
        "-- 이 블록은 generate.py 가 만든다. 직접 고치지 말고 매핑을 고친 뒤 다시 돌릴 것.\n"
        "-- ERD Cloud 는 이 구문을 읽지 못한다. ERD Cloud 용은 erdcloud-import.sql 을 쓴다.\n"
        "-- ============================================================\n\n"
    )
    SCHEMA.write_text(ddl + "\n" + header + "\n".join(lines), encoding="utf-8", newline="\n")

    # --- 2. ERD Cloud 용 MySQL 문법 파일 ---
    # ";" 뒤에 "-- FR-A01" 같은 주석이 붙은 줄이 있어서 "$" 로 끝을 잡으면 안 된다.
    alters = [m.group(0) for m in re.finditer(r"^ALTER TABLE [^;]+;", ddl, re.M)]
    keep = [a for a in alters if "CHECK" not in a]  # ERD Cloud 는 CHECK 를 쓰지 않는다

    out = [
        "-- ERD Cloud 전용 import 파일. 손으로 고치지 말 것.",
        "-- docs/db/schema.sql 에서 generate.py 가 만든다:  python docs/db/generate.py",
        "--",
        "-- ERD Cloud 는 MySQL 파서라서 PostgreSQL 의 COMMENT ON 과",
        "-- CREATE TABLE 안의 CONSTRAINT 를 버린다. 그래서",
        "--   - 논리명을 컬럼 뒤 인라인 COMMENT 로 옮기고",
        "--   - PK / UNIQUE / FK 를 ALTER TABLE 로 분리했다.",
        "-- 실제 DB 에 적용할 것은 schema.sql 이다.",
        "",
    ]
    for name, cols in tables:
        out.append(f"CREATE TABLE `{name}` (")
        defs = []
        for col, typ, notnull, default, ko in cols:
            piece = f"    `{col}` {typ} {'NOT NULL' if notnull else 'NULL'}"
            if default:
                piece += f" {default}"
            piece += f" COMMENT '{ko}'"
            defs.append(piece)
        out.append(",\n".join(defs))
        out.append(f") COMMENT = '{TABLES[name]}';")
        out.append("")
    out.append("")
    out.extend(a.replace(" (", " (") for a in keep)
    out.append("")
    ERDCLOUD.write_text("\n".join(out), encoding="utf-8", newline="\n")

    col_count = sum(len(c) for _, c in tables)
    print(f"테이블 {len(tables)} / 컬럼 {col_count}")
    print(f"schema.sql        COMMENT ON {len(tables) + col_count}개 추가")
    print(f"erdcloud-import.sql  ALTER {len(keep)}개 (PK/UNIQUE/FK)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
