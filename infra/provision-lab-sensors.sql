-- 전용 개발 DB에서만 수동 실행합니다 (S15P31B104-197). provision-dev-proctors.sql 을 먼저 실행해야 합니다.
-- 실험실 모서리 센서 OBS-B01~B04 를 '연동 테스트 A실' 의 S1~S4 로 등록합니다.
-- nodeUid = 실험실 observer_id (MAC 원문 아님). 설치 좌표는 비워 두고 화면(영상 등록·배치)에서 저장합니다.
-- 이미 같은 UID가 있으면 건드리지 않습니다. 다른 기관 소유면 중단합니다.
\set ON_ERROR_STOP on
BEGIN;
DO $$ BEGIN PERFORM pg_advisory_xact_lock(315104197); END $$;

DO $$
DECLARE
    org_id bigint;
    room_id bigint;
BEGIN
    SELECT organization_id INTO STRICT org_id FROM organization WHERE login_id = 'signull-proctor-test';
    SELECT exam_room_id INTO STRICT room_id FROM exam_room WHERE organization_id = org_id AND name = '연동 테스트 A실';
    IF EXISTS (SELECT 1 FROM sensor_node WHERE node_uid IN ('OBS-B01','OBS-B02','OBS-B03','OBS-B04') AND organization_id <> org_id) THEN
        RAISE EXCEPTION 'OBS-B0x sensor UID already belongs to another organization';
    END IF;
    INSERT INTO sensor_node(organization_id, exam_room_id, node_uid, label, placement_json, capabilities_json, status)
    SELECT org_id, room_id, uid, label,
      '{"enabled":false,"reason":"실물 설치 위치 미입력"}'::jsonb,
      '{"schemaVersion":1,"boardModel":"XIAO ESP32-C3","boardRevision":null,"firmwareVersion":"node_ble-0.5.7-net","compiledIdfVersion":"v5.5","hardware":{"ble":true,"wifi24GHz":true,"wifi5GHz":false},"validated":{"bleAdvertisementScan":false,"wifi24GHzPromiscuous":false,"wifi5GHzPromiscuous":false,"ledIdentify":false},"fixtureOnly":false}'::jsonb,
      'UNKNOWN'
    FROM (VALUES ('OBS-B01','S1'),('OBS-B02','S2'),('OBS-B03','S3'),('OBS-B04','S4')) AS v(uid, label)
    ON CONFLICT (node_uid) DO NOTHING;
END $$;

SELECT node_uid, label, exam_room_id, status FROM sensor_node
WHERE node_uid IN ('OBS-B01','OBS-B02','OBS-B03','OBS-B04') ORDER BY node_uid;
COMMIT;
