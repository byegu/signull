package com.signull.service.auth;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
import com.nimbusds.jose.jwk.source.ImmutableSecret;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import javax.crypto.spec.SecretKeySpec;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

@Tag("integration")
@Testcontainers
@ActiveProfiles("dev")
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
        "auth.jwt.access-token-ttl=PT5M", "auth.login.max-attempts=1000"
})
class OrganizationAuthIntegrationTest {
    @Container static final PostgreSQLContainer<?> POSTGRES = new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource
    static void database(DynamicPropertyRegistry properties) {
        properties.add("spring.datasource.url", POSTGRES::getJdbcUrl);
        properties.add("spring.datasource.username", POSTGRES::getUsername);
        properties.add("spring.datasource.password", POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired(required = false) JwtEncoder encoder;

    @Test
    void organizationLoginAndMeRoundTripUsesContractAndNeverExposesCredentials() {
        var login = login("signull-dev", "signull-local-only");
        assertThat(login.getStatusCode().value()).isEqualTo(200);
        var data = login.getBody().path("data");
        assertThat(data.path("principal").path("type").asText()).isEqualTo("ORG");
        assertThat(data.path("principal").path("organizationId").isTextual()).isTrue();
        assertThat(login.getHeaders().getCacheControl()).contains("no-store");
        var me = me(data.path("accessToken").asText());
        assertThat(me.getStatusCode().value()).isEqualTo(200);
        assertThat(me.getBody().path("data").path("role").asText()).isEqualTo("ORG");
        assertThat(me.getBody().at("/data/permissions").toString())
                .contains("\"PERIOD_CONTROL\"","\"DASHBOARD_READ\"","\"EVENT_READ\"","\"ACTION_WRITE\"");
        assertThat(me.getBody().path("data").path("name").asText()).isEqualTo("Signull 개발 기관");
        assertThat(me.getBody().at("/data/organizationName").asText()).isEqualTo("Signull 개발 기관");
        assertThat(me.getBody().toString()).doesNotContain("password", "credential_hash", "accessCode", "$2a$");
        assertThat(me.getBody().at("/data/credentialExpiresAt").isNull()).isTrue();
        assertThat(me.getBody().path("meta").path("requestId").asText()).isEqualTo(me.getHeaders().getFirst("X-Request-ID"));
    }

    @Test
    void profileOrganizationComesFromCurrentDatabaseInsteadOfClientParameters() {
        String operator = token("OPERATOR", "3", "signull-service-api", "signull-web", Instant.now().plusSeconds(300), encoder);
        jdbc.update("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (181,'별도 기관','profile-foreign','hash')");
        try {
            var profile = get("/api/v1/me?organizationId=181", operator);
            assertThat(profile.getStatusCode().value()).isEqualTo(200);
            assertThat(profile.getBody().at("/data/organizationId").asText()).isEqualTo("1");
            assertThat(profile.getBody().at("/data/organizationName").asText()).isEqualTo("Signull 개발 기관");
            jdbc.update("UPDATE organization SET name='변경된 기관명' WHERE organization_id=1");
            assertThat(me(operator).getBody().at("/data/organizationName").asText()).isEqualTo("변경된 기관명");
        } finally {
            jdbc.update("UPDATE organization SET name='Signull 개발 기관' WHERE organization_id=1");
            jdbc.update("DELETE FROM organization WHERE organization_id=181");
        }
    }

    @Test
    void unknownAccountAndWrongPasswordHaveSameFailure() {
        var unknown = login("missing-org", "wrong-password");
        var wrong = login("signull-dev", "wrong-password");
        assertThat(unknown.getStatusCode().value()).isEqualTo(401);
        assertThat(wrong.getStatusCode()).isEqualTo(unknown.getStatusCode());
        assertThat(wrong.getBody().path("error").path("code")).isEqualTo(unknown.getBody().path("error").path("code"));
        assertThat(wrong.getBody().path("error").path("message")).isEqualTo(unknown.getBody().path("error").path("message"));
    }

    @Test
    void validatesMissingFieldsAndBcryptByteLimit() {
        assertThat(login("", "pw").getStatusCode().value()).isEqualTo(400);
        var tooLong=login("signull-dev", "가".repeat(25));
        assertThat(tooLong.getStatusCode().value()).isEqualTo(400);
        assertThat(tooLong.getBody().path("error").path("code").asText()).isEqualTo("INVALID_REQUEST");
    }

    @Test
    void missingAndMalformedBearerTokensReturn401() {
        var response=client.getForEntity("/api/v1/me", JsonNode.class);
        assertThat(response.getStatusCode().value()).isEqualTo(401);
        assertThat(response.getHeaders().getFirst("WWW-Authenticate")).contains("Bearer");
        assertThat(me("not-a-jwt").getStatusCode().value()).isEqualTo(401);
    }

    @Test
    void rejectsExpiredWrongIssuerWrongAudienceAndMissingExpiryTokens() {
        for (String token : List.of(
                token("ORG", "1", "signull-service-api", "signull-web", Instant.now().minusSeconds(120), encoder),
                token("ORG", "1", "other-issuer", "signull-web", Instant.now().plusSeconds(300), encoder),
                token("ORG", "1", "signull-service-api", "other-app", Instant.now().plusSeconds(300), encoder),
                token("ORG", "1", "signull-service-api", "signull-web", null, encoder))) {
            assertThat(me(token).getStatusCode().value()).isEqualTo(401);
        }
    }

    @Test
    void rejectsForeignSigningKeyAndUnknownIdentity() {
        var other = new NimbusJwtEncoder(new ImmutableSecret<>(new SecretKeySpec("other-test-only-signing-secret-32bytes".getBytes(StandardCharsets.UTF_8), "HmacSHA256")));
        assertThat(me(token("ORG", "1", "signull-service-api", "signull-web", Instant.now().plusSeconds(300), other)).getStatusCode().value()).isEqualTo(401);
        assertThat(me(token("ORG", "999999", "signull-service-api", "signull-web", Instant.now().plusSeconds(300), encoder)).getStatusCode().value()).isEqualTo(401);
        assertThat(me(token("SERVICE", "1", "signull-service-api", "signull-web", Instant.now().plusSeconds(300), encoder)).getStatusCode().value()).isEqualTo(401);
    }

    @Test
    void operatorRoleAndAssignmentsComeFromCurrentDatabaseNotJwtClaims() {
        String token = token("OPERATOR", "2", "signull-service-api", "signull-web", Instant.now().plusSeconds(300), encoder);
        assertThat(me(token).getBody().path("data").path("role").asText()).isEqualTo("HALLWAY");
        jdbc.update("UPDATE exam_operator SET role='PROCTOR' WHERE operator_id=2");
        try {
            assertThat(me(token).getBody().path("data").path("role").asText()).isEqualTo("PROCTOR");
        } finally { jdbc.update("UPDATE exam_operator SET role='HALLWAY' WHERE operator_id=2"); }
    }

    @Test
    void operatorCredentialRouteAndInternalCallbacksStayClosed() {
        var operatorLogin = client.postForEntity("/api/v1/auth/operator/login", Map.of("name", "개발 본부 담당자", "accessCode", "1234"), JsonNode.class);
        assertThat(operatorLogin.getStatusCode().value()).isIn(401, 403);
        var devLogin = client.postForEntity(DevProctorLoginController.LOGIN_PATH,
                Map.of("name", "테스트감독관01", "accessCode", "AABBCCDD"), JsonNode.class);
        assertThat(devLogin.getHeaders().getFirst("WWW-Authenticate")).contains("Bearer");
        assertThat(devLogin.getStatusCode().value()).isEqualTo(401);
        String devToken = token("DEV_PROCTOR", "3", "signull-service-api", "signull-web", Instant.now().plusSeconds(300), encoder);
        assertThat(me(devToken).getStatusCode().value()).isEqualTo(401);
        var org = login("signull-dev", "signull-local-only").getBody().path("data").path("accessToken").asText();
        assertThat(get("/internal/v1/events", org).getStatusCode().value()).isEqualTo(403);
    }

    @Test
    void unresolvedOperatorPolicyIsDeniedRatherThanIgnored() {
        jdbc.update("UPDATE exam_operator SET access_policy_json='{\"unknownRestriction\":true}' WHERE operator_id=2");
        try {
            var response = me(token("OPERATOR", "2", "signull-service-api", "signull-web", Instant.now().plusSeconds(300), encoder));
            assertThat(response.getStatusCode().value()).isIn(401, 403);
        } finally { jdbc.update("UPDATE exam_operator SET access_policy_json='{}' WHERE operator_id=2"); }
    }

    @Test
    void hqScopeExcludesRoomWhoseOnlyMembershipWasAssignedByForeignOrganization() {
        jdbc.update("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (100,'타기관','foreign-test','hash')");
        jdbc.update("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (100,1,'세션 없는 방','{}')");
        jdbc.update("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by,validity_json) VALUES (2,100,100,'{}')");
        try {
            var response=me(token("OPERATOR", "1", "signull-service-api", "signull-web", Instant.now().plusSeconds(300), encoder));
            assertThat(response.getStatusCode().value()).isEqualTo(200);
            assertThat(response.getBody().path("data").path("roomIds").toString()).doesNotContain("100");
        } finally {
            jdbc.update("DELETE FROM operator_room WHERE operator_id=2 AND exam_room_id=100");
            jdbc.update("DELETE FROM exam_room WHERE exam_room_id=100");
            jdbc.update("DELETE FROM organization WHERE organization_id=100");
        }
    }

    private ResponseEntity<JsonNode> login(String id, String password) {
        return client.postForEntity("/api/v1/auth/organization/login", Map.of("loginId", id, "password", password), JsonNode.class);
    }
    private ResponseEntity<JsonNode> me(String token) { return get("/api/v1/me", token); }
    private ResponseEntity<JsonNode> get(String path, String token) {
        var headers = new HttpHeaders(); headers.setBearerAuth(token);
        return client.exchange(path, HttpMethod.GET, new HttpEntity<>(headers), JsonNode.class);
    }
    private String token(String type, String subject, String issuer, String audience, Instant expiry, JwtEncoder signer) {
        var claims = JwtClaimsSet.builder().issuer(issuer).audience(List.of(audience)).subject(subject)
                .issuedAt(Instant.now().minusSeconds(180)).notBefore(Instant.now().minusSeconds(180))
                .claim("principalType", type).claim("role", "ORG"); // role 주장은 검증에 사용하지 않습니다.
        if (expiry != null) claims.expiresAt(expiry);
        return signer.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(), claims.build())).getTokenValue();
    }
}
