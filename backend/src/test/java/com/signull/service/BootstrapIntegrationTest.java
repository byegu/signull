package com.signull.service;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.UUID;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.core.env.Environment;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

@Tag("integration")
@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
        "auth.jwt.access-token-ttl=PT5M"
})
class BootstrapIntegrationTest {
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
    @Autowired Environment environment;

    @Test
    void healthIsAvailableWithoutExposingDatabaseDetails() {
        var response = client.getForEntity("/actuator/health", JsonNode.class);
        assertThat(response.getStatusCode().value()).isEqualTo(200);
        assertThat(response.getBody().path("status").asText()).isEqualTo("UP");
        assertThat(response.getBody().has("components")).isFalse();
        assertThat(client.getForEntity("/actuator/health/readiness", JsonNode.class).getStatusCode().value()).isEqualTo(200);
    }

    @Test
    void unimplementedBusinessAndManagementEndpointsRemainClosed() {
        for (String path : new String[]{"/api/v1/exams", "/internal/v1/events", "/actuator/env"}) {
            var response = client.getForEntity(path, JsonNode.class);
            assertThat(response.getStatusCode().value()).isEqualTo(401);
            assertThat(response.getBody().path("error").path("code").asText()).isEqualTo("AUTH_REQUIRED");
            var requestId = response.getBody().path("meta").path("requestId").asText();
            assertThat(UUID.fromString(requestId)).isNotNull();
            assertThat(response.getHeaders().getFirst("X-Request-ID")).isEqualTo(requestId);
            assertThat(response.getHeaders().get("Set-Cookie")).isNull();
        }
    }

    @Test
    void defaultProfileOnlyRunsVersionedMigrations() {
        assertThat(environment.getActiveProfiles()).doesNotContain("dev");
        assertThat(jdbc.queryForObject("SELECT count(*) FROM organization", Long.class)).isZero();
        assertThat(jdbc.queryForObject("SELECT count(*) FROM flyway_schema_history WHERE type='SQL'", Long.class)).isEqualTo(8);
    }
}
