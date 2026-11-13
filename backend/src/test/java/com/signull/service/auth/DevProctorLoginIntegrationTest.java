package com.signull.service.auth;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
import com.signull.service.room.LayoutValidator;
import java.nio.file.Path;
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

@Tag("integration")
@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "signull.dev-proctor.enabled=true", "auth.login.max-attempts=100",
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
        "auth.jwt.access-token-ttl=PT5M"
})
class DevProctorLoginIntegrationTest {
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
    @Autowired LayoutValidator layoutValidator;

    @Test
    void provisionsTwelveDistinctAccountsAndUsesCurrentRoomAssignments() throws Exception {
        assertThat(jdbc.queryForObject("SELECT count(*) FROM organization", Long.class)).isZero();
        var batch = issue();
        assertThat(batch).hasSize(12);
        assertThat(batch.stream().map(row -> row[1]).distinct().count()).isEqualTo(12);
        var first = batch.getFirst();
        var last = batch.getLast();
        var firstToken = token(first);
        var lastToken = token(last);
        for (var row : batch) {
            String token = token(row);
            var me = get("/api/v1/me", token);
            assertThat(me.getStatusCode().value()).isEqualTo(200);
            var data = me.getBody().path("data");
            assertThat(data.path("role").asText()).isEqualTo("PROCTOR");
            assertThat(data.path("organizationName").asText()).isEqualTo("감독관 연동 테스트 기관");
            assertThat(data.path("roomIds").size()).isEqualTo(1);
            assertThat(data.path("roomIds").get(0).asText()).isEqualTo(row[2]);
        }
        // 정식 감독관 로그인 경로도 개발 계정의 8자리 코드를 받는다 (FE는 이 경로 하나만 쓴다)
        var unified = client.postForEntity("/api/v1/auth/proctor/login", Map.of("name", first[0], "personalCode", first[1]), JsonNode.class);
        assertThat(unified.getStatusCode().value()).isEqualTo(200);
        assertThat(get("/api/v1/me", unified.getBody().path("data").path("accessToken").asText()).getBody().path("data").path("roomIds").get(0).asText()).isEqualTo(first[2]);
        assertThat(client.postForEntity("/api/v1/auth/proctor/login", Map.of("name", first[0], "personalCode", last[1]), JsonNode.class).getStatusCode().value()).isEqualTo(401);
        // 개발 DB에서 시험 이름을 바꾸거나 감독관을 다른 시험으로 옮겨도 발급받은 코드는 그대로 통한다
        jdbc.update("UPDATE exam SET name = '이름 바꾼 테스트 시험' WHERE name = '감독관 API 연동 시험'");
        jdbc.update("""
                INSERT INTO exam(organization_id, name, exam_date, status)
                SELECT organization_id, '옮겨 간 테스트 시험', exam_date, status FROM exam WHERE name = '이름 바꾼 테스트 시험'
                """);
        jdbc.update("UPDATE exam_operator SET exam_id = (SELECT exam_id FROM exam WHERE name = '옮겨 간 테스트 시험') WHERE name = ?", first[0]);
        assertThat(get("/api/v1/me", token(first)).getBody().path("data").path("roomIds").get(0).asText()).isEqualTo(first[2]);
        assertThat(get("/api/v1/me", token(last)).getStatusCode().value()).isEqualTo(200);
        jdbc.update("UPDATE exam_operator SET exam_id = (SELECT exam_id FROM exam WHERE name = '이름 바꾼 테스트 시험') WHERE name = ?", first[0]);
        jdbc.update("DELETE FROM exam WHERE name = '옮겨 간 테스트 시험'");
        jdbc.update("UPDATE exam SET name = '감독관 API 연동 시험' WHERE name = '이름 바꾼 테스트 시험'");

        var assignedRoom = get("/api/v1/rooms/" + first[2], firstToken);
        assertThat(assignedRoom.getStatusCode().value()).isEqualTo(200);
        layoutValidator.validate(assignedRoom.getBody().path("data").path("layout"));
        assertThat(get("/api/v1/rooms/" + last[2], firstToken).getStatusCode().value()).isEqualTo(403);
        assertThat(get("/api/v1/rooms/" + last[2], lastToken).getStatusCode().value()).isEqualTo(200);
        assertThat(login(first[0], last[1]).getStatusCode().value()).isEqualTo(401);
        assertThat(login("제1고사실 감독관", first[1]).getStatusCode().value()).isEqualTo(401);
        assertThat(login(first[0], "bad").getStatusCode().value()).isEqualTo(400);
        jdbc.update("""
                UPDATE exam_operator SET credential_hash = regexp_replace(credential_hash, '^dev-proctor:[0-9]+:', 'dev-proctor:1:')
                WHERE name = ?
                """, last[0]);
        assertThat(login(last[0], last[1]).getStatusCode().value()).isEqualTo(401);
        assertThat(get("/api/v1/me", lastToken).getStatusCode().value()).isEqualTo(401);

        var rotated = issue();
        assertThat(rotated).hasSize(12);
        assertThat(rotated.getFirst()[2]).isEqualTo(first[2]);
        assertThat(login(first[0], first[1]).getStatusCode().value()).isEqualTo(401);
        assertThat(get("/api/v1/me", firstToken).getStatusCode().value()).isEqualTo(401);
        var newToken = token(rotated.getFirst());
        jdbc.update("""
                DELETE FROM operator_room WHERE operator_id IN
                (SELECT operator_id FROM exam_operator WHERE name = ?)
                """, first[0]);
        assertThat(get("/api/v1/rooms/" + first[2], newToken).getStatusCode().value()).isEqualTo(403);
    }

    private List<String[]> issue() throws Exception {
        var script = Path.of("..", "infra", "provision-dev-proctors.sql").toAbsolutePath().normalize();
        POSTGRES.copyFileToContainer(MountableFile.forHostPath(script), "/tmp/provision.sql");
        var result = POSTGRES.execInContainer("psql", "-XqAt", "-F", "\t", "-U", POSTGRES.getUsername(),
                "-d", POSTGRES.getDatabaseName(), "-f", "/tmp/provision.sql");
        assertThat(result.getExitCode()).withFailMessage(result.getStderr()).isZero();
        return result.getStdout().lines().filter(line -> !line.isBlank()).map(line -> line.split("\t")).toList();
    }

    private ResponseEntity<JsonNode> login(String name, String code) {
        return client.postForEntity("/api/v1/auth/dev/proctor/login", Map.of("name", name, "accessCode", code), JsonNode.class);
    }

    private String token(String[] row) {
        var response = login(row[0], row[1]);
        assertThat(response.getStatusCode().value()).isEqualTo(200);
        assertThat(response.getHeaders().getCacheControl()).contains("no-store");
        return response.getBody().path("data").path("accessToken").asText();
    }

    private ResponseEntity<JsonNode> get(String path, String token) {
        var headers = new HttpHeaders();
        headers.setBearerAuth(token);
        return client.exchange(path, HttpMethod.GET, new HttpEntity<>(headers), JsonNode.class);
    }
}
