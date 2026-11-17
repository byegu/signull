package com.signull.service.control;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
import com.signull.service.auth.DevProctorLoginController;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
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

/** 고사실 하나만 시작된 시험에서 감독관이 진행 중 교시를 알고, 개발용 되돌리기 뒤 다시 준비할 수 있는지 확인합니다. */
@Tag("integration")
@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "signull.dev-proctor.enabled=true", "auth.login.max-attempts=100",
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
        "auth.jwt.access-token-ttl=PT5M"
})
class DevExamResetIntegrationTest {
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
    void proctorSeesRunningPeriodAndResetsExamToBeforeStart() throws Exception {
        provision();
        var issued = client.postForEntity(DevProctorLoginController.SIGNUP_PATH, Map.of("name", "되돌리기감독관", "room", "A"), JsonNode.class)
                .getBody().path("data");
        String token = client.postForEntity(DevProctorLoginController.LOGIN_PATH,
                Map.of("name", "되돌리기감독관", "accessCode", issued.path("accessCode").asText()), JsonNode.class)
                .getBody().path("data").path("accessToken").asText();
        String examId = send(HttpMethod.GET, "/api/v1/me", token).getBody().path("data").path("examId").asText();
        String path = DevExamResetController.PATH.replace("{examId}", examId);

        // 다른 고사실(B실) 세션 하나만 시작된 상태. 교시 상태는 세션을 모아 정하므로 PREPARING 으로 남는다
        jdbc.update("""
                UPDATE exam_room_session s SET state='RUNNING',config_snapshot='{}'::jsonb,started_at=now(),version=version+1
                FROM exam_room r WHERE r.exam_room_id=s.exam_room_id AND r.name='연동 테스트 B실'
                """);
        assertThat(permissions(token)).doesNotContain("PREPARATION_WRITE");
        var period = send(HttpMethod.GET, "/api/v1/exams/" + examId, token).getBody().path("data").path("periods").get(0);
        assertThat(period.path("status").asText()).isEqualTo("PREPARING");
        assertThat(period.path("inProgress").asBoolean()).isTrue();

        assertThat(client.postForEntity(path, null, JsonNode.class).getStatusCode().value()).isEqualTo(401);
        var reset = send(HttpMethod.POST, path, token);
        assertThat(reset.getStatusCode().value()).isEqualTo(200);
        assertThat(reset.getBody().path("data").path("resetSessions").asInt()).isEqualTo(1);

        assertThat(jdbc.queryForObject("SELECT count(*) FROM exam_room_session WHERE state<>'PREPARING' OR config_snapshot IS NOT NULL OR started_at IS NOT NULL",
                Integer.class)).isZero();
        assertThat(permissions(token)).contains("PREPARATION_WRITE");
        assertThat(send(HttpMethod.GET, "/api/v1/exams/" + examId, token).getBody().path("data").path("periods").get(0)
                .path("inProgress").asBoolean()).isFalse();
        // 되돌릴 세션이 없으면 아무것도 바꾸지 않는다
        assertThat(send(HttpMethod.POST, path, token).getBody().path("data").path("resetSessions").asInt()).isZero();
    }

    private List<String> permissions(String token) {
        var list = new ArrayList<String>();
        send(HttpMethod.GET, "/api/v1/me", token).getBody().path("data").path("permissions").forEach(p -> list.add(p.asText()));
        return list;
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
