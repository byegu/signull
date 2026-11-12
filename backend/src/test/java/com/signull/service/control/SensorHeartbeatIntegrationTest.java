package com.signull.service.control;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.time.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.*;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.context.annotation.*;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.*;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.*;

/** 현장 수집기 센서 상태 보고(S15P31B104-197)를 실제 PostgreSQL에서 확인합니다. */
@Tag("integration") @Testcontainers @DirtiesContext(classMode=DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
    "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
    "auth.jwt.access-token-ttl=PT5M","control.service-token=test-only-analysis-service-key-32-bytes-minimum",
    "control.dispatch-enabled=false"})
@Import(SensorHeartbeatIntegrationTest.TimeConfig.class)
class SensorHeartbeatIntegrationTest {
    static final String SERVICE="test-only-analysis-service-key-32-bytes-minimum";
    static final Instant NOW=Instant.parse("2026-11-12T03:00:00Z");
    @Container static final PostgreSQLContainer<?> PG=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void db(DynamicPropertyRegistry r){r.add("spring.datasource.url",PG::getJdbcUrl);r.add("spring.datasource.username",PG::getUsername);r.add("spring.datasource.password",PG::getPassword);}
    @TestConfiguration static class TimeConfig {@Bean @Primary Clock testClock(){return Clock.fixed(NOW,ZoneOffset.UTC);}}
    @Autowired TestRestTemplate http; @Autowired JdbcTemplate db; @Autowired JwtEncoder encoder;

    @BeforeEach void fixtures(){
        db.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        db.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES(1,'기관','one','unused')");
        db.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES(1,1,'방','{\"schemaVersion\":1,\"unit\":\"m\",\"origin\":\"FRONT_LEFT\",\"width\":8,\"depth\":10,\"height\":3,\"boundary\":[[0,0],[8,0],[8,10],[0,10]],\"objects\":[],\"seats\":[],\"zones\":[]}'::jsonb)");
        db.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES(2,1,'다른 방','{}'::jsonb)");
        db.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES(1,1,'시험',DATE '2026-11-12','PREPARING')");
        db.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role,credential_hash) VALUES(1,1,'감독관','PROCTOR','private-hash'),(2,1,'다른 감독관','PROCTOR','private-hash')");
        db.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES(1,1,1),(2,2,1)");
        db.update("INSERT INTO sensor_node(organization_id,exam_room_id,node_uid,label,placement_json,capabilities_json,status) VALUES(1,2,'OBS-B04','S4','{}'::jsonb,'{}'::jsonb,'UNKNOWN')");
        for(int i=1;i<=3;i++)db.update("INSERT INTO sensor_node(organization_id,exam_room_id,node_uid,label,placement_json,capabilities_json,status) VALUES(1,1,?,?,'{}'::jsonb,'{}'::jsonb,'UNKNOWN')","OBS-B0"+i,"S"+i);
    }

    @Test void updatesStatusAndTimesByNodeUidAndReportsUnknown(){
        var res=put(SERVICE,Map.of("schemaVersion",1,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of(
            node("OBS-B01","ONLINE","2026-11-12T02:59:59.500Z"),node("OBS-B02","DELAYED","2026-11-12T02:59:55Z"),
            node("OBS-B03","OFFLINE",null),node("OBS-B09","ONLINE",null))));
        assertThat(res.getStatusCode().value()).isEqualTo(200);
        assertThat(res.getHeaders().getCacheControl()).contains("no-store");
        var data=res.getBody().path("data");
        assertThat(texts(data.path("updated"))).containsExactly("OBS-B01","OBS-B02","OBS-B03");
        assertThat(texts(data.path("unknown"))).containsExactly("OBS-B09");
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_node WHERE node_uid='OBS-B09'",Integer.class)).isZero();
        var rows=db.queryForList("SELECT node_uid,status,observed_at,last_seen_at FROM sensor_node ORDER BY node_uid");
        assertThat(rows.get(0)).containsEntry("status","ONLINE");
        assertThat(instant(rows.get(0).get("observed_at"))).isEqualTo(Instant.parse("2026-11-12T02:59:59.500Z"));
        assertThat(instant(rows.get(0).get("last_seen_at"))).isEqualTo(NOW);
        assertThat(rows.get(1)).containsEntry("status","DELAYED");
        assertThat(instant(rows.get(1).get("last_seen_at"))).isEqualTo(NOW);
        assertThat(rows.get(2)).containsEntry("status","OFFLINE");
        assertThat(rows.get(2).get("last_seen_at")).isNull();

        // 오프라인 보고는 마지막 생존 수신·관측 시각을 지우지 않는다
        put(SERVICE,Map.of("schemaVersion",1,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of(node("OBS-B01","OFFLINE",null))));
        var b1=db.queryForMap("SELECT status,observed_at,last_seen_at FROM sensor_node WHERE node_uid='OBS-B01'");
        assertThat(b1).containsEntry("status","OFFLINE");
        assertThat(instant(b1.get("observed_at"))).isEqualTo(Instant.parse("2026-11-12T02:59:59.500Z"));
        assertThat(instant(b1.get("last_seen_at"))).isEqualTo(NOW);
    }

    @Test void reportedStatusIsVisibleInSensorListApi(){
        put(SERVICE,Map.of("schemaVersion",1,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of(node("OBS-B01","ONLINE","2026-11-12T02:59:59Z"))));
        var headers=new HttpHeaders();headers.setBearerAuth(token("ORG",1));
        var list=http.exchange("/api/v1/sensors?roomId=1",HttpMethod.GET,new HttpEntity<>(headers),JsonNode.class);
        assertThat(list.getStatusCode().value()).isEqualTo(200);
        var b1=list.getBody().path("data").path("items").get(0);
        assertThat(b1.path("nodeUid").asText()).isEqualTo("OBS-B01");
        assertThat(b1.path("status").asText()).isEqualTo("ONLINE");
        assertThat(Instant.parse(b1.path("observedAt").asText())).isEqualTo(Instant.parse("2026-11-12T02:59:59Z"));
    }

    @Test void rejectsMissingOrWrongServiceKeyAndUserJwt(){
        var body=Map.of("schemaVersion",1,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of(node("OBS-B01","ONLINE",null)));
        assertThat(put(null,body).getStatusCode().value()).isEqualTo(401);
        assertThat(put("wrong-key-wrong-key-wrong-key-wrong-key",body).getStatusCode().value()).isEqualTo(401);
        assertThat(put(token("ORG",1),body).getStatusCode().value()).isEqualTo(401);
        assertThat(db.queryForObject("SELECT status FROM sensor_node WHERE node_uid='OBS-B01'",String.class)).isEqualTo("UNKNOWN");
    }

    @Test void proctorLoginReportsOnlySensorsOfAccessibleRoom(){
        var body=Map.of("schemaVersion",1,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of(
            node("OBS-B01","ONLINE","2026-11-12T02:59:59Z"),node("OBS-B04","ONLINE",null)));
        var res=putRoom("1",token("OPERATOR",1),body);
        assertThat(res.getStatusCode().value()).isEqualTo(200);
        assertThat(res.getHeaders().getCacheControl()).contains("no-store");
        assertThat(texts(res.getBody().path("data").path("updated"))).containsExactly("OBS-B01");
        assertThat(texts(res.getBody().path("data").path("unknown"))).containsExactly("OBS-B04"); // 다른 고사실 센서는 건드리지 않는다
        assertThat(db.queryForObject("SELECT status FROM sensor_node WHERE node_uid='OBS-B01'",String.class)).isEqualTo("ONLINE");
        assertThat(db.queryForObject("SELECT status FROM sensor_node WHERE node_uid='OBS-B04'",String.class)).isEqualTo("UNKNOWN");
    }

    @Test void proctorRoomReportRejectsOtherRoomsKeysAndBadBodies(){
        var body=Map.of("schemaVersion",1,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of(node("OBS-B01","ONLINE",null)));
        assertThat(putRoom("1",token("OPERATOR",2),body).getStatusCode().value()).isEqualTo(403); // 배정되지 않은 고사실
        assertThat(putRoom("1",null,body).getStatusCode().value()).isEqualTo(401);
        assertThat(putRoom("1",SERVICE,body).getStatusCode().value()).isEqualTo(401); // 전용 키는 이 경로에 쓰지 않는다
        assertThat(putRoom("1",token("OPERATOR",1),Map.of("schemaVersion",2,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of(node("OBS-B01","ONLINE",null)))).getStatusCode().value()).isEqualTo(400);
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_node WHERE status<>'UNKNOWN'",Integer.class)).isZero();
    }

    @Test void rejectsInvalidReportsWithoutPartialWrites(){
        var good=node("OBS-B01","ONLINE",null);
        List<Object> bad=List.of(
            Map.of("schemaVersion",2,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of(good)),
            Map.of("schemaVersion",1,"nodes",List.of(good)),
            Map.of("schemaVersion",1,"reportedAt","2026-11-12T03:01:00Z","nodes",List.of(good)), // 미래 시각(허용 오차 5초 초과)
            Map.of("schemaVersion",1,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of()),
            Map.of("schemaVersion",1,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of(good,node("OBS-B02","UNKNOWN",null))),
            Map.of("schemaVersion",1,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of(good,good)),
            Map.of("schemaVersion",1,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of(good,node("aa:bb cc","ONLINE",null))),
            Map.of("schemaVersion",1,"reportedAt","2026-11-12T03:00:00Z","nodes",List.of(good,node("OBS-B02","ONLINE","어제"))));
        for(var body:bad){
            var res=put(SERVICE,body);
            assertThat(res.getStatusCode().value()).as(body.toString()).isEqualTo(400);
            assertThat(res.getBody().path("error").path("code").asText()).isEqualTo("INVALID_REQUEST");
        }
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_node WHERE status<>'UNKNOWN'",Integer.class)).isZero();
    }

    private static Map<String,Object> node(String uid,String status,String last){var m=new LinkedHashMap<String,Object>();m.put("nodeUid",uid);m.put("status",status);m.put("lastReceivedAt",last);return m;}
    private ResponseEntity<JsonNode> put(String bearer,Object body){
        var h=new HttpHeaders();h.setContentType(MediaType.APPLICATION_JSON);if(bearer!=null)h.setBearerAuth(bearer);
        return http.exchange("/api/v1/collector/sensor-heartbeats",HttpMethod.PUT,new HttpEntity<>(body,h),JsonNode.class);
    }
    private ResponseEntity<JsonNode> putRoom(String room,String bearer,Object body){
        var h=new HttpHeaders();h.setContentType(MediaType.APPLICATION_JSON);if(bearer!=null)h.setBearerAuth(bearer);
        return http.exchange("/api/v1/rooms/"+room+"/sensor-heartbeats",HttpMethod.PUT,new HttpEntity<>(body,h),JsonNode.class);
    }
    private static List<String> texts(JsonNode a){var out=new ArrayList<String>();a.forEach(n->out.add(n.asText()));return out;}
    private static Instant instant(Object v){return v instanceof java.sql.Timestamp t?t.toInstant():v instanceof OffsetDateTime o?o.toInstant():null;}
    private String token(String type,long id){
        // JWT 검증도 고정 Clock 을 쓰므로 실제 현재 시각으로 발급하면 미래 토큰으로 거부된다
        var now=NOW;var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id))
            .issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();
        return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();
    }
}
