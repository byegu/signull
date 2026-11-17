package com.signull.service.event.internal;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.net.URI;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.*;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.*;

/** 활성 고사실 조회(ar-1)의 세션 필터·스냅샷 우선/폴백·version 안정성·내부 인증을 실제 PostgreSQL에서 확인합니다. 각 테스트가 자기 데이터를 새로 만듭니다. */
@Tag("integration") @Testcontainers
@DirtiesContext(classMode=DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=","auth.jwt.access-token-ttl=PT5M",
        "control.service-token="+ActiveRoomsIntegrationTest.KEY})
class ActiveRoomsIntegrationTest {
    static final String KEY="test-only-analysis-service-key-32-bytes-minimum";
    static final String PATH="/internal/v1/analysis/active-rooms";
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl);r.add("spring.datasource.username",POSTGRES::getUsername);r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;

    @BeforeEach void fixtures() {
        jdbc.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        jdbc.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','one','unused'),(2,'기관2','two','unused')");
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'시험','2026-11-20','RUNNING'),(2,2,'다른 시험','2026-11-20','RUNNING')");
        // 고사실 27의 현재 배치 버전(7)은 스냅샷(3)과 다르다(스냅샷 우선). 28은 스냅샷에 배치 버전이 없어 현재 값(5)을 쓴다
        jdbc.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json,layout_version) VALUES (27,1,'101호','{}',7),(28,1,'102호','{}',5),(29,1,'103호','{}',0),(30,1,'104호','{}',0),(31,1,'105호','{}',0),(40,2,'외부','{}',0)");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','RUNNING'),(2,2,1,'1교시',now(),now()+interval '1 hour','RUNNING')");
        // 고사실 27의 현재 배치에는 스냅샷과 다른 센서도 있다(스냅샷이 우선)
        jdbc.execute("""
                INSERT INTO sensor_node(sensor_node_id,organization_id,exam_room_id,node_uid,label,placement_json,capabilities_json,status) VALUES
                (1,1,27,'OBS-A01','A1','{"enabled":true}','{}','ONLINE'),(2,1,27,'OBS-A09','A9','{"enabled":true}','{}','ONLINE'),
                (3,1,28,'OBS-B02','B2','{"enabled":true}','{}','ONLINE'),(4,1,28,'OBS-B01','B1','{"enabled":false}','{}','ONLINE'),
                (5,1,28,'OBS-B03','B3','{}','{}','UNKNOWN'),(6,1,31,'OBS-E01','E1','{"enabled":true}','{}','ONLINE')""");
        jdbc.execute("""
                INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,config_snapshot,started_at) VALUES
                (11,1,27,'RUNNING','LIVE','{"layoutVersion":3,"sensors":[{"nodeId":"2","nodeUid":"OBS-A02","placement":{"enabled":true}},{"nodeId":"1","nodeUid":"OBS-A01","placement":{"enabled":true}}]}','2026-11-01T01:00:00Z'),
                (12,1,28,'STARTING','SYNTHETIC','{}',NULL),
                (13,1,29,'ENDED','LIVE','{"sensors":[]}','2026-11-01T00:00:00Z'),
                (14,1,30,'READY','LIVE','{"sensors":[]}',NULL),
                (20,2,40,'STOPPING','REPLAY','{"layoutVersion":1,"sensors":[]}','2026-11-01T01:00:00Z')""");
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind) VALUES (15,1,31,'PREPARING','LIVE')");
    }

    @Test void listsOnlyActiveSessionsWithSnapshotSensorsFirstAndRoomFallback() {
        var response=get(KEY);
        code(response,200);
        assertThat(response.getHeaders().getCacheControl()).contains("no-store");
        var data=response.getBody().path("data");
        assertThat(response.getBody().path("meta").path("requestId").asText()).isNotBlank();
        assertThat(data.path("rooms").findValuesAsText("sessionId")).as("STARTING·RUNNING·STOPPING만, 전 기관").containsExactly("11","12","20");
        assertThat(data.path("version").asText()).matches("[0-9a-f]{64}");
        assertThat(data.path("generatedAt").asText()).isNotBlank();

        var running=data.path("rooms").get(0);
        assertThat(running.path("roomId").asText()).isEqualTo("27");
        assertThat(running.path("state").asText()).isEqualTo("RUNNING");
        assertThat(running.path("dataKind").asText()).isEqualTo("LIVE");
        assertThat(running.path("layoutVersion").asInt()).as("스냅샷 배치 버전 우선(현재 7)").isEqualTo(3);
        assertThat(running.path("startedAt").asText()).isEqualTo("2026-11-01T01:00:00Z");
        assertThat(running.path("sensors").toString()).as("스냅샷 우선, nodeUid 정렬").isEqualTo("[{\"nodeUid\":\"OBS-A01\",\"enabled\":true},{\"nodeUid\":\"OBS-A02\",\"enabled\":true}]");

        var starting=data.path("rooms").get(1);
        assertThat(starting.path("layoutVersion").isInt()).isTrue();
        assertThat(starting.path("layoutVersion").asInt()).as("스냅샷에 배치 버전 없음 → 현재 exam_room.layout_version").isEqualTo(5);
        assertThat(starting.path("startedAt").isNull()).isTrue();
        assertThat(starting.path("sensors").toString()).as("스냅샷에 센서 없음 → 현재 배치")
                .isEqualTo("[{\"nodeUid\":\"OBS-B01\",\"enabled\":false},{\"nodeUid\":\"OBS-B02\",\"enabled\":true},{\"nodeUid\":\"OBS-B03\",\"enabled\":false}]");

        assertThat(data.path("rooms").get(2).path("sensors").size()).as("빈 스냅샷 배열은 그대로 빈 목록").isZero();
    }

    @Test void versionIsStableUntilContentChanges() {
        String first=get(KEY).getBody().path("data").path("version").asText();
        assertThat(get(KEY).getBody().path("data").path("version").asText()).isEqualTo(first);
        jdbc.execute("UPDATE exam_room_session SET state='ENDED',ended_at=now() WHERE session_id=12");
        var after=get(KEY).getBody().path("data");
        assertThat(after.path("rooms").findValuesAsText("sessionId")).containsExactly("11","20");
        assertThat(after.path("version").asText()).isNotEqualTo(first);
    }

    @Test void returnsEmptyListWhenNothingIsActive() {
        jdbc.execute("UPDATE exam_room_session SET state='ENDED',ended_at=now() WHERE state IN ('STARTING','RUNNING','STOPPING')");
        var response=get(KEY);
        code(response,200);
        assertThat(response.getBody().path("data").path("rooms").isArray()).isTrue();
        assertThat(response.getBody().path("data").path("rooms").size()).isZero();
        assertThat(response.getBody().path("data").path("version").asText()).matches("[0-9a-f]{64}");
    }

    @Test void rejectsMissingWrongAndUserTokens() {
        for(String bearer:java.util.Arrays.asList(null,"wrong-key",token())) {
            var response=get(bearer);
            code(response,401);
            assertThat(response.getBody().path("error").path("code").asText()).isEqualTo("AUTH_REQUIRED");
        }
    }

    ResponseEntity<JsonNode> get(String bearer) {
        var headers=new HttpHeaders();if(bearer!=null) headers.setBearerAuth(bearer);
        return client.exchange(URI.create(client.getRootUri()+PATH),HttpMethod.GET,new HttpEntity<>(headers),JsonNode.class);
    }
    String token() {var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject("1").issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType","ORG").build();return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();}
    void code(ResponseEntity<JsonNode> response,int status) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);}
}
