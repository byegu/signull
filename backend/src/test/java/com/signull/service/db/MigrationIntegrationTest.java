package com.signull.service.db;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

@Tag("integration")
@Testcontainers
class MigrationIntegrationTest {
    @Container
    static final PostgreSQLContainer<?> POSTGRES = new PostgreSQLContainer<>("postgres:16-alpine");

    private Flyway flyway;

    @BeforeEach
    void migrateFreshSchema() throws SQLException {
        try (var connection = connection(); var statement = connection.createStatement()) {
            statement.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public");
        }
        flyway = migration(false);
        flyway.migrate();
    }

    @Test
    void createsApprovedSchemaWithoutDevelopmentData() throws SQLException {
        assertThat(number("SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_name<>'flyway_schema_history'"))
                .isEqualTo(23);
        assertThat(number("SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND table_name<>'flyway_schema_history'"))
                .isEqualTo(210);
        assertThat(number("SELECT count(*) FROM organization")).isZero();
        assertThat(flyway.migrate().migrationsExecuted).isZero();
        flyway.validate();
    }

    @Test
    void developmentSeedCanRunAgainWithoutReplacingUserChanges() throws SQLException {
        migration(true).migrate();
        assertThat(number("SELECT count(*) FROM organization")).isEqualTo(1);
        assertThat(number("SELECT count(*) FROM exam_period")).isEqualTo(2);
        assertThat(number("SELECT count(*) FROM exam_room")).isEqualTo(2);
        assertThat(number("SELECT count(*) FROM exam_room_session")).isEqualTo(4);
        assertThat(number("SELECT count(*) FROM sensor_node")).isEqualTo(12);
        assertThat(number("SELECT count(*) FROM sensor_node WHERE exam_room_id IS NULL")).isEqualTo(4);
        assertThat(number("SELECT count(*) FROM sensor_node WHERE status='UNKNOWN' AND last_seen_at IS NULL")).isEqualTo(12);
        assertThat(number("SELECT count(*) FROM exam_room_session WHERE config_snapshot IS NULL")).isEqualTo(4);
        execute("UPDATE organization SET name='수정 유지' WHERE organization_id=1");
        // Checksum 변경 시 repeatable이 재실행되는 상황도 SQL을 직접 다시 적용해 검증합니다.
        rerunDevelopmentSeed();
        assertThat(number("SELECT count(*) FROM sensor_node")).isEqualTo(12);
        assertThat(number("SELECT count(*) FROM organization WHERE name='수정 유지'")).isEqualTo(1);
        assertThat(number("INSERT INTO organization(name,login_id,password_hash,created_at) VALUES ('추가','another','hash',now()) RETURNING organization_id"))
                .isGreaterThan(1);
    }

    @Test
    void developmentSeedUsesValidRealRoomModelAndMovesOldSyntheticGrid() throws Exception {
        migration(true).migrate();
        assertRealRoomModel();
        // 103호 seed 이전 합성 격자(TOP_LEFT)와 그 교실 밖 센서 위치가 남은 개발 DB를 흉내 냅니다.
        execute("UPDATE exam_room SET layout_json='{\"schemaVersion\":1,\"origin\":\"TOP_LEFT\",\"fixtureOnly\":true}' WHERE exam_room_id=1");
        execute("UPDATE sensor_node SET placement_json=placement_json||'{\"x\":7.5,\"y\":9.5}' WHERE sensor_node_id=4");
        execute("DELETE FROM exam_room_cloud");
        rerunDevelopmentSeed();
        assertRealRoomModel();
        // 사용자가 저장한 배치(FRONT_LEFT, fixtureOnly 없음)는 seed 재실행이 덮지 않습니다.
        execute("UPDATE exam_room SET layout_json=layout_json-'fixtureOnly' WHERE exam_room_id=2");
        rerunDevelopmentSeed();
        assertThat(number("SELECT count(*) FROM exam_room WHERE exam_room_id=2 AND layout_json ? 'fixtureOnly'")).isZero();
    }

    private void assertRealRoomModel() throws Exception {
        var json=new com.fasterxml.jackson.databind.ObjectMapper(); var validator=new com.signull.service.room.LayoutValidator();
        try (var connection=connection(); var statement=connection.createStatement();
             var rooms=statement.executeQuery("SELECT exam_room_id,layout_json::text FROM exam_room ORDER BY exam_room_id")) {
            while (rooms.next()) {
                var layout=json.readTree(rooms.getString(2));
                validator.validate(layout);
                assertThat(layout.path("seats").size()).isEqualTo(16);
                assertThat(layout.path("width").asDouble()).isEqualTo(7.41);
                try (var sensors=connection.createStatement().executeQuery("SELECT placement_json::text FROM sensor_node WHERE placement_json ? 'x' AND exam_room_id="+rooms.getLong(1))) {
                    while (sensors.next()) validator.validatePlacement(layout,json.readTree(sensors.getString(1)));
                }
            }
        }
        assertThat(number("SELECT count(*) FROM exam_room_cloud WHERE point_count=80000 AND octet_length(positions)=480000")).isEqualTo(2);
    }

    @Test
    void rejectsDuplicateBusinessKeysButKeepsRevokedAllowlistHistory() throws SQLException {
        migration(true).migrate();
        rejects("INSERT INTO exam_period(exam_id,period_no,name,scheduled_start,scheduled_end,status) SELECT exam_id,period_no,name,scheduled_start,scheduled_end,status FROM exam_period WHERE period_id=1", "23505");
        execute("INSERT INTO allowed_device(session_id,signal_key,signal_type,label,reason,actor_json,registered_at) VALUES (1,'key','BLE','AP','개발 테스트','{}',now())");
        rejects("INSERT INTO allowed_device(session_id,signal_key,signal_type,label,reason,actor_json,registered_at) VALUES (1,'key','BLE','AP','중복','{}',now())", "23505");
        execute("UPDATE allowed_device SET revoked_at=now() WHERE session_id=1");
        execute("INSERT INTO allowed_device(session_id,signal_key,signal_type,label,reason,actor_json,registered_at) VALUES (1,'key','BLE','AP','재허용','{}',now())");
        assertThat(number("SELECT count(*) FROM allowed_device")).isEqualTo(2);
    }

    @Test
    void enforcesPreparationVersionTimeAndForeignKeyConstraints() throws SQLException {
        migration(true).migrate();
        rejects("UPDATE exam_room_session SET state='READY' WHERE session_id=1", "23514");
        execute("UPDATE exam_room_session SET config_snapshot='{}',state='READY' WHERE session_id=1");
        rejects("UPDATE exam_room_session SET version=-1 WHERE session_id=1", "23514");
        rejects("UPDATE exam_period SET scheduled_end=scheduled_start WHERE period_id=1", "23514");
        rejects("UPDATE operator_room SET assigned_by=99999 WHERE assignment_id=1", "23503");
        rejects("UPDATE exam_operator SET role='ADMIN' WHERE operator_id=1", "23514");
        rejects("UPDATE exam_room SET layout_json='[]' WHERE exam_room_id=1", "23514");
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "UPDATE exam SET organization_id=2 WHERE exam_id=1",
            "UPDATE exam_room SET organization_id=2 WHERE exam_room_id=1",
            "UPDATE exam_period SET exam_id=2 WHERE period_id=1",
            "UPDATE exam_operator SET exam_id=2 WHERE operator_id=1",
            "UPDATE exam_room_session SET exam_room_id=3 WHERE session_id=1",
            "UPDATE operator_room SET operator_id=4 WHERE assignment_id=1",
            "UPDATE operator_room SET assigned_by=2 WHERE assignment_id=1",
            "UPDATE sensor_node SET organization_id=2 WHERE sensor_node_id=1"
    })
    void refusesDevelopmentSeedWhenReservedIdsBelongToDifferentParents(String change) throws SQLException {
        migration(true).migrate();
        execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (2,'다른 기관','other-org','hash')");
        execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (2,2,'다른 시험',CURRENT_DATE,'PREPARING')");
        execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (3,2,'다른 고사실','{}')");
        execute(change);
        assertThatThrownBy(this::rerunDevelopmentSeed).isInstanceOf(SQLException.class)
                .hasMessageContaining("Development seed");
    }

    @Test void upgradesOccupiedV1WithoutRewritingExistingSessionJson() throws SQLException {
        execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public");
        Flyway.configure().dataSource(POSTGRES.getJdbcUrl(),POSTGRES.getUsername(),POSTGRES.getPassword()).locations("classpath:db/migration").target("1").load().migrate();
        rerunDevelopmentSeed();execute("UPDATE exam_room_session SET control_json='{\"keep\":true}',baseline_json='{\"legacy\":true}' WHERE session_id=1");
        assertThat(migration(false).migrate().migrationsExecuted).isEqualTo(8);
        assertThat(number("SELECT count(*) FROM exam_room_session WHERE session_id=1 AND control_json='{\"keep\":true}'")).isEqualTo(1);
        // V8: 기준선 컬럼은 지워지고 다른 세션 기록은 그대로 남는다 (S15P31B104-223)
        assertThat(number("SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND column_name IN ('baseline_json','prior_baseline_json')")).isZero();
        assertThat(number("SELECT count(*) FROM period_control_request")).isZero();
        // V9: 센서 수신 묶음별 줄 수 세기용 인덱스 (S15P31B104-228)
        assertThat(number("SELECT count(*) FROM pg_index WHERE indexrelid='ix_sensor_ingest_message_batch'::regclass AND indisvalid")).isEqualTo(1);migration(false).validate();
    }

    @Test void upgradesV3WithoutRewritingExistingOperatorAcknowledgement() throws SQLException {
        execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public");
        Flyway.configure().dataSource(POSTGRES.getJdbcUrl(),POSTGRES.getUsername(),POSTGRES.getPassword()).locations("classpath:db/migration").target("3").load().migrate();
        rerunDevelopmentSeed();
        execute("INSERT INTO detection_event(session_id,source_event_id,revision,signal_key,severity,status,analysis_json,first_observed_at,last_observed_at) VALUES(1,'upgrade',1,'fixture','INFO','OPEN','{}',now(),now())");
        execute("INSERT INTO event_action(detection_event_id,request_id,action_type,recorder_operator_id,actor_json,note,acted_at,recorded_at) VALUES(1,'d4c0d714-7852-4e9c-99d4-4db6bda1253c','HQ_ACK',1,'{\"schemaVersion\":1,\"keep\":true}','보존',now(),now())");
        assertThat(migration(false).migrate().migrationsExecuted).isEqualTo(6);
        assertThat(number("SELECT count(*) FROM event_action WHERE recorder_operator_id=1 AND recorder_organization_id IS NULL AND actor_json='{\"schemaVersion\":1,\"keep\":true}' AND note='보존'")).isEqualTo(1);
        // V7: 기존 HQ_ACK 기록은 그대로 두고 감독관 확인(PROCTOR_ACK)도 저장할 수 있다
        execute("INSERT INTO event_action(detection_event_id,request_id,action_type,recorder_operator_id,actor_json,acted_at,recorded_at) VALUES(1,'6f0d1c2a-3b4e-4f5a-8b6c-7d8e9f0a1b2c','PROCTOR_ACK',1,'{\"schemaVersion\":1}',now(),now())");
        assertThat(number("SELECT count(*) FROM event_action WHERE action_type IN ('HQ_ACK','PROCTOR_ACK')")).isEqualTo(2);
        rejects("UPDATE event_action SET recorder_organization_id=1", "23514");
        migration(false).validate();
    }

    private void rerunDevelopmentSeed() throws SQLException {
        try (var resource = getClass().getResourceAsStream("/db/devmigration/R__development_seed.sql");
             var connection = connection(); var statement = connection.createStatement()) {
            var script = new String(resource.readAllBytes(), java.nio.charset.StandardCharsets.UTF_8);
            statement.execute(script);
        } catch (java.io.IOException exception) {
            throw new IllegalStateException(exception);
        }
    }

    private Flyway migration(boolean development) {
        return Flyway.configure().dataSource(POSTGRES.getJdbcUrl(), POSTGRES.getUsername(), POSTGRES.getPassword())
                .locations(development ? new String[]{"classpath:db/migration", "classpath:db/devmigration"} : new String[]{"classpath:db/migration"})
                .cleanDisabled(true).load();
    }

    private Connection connection() throws SQLException {
        return DriverManager.getConnection(POSTGRES.getJdbcUrl(), POSTGRES.getUsername(), POSTGRES.getPassword());
    }

    private void execute(String sql) throws SQLException {
        try (var connection = connection(); var statement = connection.createStatement()) { statement.execute(sql); }
    }

    private long number(String sql) throws SQLException {
        try (var connection = connection(); var statement = connection.createStatement(); var result = statement.executeQuery(sql)) {
            result.next();
            return result.getLong(1);
        }
    }

    private void rejects(String sql, String sqlState) {
        assertThatThrownBy(() -> execute(sql)).isInstanceOf(SQLException.class)
                .satisfies(error -> assertThat(((SQLException) error).getSQLState()).isEqualTo(sqlState));
    }
}
