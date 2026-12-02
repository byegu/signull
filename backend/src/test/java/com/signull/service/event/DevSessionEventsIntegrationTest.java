package com.signull.service.event;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
import com.signull.service.auth.DevProctorLoginController;
import java.nio.file.Path;
import java.util.Map;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.utility.MountableFile;

/**
 * 개발 서버용 "현재 교시 신호 다 지우기"가 그 세션의 사건과 조치만 지우고,
 * 다른 세션의 사건과 게이트웨이 원본 신호는 남기는지 확인합니다.
 */
@Tag("integration")
@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "signull.dev-proctor.enabled=true", "auth.login.max-attempts=100",
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
        "auth.jwt.access-token-ttl=PT5M"
})
class DevSessionEventsIntegrationTest {
    @Container
    static final PostgreSQLContainer<?> POSTGRES = new PostgreSQLContainer<>("postgres:16-alpine");

    @DynamicPropertySource
    static void database(DynamicPropertyRegistry properties) {
        properties.add("spring.datasource.url", POSTGRES::getJdbcUrl);
        properties.add("spring.datasource.username", POSTGRES::getUsername);
        properties.add("spring.datasource.password", POSTGRES::getPassword);
    }

    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;

    @Test
    void clearsOnlyThatSessionEventsAndActions() throws Exception {
        provision();
        var issued = client.postForEntity(DevProctorLoginController.SIGNUP_PATH, Map.of("name", "신호지우기감독관", "room", "A"), JsonNode.class)
                .getBody().path("data");
        String token = client.postForEntity(DevProctorLoginController.LOGIN_PATH,
                Map.of("name", "신호지우기감독관", "accessCode", issued.path("accessCode").asText()), JsonNode.class)
                .getBody().path("data").path("accessToken").asText();

        long mine = session("연동 테스트 A실");
        long other = session("연동 테스트 B실");
        long organization = jdbc.queryForObject("SELECT organization_id FROM exam_room WHERE name='연동 테스트 A실'", Long.class);
        long kept = event(other, "trk-other");
        long first = event(mine, "trk-1");
        long second = event(mine, "trk-2");
        action(first, organization, "HQ_ACK");
        action(first, organization, "RELAY");
        action(second, organization, "PROCTOR_ACK");
        action(kept, organization, "HQ_ACK");

        String path = DevSessionEventsController.PATH.replace("{sessionId}", Long.toString(mine));
        // 토큰 없이는 지울 수 없다
        assertThat(client.exchange(path, HttpMethod.DELETE, null, JsonNode.class).getStatusCode().value()).isEqualTo(401);

        var cleared = send(HttpMethod.DELETE, path, token);
        assertThat(cleared.getStatusCode().value()).isEqualTo(200);
        assertThat(cleared.getBody().path("data").path("deletedEvents").asInt()).isEqualTo(2);
        assertThat(cleared.getBody().path("data").path("deletedActions").asInt()).isEqualTo(3);

        assertThat(count("SELECT count(*) FROM detection_event WHERE session_id=" + mine)).isZero();
        assertThat(count("SELECT count(*) FROM event_action WHERE detection_event_id IN (" + first + "," + second + ")")).isZero();
        // 다른 고사실 세션의 사건과 조치는 그대로 남는다
        assertThat(count("SELECT count(*) FROM detection_event WHERE session_id=" + other)).isEqualTo(1);
        assertThat(count("SELECT count(*) FROM event_action WHERE detection_event_id=" + kept)).isEqualTo(1);
        // 세션 상태는 건드리지 않는다(되돌리기는 DevExamResetController 가 따로 한다)
        assertThat(jdbc.queryForObject("SELECT state FROM exam_room_session WHERE session_id=" + mine, String.class)).isEqualTo("PREPARING");

        // 지울 사건이 없으면 0을 돌려준다
        assertThat(send(HttpMethod.DELETE, path, token).getBody().path("data").path("deletedEvents").asInt()).isZero();
    }

    private long session(String roomName) {
        return jdbc.queryForObject("""
                SELECT s.session_id FROM exam_room_session s JOIN exam_room r ON r.exam_room_id=s.exam_room_id
                WHERE r.name=? ORDER BY s.session_id LIMIT 1""", Long.class, roomName);
    }

    private long event(long session, String sourceEventId) {
        return jdbc.queryForObject("""
                INSERT INTO detection_event(session_id,source_event_id,revision,signal_key,severity,status,analysis_json,first_observed_at,last_observed_at)
                VALUES (?,?,1,'ble:test','SUSPICIOUS','OPEN','{}'::jsonb,now(),now()) RETURNING detection_event_id
                """, Long.class, session, sourceEventId);
    }

    private void action(long event, long organization, String type) {
        jdbc.update("""
                INSERT INTO event_action(detection_event_id,request_id,action_type,recorder_organization_id,actor_json,acted_at,recorded_at)
                VALUES (?,gen_random_uuid(),?,?,'{}'::jsonb,now(),now())
                """, event, type, organization);
    }

    private int count(String sql) {
        return jdbc.queryForObject(sql, Integer.class);
    }

    private ResponseEntity<JsonNode> send(HttpMethod method, String path, String token) {
        var headers = new HttpHeaders();
        headers.setBearerAuth(token);
        return client.exchange(path, method, new HttpEntity<>(headers), JsonNode.class);
    }

    private void provision() throws Exception {
        var script = Path.of("..", "infra", "provision-dev-proctors.sql").toAbsolutePath().normalize();
        POSTGRES.copyFileToContainer(MountableFile.forHostPath(script), "/tmp/provision.sql");
        var result = POSTGRES.execInContainer("psql", "-XqAt", "-U", POSTGRES.getUsername(),
                "-d", POSTGRES.getDatabaseName(), "-f", "/tmp/provision.sql");
        assertThat(result.getExitCode()).withFailMessage(result.getStderr()).isZero();
    }
}
