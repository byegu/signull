-- 기준선(빈 교실·수집 후 측정) 기능을 없앱니다(S15P31B104-223). 기준선 결과와 교체 전 기준선 보존 컬럼을 지웁니다.
-- 준비 증거(session_preparation_evidence)는 분석 준비·센서 수신 확인만 남습니다.
ALTER TABLE exam_room_session DROP COLUMN baseline_json;
ALTER TABLE session_preparation_evidence DROP COLUMN prior_baseline_json;
