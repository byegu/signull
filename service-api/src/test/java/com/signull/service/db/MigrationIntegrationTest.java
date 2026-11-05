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
                .isEqualTo(17);
        assertThat(number("SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND table_name<>'flyway_schema_history'"))
                .isEqualTo(154);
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
        assertThat(number("SELECT count(*) FROM exam_room_session WHERE config_snapshot IS NULL AND baseline_json IS NULL")).isEqualTo(4);
        execute("UPDATE organization SET name='수정 유지' WHERE organization_id=1");
        // Checksum 변경 시 repeatable이 재실행되는 상황도 SQL을 직접 다시 적용해 검증합니다.
        rerunDevelopmentSeed();
        assertThat(number("SELECT count(*) FROM sensor_node")).isEqualTo(12);
        assertThat(number("SELECT count(*) FROM organization WHERE name='수정 유지'")).isEqualTo(1);
        assertThat(number("INSERT INTO organization(name,login_id,password_hash,created_at) VALUES ('추가','another','hash',now()) RETURNING organization_id"))
                .isGreaterThan(1);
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
        assertThat(migration(false).migrate().migrationsExecuted).isEqualTo(1);
        assertThat(number("SELECT count(*) FROM exam_room_session WHERE session_id=1 AND control_json='{\"keep\":true}' AND baseline_json='{\"legacy\":true}'")).isEqualTo(1);
        assertThat(number("SELECT count(*) FROM period_control_request")).isZero();migration(false).validate();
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
