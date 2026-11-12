-- 실험실 센서 장부를 개발 DB 에 맞춥니다 (S15P31B104-197). 전용 개발 DB에서만 수동 실행합니다.
-- 실행: psql -v room='수능 제2고사실' -f infra/provision-lab-sensors.sql   (고사실 이름은 DB 에 하나만 있어야 함)
--
-- 장부(2026-11-12 사용자 확인): 받침 S1~S4 마다 센서 두 대
--   BLE  OBS-B0k (XIAO ESP32-C3, node_ble, Wi-Fi UDP 업링크) → 라벨 Sk-B, 지정 고사실에 설치
--   Wi-Fi OBS-W0k (ESP32-C5, node_wifi, BLE 게이트웨이 업링크) → 라벨 Sk-W, 기관 재고(고사실 미배정)
--     와이파이 센서는 현장 노트북 프로그램이 아직 받지 못해 고사실에 넣으면 늘 '확인 필요'로 남는다. 쓸 때 화면에서 배치한다.
-- 장부의 나머지 보드(OBS-B05·B06, OBS-W05 등 이미 DB 에 있는 것만)는 같은 규칙 라벨(S5-B 등)로 바꾸고 기관 재고로 둔다(새로 만들지 않음).
-- nodeUid = 실험실 observer_id (MAC 원문 아님). node_uid 는 DB 전체에서 하나라 이미 있으면 새로 만들지 않고 옮긴다.
-- 지정 고사실에 있던 장부 밖 센서는 지우지 않고 고사실에서만 뺀다(장애 이력 보존).
-- 고사실을 옮기면 예전 설치 좌표는 그 고사실 기준이라 지우고 '실물 설치 위치 미입력'으로 둔다.
-- 확정 구성·기준선이 있는 고사실(SensorService.requireMutable 과 같은 조건)은 건드리지 않고 중단한다.
\set ON_ERROR_STOP on
BEGIN;
SELECT set_config('signull.lab_room', :'room', true);
DO $$ BEGIN PERFORM pg_advisory_xact_lock(315104197); END $$;

DO $$
DECLARE
    room_name text := current_setting('signull.lab_room');
    target_room bigint;
    target_org bigint;
    k int;
    uid text;
    found record;
    unplaced constant jsonb := '{"enabled":false,"reason":"실물 설치 위치 미입력"}';
    c3 constant jsonb := '{"schemaVersion":1,"boardModel":"XIAO ESP32-C3","boardRevision":null,"firmwareVersion":"node_ble-0.5.7-net","compiledIdfVersion":"v5.5","hardware":{"ble":true,"wifi24GHz":true,"wifi5GHz":false},"validated":{"bleAdvertisementScan":false,"wifi24GHzPromiscuous":false,"wifi5GHzPromiscuous":false,"ledIdentify":false},"fixtureOnly":false}';
    c5 constant jsonb := '{"schemaVersion":1,"boardModel":"ESP32-C5","boardRevision":null,"firmwareVersion":"node_wifi-0.5.2-ble","compiledIdfVersion":"v5.5","hardware":{"ble":true,"wifi24GHz":true,"wifi5GHz":true},"validated":{"bleAdvertisementScan":false,"wifi24GHzPromiscuous":false,"wifi5GHzPromiscuous":false,"ledIdentify":false},"fixtureOnly":false}';
BEGIN
    IF (SELECT count(*) FROM exam_room WHERE name = room_name) <> 1 THEN
        RAISE EXCEPTION '고사실 "%" 이 DB 에 정확히 하나가 아닙니다 (%개)', room_name, (SELECT count(*) FROM exam_room WHERE name = room_name);
    END IF;
    SELECT exam_room_id, organization_id INTO STRICT target_room, target_org FROM exam_room WHERE name = room_name;

    -- 바뀔 고사실(지정 고사실 + 장부 센서가 지금 있는 고사실)이 확정 구성·기준선 상태면 중단
    IF EXISTS (
        SELECT 1 FROM exam_room_session s JOIN exam_period ep ON ep.period_id = s.period_id JOIN exam e ON e.exam_id = ep.exam_id
        WHERE s.exam_room_id IN (SELECT target_room UNION SELECT exam_room_id FROM sensor_node
                                 WHERE node_uid ~ '^OBS-[BW]0[1-9]$' AND exam_room_id IS NOT NULL)
          AND (s.state IN ('READY','STARTING','RUNNING','STOPPING') OR ep.status IN ('READY','STARTING','RUNNING','STOPPING')
               OR e.status = 'RUNNING' OR (s.state = 'PREPARING' AND (s.config_snapshot IS NOT NULL OR s.baseline_json IS NOT NULL)))) THEN
        RAISE EXCEPTION '확정 구성·기준선이 있는 고사실이 있어 센서를 옮길 수 없습니다';
    END IF;

    -- 1) 지정 고사실의 장부 밖 센서는 고사실에서만 뺀다
    FOR found IN SELECT sensor_node_id, node_uid, label FROM sensor_node
                 WHERE exam_room_id = target_room AND node_uid !~ '^OBS-B0[1-4]$' LOOP
        RAISE NOTICE '장부 밖 센서를 고사실에서 뺌: % (%)', found.node_uid, found.label;
        UPDATE sensor_node SET exam_room_id = NULL, placement_json = '{"enabled":false,"reason":"장부 정리로 고사실에서 뺌"}'
        WHERE sensor_node_id = found.sensor_node_id;
    END LOOP;

    FOR k IN 1..4 LOOP
        -- 2) BLE 센서: 지정 고사실, 라벨 Sk-B
        uid := 'OBS-B0' || k;
        UPDATE sensor_node SET organization_id = target_org, label = 'S' || k || '-B', capabilities_json = c3,
               placement_json = CASE WHEN exam_room_id IS NOT DISTINCT FROM target_room THEN placement_json ELSE unplaced END,
               exam_room_id = target_room
        WHERE node_uid = uid;
        IF NOT FOUND THEN
            INSERT INTO sensor_node(organization_id, exam_room_id, node_uid, label, placement_json, capabilities_json, status)
            VALUES (target_org, target_room, uid, 'S' || k || '-B', unplaced, c3, 'UNKNOWN');
        END IF;

        -- 3) 와이파이 센서: 같은 기관 재고, 라벨 Sk-W
        uid := 'OBS-W0' || k;
        UPDATE sensor_node SET organization_id = target_org, label = 'S' || k || '-W', capabilities_json = c5,
               placement_json = CASE WHEN exam_room_id IS NULL THEN placement_json ELSE '{"enabled":false,"reason":"예비 노드: 미배정"}' END,
               exam_room_id = NULL
        WHERE node_uid = uid;
        IF NOT FOUND THEN
            INSERT INTO sensor_node(organization_id, exam_room_id, node_uid, label, placement_json, capabilities_json, status)
            VALUES (target_org, NULL, uid, 'S' || k || '-W', '{"enabled":false,"reason":"예비 노드: 미배정"}', c5, 'UNKNOWN');
        END IF;
    END LOOP;

    -- 4) 받침 S1~S4 밖의 장부 보드: 라벨만 규칙대로, 기관 재고
    UPDATE sensor_node SET organization_id = target_org,
           label = 'S' || substr(node_uid, 6)::int || '-' || substr(node_uid, 5, 1),
           placement_json = CASE WHEN exam_room_id IS NULL THEN placement_json ELSE '{"enabled":false,"reason":"예비 노드: 미배정"}' END,
           exam_room_id = NULL
    WHERE node_uid ~ '^OBS-[BW]0[5-9]$';
END $$;

SELECT n.node_uid, n.label, r.name AS room, o.name AS org, n.status
FROM sensor_node n JOIN organization o ON o.organization_id = n.organization_id
LEFT JOIN exam_room r ON r.exam_room_id = n.exam_room_id
WHERE n.node_uid ~ '^OBS-[BW]0[1-9]$' ORDER BY n.label;
COMMIT;
