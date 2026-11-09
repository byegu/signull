-- 전용 개발 DB에서만 수동 실행합니다. 출력은 권한이 제한된 파일에 저장합니다.
\set ON_ERROR_STOP on
BEGIN;
DO $$ BEGIN PERFORM pg_advisory_xact_lock(315104145); END $$;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

INSERT INTO organization(name, login_id, password_hash)
VALUES ('감독관 연동 테스트 기관', 'signull-proctor-test',
        crypt(encode(gen_random_bytes(32), 'hex'), gen_salt('bf', 10)))
ON CONFLICT (login_id) DO NOTHING;

DO $$
DECLARE
    org_id bigint;
    test_exam_id bigint;
    test_period_id bigint;
    room_id bigint;
    room_name text;
BEGIN
    SELECT organization_id INTO STRICT org_id FROM organization
      WHERE login_id = 'signull-proctor-test' AND name = '감독관 연동 테스트 기관';
    INSERT INTO exam(organization_id, name, exam_date, status)
    SELECT org_id, '감독관 API 연동 시험', CURRENT_DATE, 'PREPARING'
    WHERE NOT EXISTS (SELECT 1 FROM exam WHERE organization_id = org_id AND name = '감독관 API 연동 시험');
    SELECT exam_id INTO STRICT test_exam_id FROM exam
      WHERE organization_id = org_id AND name = '감독관 API 연동 시험';

    INSERT INTO exam_period(exam_id, period_no, name, scheduled_start, scheduled_end, status)
    VALUES (test_exam_id, 1, '1교시', now(), now() + interval '1 hour', 'PREPARING')
    ON CONFLICT (exam_id, period_no) DO NOTHING;
    SELECT period_id INTO STRICT test_period_id FROM exam_period WHERE exam_id = test_exam_id AND period_no = 1;

    FOREACH room_name IN ARRAY ARRAY['연동 테스트 A실', '연동 테스트 B실'] LOOP
        INSERT INTO exam_room(organization_id, name, layout_json)
        SELECT org_id, room_name,
          '{"schemaVersion":1,"unit":"m","origin":"FRONT_LEFT","width":8,"depth":10,"height":3,"boundary":[[0,0],[8,0],[8,10],[0,10]],"objects":[],"seats":[{"id":"seat-1","label":"1","x":2,"y":2}],"zones":[]}'::jsonb
        WHERE NOT EXISTS (SELECT 1 FROM exam_room WHERE organization_id = org_id AND name = room_name);
        SELECT exam_room_id INTO STRICT room_id FROM exam_room WHERE organization_id = org_id AND name = room_name;
        INSERT INTO exam_room_session(period_id, exam_room_id, state, data_kind)
        VALUES (test_period_id, room_id, 'PREPARING', 'SYNTHETIC')
        ON CONFLICT (period_id, exam_room_id) DO NOTHING;
    END LOOP;
END $$;

CREATE TEMP TABLE issued_proctors AS
SELECT n, '테스트감독관' || lpad(n::text, 2, '0') AS name,
       upper(encode(gen_random_bytes(4), 'hex')) AS code,
       extract(epoch FROM now() + interval '7 days')::bigint AS expires_at,
       gen_random_uuid() AS credential_version,
       e.exam_id, g.organization_id, r.exam_room_id
FROM generate_series(1, 12) AS n
CROSS JOIN organization g
JOIN exam e ON e.organization_id = g.organization_id AND e.name = '감독관 API 연동 시험'
JOIN exam_room r ON r.organization_id = g.organization_id
WHERE g.login_id = 'signull-proctor-test'
  AND r.name = CASE WHEN n <= 6 THEN '연동 테스트 A실' ELSE '연동 테스트 B실' END;

ALTER TABLE issued_proctors ADD UNIQUE (code);
INSERT INTO exam_operator(exam_id, name, role)
SELECT i.exam_id, i.name, 'PROCTOR' FROM issued_proctors i
WHERE NOT EXISTS (SELECT 1 FROM exam_operator o WHERE o.exam_id = i.exam_id AND o.name = i.name);

DO $$
BEGIN
    IF (SELECT count(*) FROM issued_proctors) <> 12 OR EXISTS (
        SELECT 1 FROM issued_proctors i
        LEFT JOIN exam_operator o ON o.exam_id = i.exam_id AND o.name = i.name
        GROUP BY i.n
        HAVING count(o.operator_id) <> 1 OR bool_or(o.role <> 'PROCTOR' OR o.access_policy_json <> '{}'::jsonb)
    ) THEN
        RAISE EXCEPTION '감독관 테스트 데이터가 예상과 일치하지 않습니다.';
    END IF;
END $$;

UPDATE exam_operator o
SET credential_hash = 'dev-proctor:' || i.expires_at || ':' || i.credential_version || ':' || crypt(i.code, gen_salt('bf', 10))
FROM issued_proctors i WHERE o.exam_id = i.exam_id AND o.name = i.name;

INSERT INTO operator_room(operator_id, exam_room_id, assigned_by)
SELECT o.operator_id, i.exam_room_id, i.organization_id
FROM issued_proctors i JOIN exam_operator o ON o.exam_id = i.exam_id AND o.name = i.name
ON CONFLICT (operator_id, exam_room_id)
DO UPDATE SET assigned_by = excluded.assigned_by, validity_json = '{}'::jsonb;

DELETE FROM operator_room a USING issued_proctors i, exam_operator o
WHERE o.exam_id = i.exam_id AND o.name = i.name AND a.operator_id = o.operator_id
  AND a.exam_room_id <> i.exam_room_id;

COMMIT;

SELECT name, code, exam_room_id, to_timestamp(expires_at) AS expires_at
FROM issued_proctors ORDER BY n;
