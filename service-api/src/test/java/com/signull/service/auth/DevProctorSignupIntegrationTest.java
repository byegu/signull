package com.signull.service.auth;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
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

@Tag("integration")
@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "signull.dev-proctor.enabled=true", "auth.login.max-attempts=100",
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
        "auth.jwt.access-token-ttl=PT5M"
})
class DevProctorSignupIntegrationTest {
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
    void signsUpTestProctorWhoCanLoginToAssignedRoomOnly() throws Exception {
        assertThat(signup("가입감독관", "A").getStatusCode().value()).isEqualTo(409);
        provision();

        var created = signup(" 가입감독관 ", "B");
        assertThat(created.getStatusCode().value()).isEqualTo(201);
        assertThat(created.getHeaders().getCacheControl()).contains("no-store");
        var data = created.getBody().path("data");
        assertThat(data.path("name").asText()).isEqualTo("가입감독관");
        assertThat(data.path("accessCode").asText()).matches("[0-9A-F]{4}-[0-9A-F]{4}");
        String roomB = data.path("roomId").asText();
        String roomA = jdbc.queryForObject("SELECT exam_room_id::text FROM exam_room WHERE name = '연동 테스트 A실'", String.class);
        assertThat(roomB).isNotEqualTo(roomA);
        assertThat(jdbc.queryForObject("SELECT credential_hash FROM exam_operator WHERE name = '가입감독관'", String.class))
                .doesNotContain(data.path("accessCode").asText().replace("-", ""));

        var login = client.postForEntity(DevProctorLoginController.LOGIN_PATH,
                Map.of("name", "가입감독관", "accessCode", data.path("accessCode").asText()), JsonNode.class);
        assertThat(login.getStatusCode().value()).isEqualTo(200);
        String token = login.getBody().path("data").path("accessToken").asText();
        var me = get("/api/v1/me", token).getBody().path("data");
        assertThat(me.path("role").asText()).isEqualTo("PROCTOR");
        assertThat(me.path("roomIds").get(0).asText()).isEqualTo(roomB);
        assertThat(get("/api/v1/rooms/" + roomB, token).getStatusCode().value()).isEqualTo(200);
        assertThat(get("/api/v1/rooms/" + roomA, token).getStatusCode().value()).isEqualTo(403);

        assertThat(signup("가입감독관", "A").getStatusCode().value()).isEqualTo(409);
        assertThat(signup("테스트감독관01", "A").getStatusCode().value()).isEqualTo(409);
        assertThat(signup("가입감독관2", "C").getStatusCode().value()).isEqualTo(400);
        assertThat(signup(" ", "A").getStatusCode().value()).isEqualTo(400);
        // provision 재실행은 가입한 감독관을 건드리지 않는다
        provision();
        assertThat(client.postForEntity(DevProctorLoginController.LOGIN_PATH,
                Map.of("name", "가입감독관", "accessCode", data.path("accessCode").asText()), JsonNode.class)
                .getStatusCode().value()).isEqualTo(200);
    }

    private ResponseEntity<JsonNode> signup(String name, String room) {
        return client.postForEntity(DevProctorLoginController.SIGNUP_PATH, Map.of("name", name, "room", room), JsonNode.class);
    }

    private ResponseEntity<JsonNode> get(String path, String token) {
        var headers = new HttpHeaders();
        headers.setBearerAuth(token);
        return client.exchange(path, HttpMethod.GET, new HttpEntity<>(headers), JsonNode.class);
    }

    private void provision() throws Exception {
        var script = Path.of("..", "infra", "provision-dev-proctors.sql").toAbsolutePath().normalize();
        POSTGRES.copyFileToContainer(MountableFile.forHostPath(script), "/tmp/provision.sql");
        var result = POSTGRES.execInContainer("psql", "-XqAt", "-U", POSTGRES.getUsername(),
                "-d", POSTGRES.getDatabaseName(), "-f", "/tmp/provision.sql");
        assertThat(result.getExitCode()).withFailMessage(result.getStderr()).isZero();
    }
}
