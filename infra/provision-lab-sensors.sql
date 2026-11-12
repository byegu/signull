-- 실험실 센서 장부를 개발 DB 에 맞춥니다 (S15P31B104-197). 전용 개발 DB에서만 수동 실행합니다.
-- 실행: psql -v room='수능 제1고사실' -f infra/provision-lab-sensors.sql   (고사실 이름은 DB 에 하나만 있어야 함)
--
-- 장부(2026-11-12 사용자 확인): 받침 S1, S2 … 마다 센서 두 대. 라벨 = 종류 + 받침 번호
--   BLE   OBS-B0k (XIAO ESP32-C3, node_ble, Wi-Fi UDP 업링크)      → 라벨 Bk
--   Wi-Fi OBS-W0k (ESP32-C5, node_wifi, BLE 게이트웨이 업링크)     → 라벨 Wk
-- 화면(installNo)은 라벨 숫자를 받침 번호로 읽어 Bk·Wk 를 같은 받침으로 묶는다.
-- nodeUid = 실험실 observer_id (MAC 원문 아님). node_uid 는 DB 전체에서 하나라 이미 있으면 새로 만들지 않고 지정 고사실로 옮긴다.
--   DB 에 있는 장부 보드(OBS-B0n·OBS-W0n)는 모두 지정 고사실로, 없는 받침 1~4 보드는 새로 등록한다.
-- 지정 고사실에 있던 장부 밖 센서(<센서1 ID>·DEMO 등)는 지우지 않고 고사실에서만 뺀다(장애 이력 보존).
--   그 센서에 저장된 설치 좌표가 있고 같은 받침 번호의 장부 보드에 좌표가 없으면 좌표를 넘겨 준다(같은 받침 = 같은 자리).
-- 다른 고사실에서 옮겨 온 보드의 예전 좌표는 그 고사실 기준이라 지운다.
-- 확정 구성·기준선이 있는 고사실(SensorService.requireMutable 과 같은 조건)이 걸리면 아무것도 바꾸지 않고 중단한다.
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
    kind text;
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

    IF EXISTS (
        SELECT 1 FROM exam_room_session s JOIN exam_period ep ON ep.period_id = s.period_id JOIN exam e ON e.exam_id = ep.exam_id
        WHERE s.exam_room_id IN (SELECT target_room UNION SELECT exam_room_id FROM sensor_node
                                 WHERE node_uid ~ '^OBS-[BW]0[1-9]$' AND exam_room_id IS NOT NULL)
          AND (s.state IN ('READY','STARTING','RUNNING','STOPPING') OR ep.status IN ('READY','STARTING','RUNNING','STOPPING')
               OR e.status = 'RUNNING' OR (s.state = 'PREPARING' AND (s.config_snapshot IS NOT NULL OR s.baseline_json IS NOT NULL)))) THEN
        RAISE EXCEPTION '확정 구성·기준선이 있는 고사실이 있어 센서를 옮길 수 없습니다';
    END IF;

    -- 1) DB 에 있는 장부 보드: 지정 고사실, 라벨 Bk·Wk
    UPDATE sensor_node SET organization_id = target_org,
           label = substr(node_uid, 5, 1) || substr(node_uid, 6)::int,
           capabilities_json = CASE WHEN substr(node_uid, 5, 1) = 'B' THEN c3 ELSE c5 END,
           placement_json = CASE WHEN exam_room_id IS NOT DISTINCT FROM target_room THEN placement_json ELSE unplaced END,
           exam_room_id = target_room
    WHERE node_uid ~ '^OBS-[BW]0[1-9]$';

    -- 2) 받침 1~4 의 빠진 보드는 새로 등록
    FOR k IN 1..4 LOOP
        FOREACH kind IN ARRAY ARRAY['B','W'] LOOP
            uid := 'OBS-' || kind || '0' || k;
            IF NOT EXISTS (SELECT 1 FROM sensor_node WHERE node_uid = uid) THEN
                INSERT INTO sensor_node(organization_id, exam_room_id, node_uid, label, placement_json, capabilities_json, status)
                VALUES (target_org, target_room, uid, kind || k, unplaced, CASE WHEN kind = 'B' THEN c3 ELSE c5 END, 'UNKNOWN');
            END IF;
        END LOOP;
    END LOOP;

    -- 3) 장부 밖 센서: 좌표는 같은 받침의 좌표 없는 장부 보드로 넘기고, 고사실에서 뺀다
    FOR found IN SELECT sensor_node_id, node_uid, label, placement_json,
                        (regexp_match(label, '^\s*(?:[SsBbWw]|센서)?\s*0*([1-9][0-9]*)\s*$'))[1]::int AS stand
                 FROM sensor_node WHERE exam_room_id = target_room AND node_uid !~ '^OBS-[BW]0[1-9]$' LOOP
        IF found.stand IS NOT NULL AND found.placement_json ? 'x' AND found.placement_json ? 'y' THEN
            UPDATE sensor_node SET placement_json = found.placement_json - 'reason'
            WHERE exam_room_id = target_room AND node_uid IN ('OBS-B0' || found.stand, 'OBS-W0' || found.stand)
              AND NOT (placement_json ? 'x');
        END IF;
        RAISE NOTICE '장부 밖 센서를 고사실에서 뺌: % (%)', found.node_uid, found.label;
        UPDATE sensor_node SET exam_room_id = NULL, placement_json = '{"enabled":false,"reason":"장부 정리로 고사실에서 뺌"}'
        WHERE sensor_node_id = found.sensor_node_id;
    END LOOP;
END $$;

SELECT n.node_uid, n.label, r.name AS room, n.placement_json ? 'x' AS has_position, n.status
FROM sensor_node n LEFT JOIN exam_room r ON r.exam_room_id = n.exam_room_id
WHERE n.node_uid ~ '^OBS-[BW]0[1-9]$' OR n.exam_room_id = (SELECT exam_room_id FROM exam_room WHERE name = current_setting('signull.lab_room'))
ORDER BY NULLIF(regexp_replace(n.label, '\D', '', 'g'), '')::int NULLS LAST, n.label;
COMMIT;
