package com.signull.service.event.internal;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.net.URI;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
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

/**
 * 시연 모드(signull.demo.open=true, S15P31B104-221)에서 시험 진행과 상관없이 탐지·센서·좌석 설정이 되는지 실제 PostgreSQL에서 확인합니다.
 * 꺼져 있을 때의 잠금은 기존 ActiveRooms·AnalysisEventCallback·Sensor·Room 통합 시험이 그대로 확인합니다.
 */
@Tag("integration") @Testcontainers
@DirtiesContext(classMode=DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=","auth.jwt.access-token-ttl=PT5M",
        "control.service-token="+DemoOpenIntegrationTest.KEY,"signull.demo.open=true"})
class DemoOpenIntegrationTest {
    static final String KEY="test-only-analysis-service-key-32-bytes-minimum";
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl);r.add("spring.datasource.username",POSTGRES::getUsername);r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;
    @Autowired ObjectMapper mapper;

    @BeforeEach void fixtures() {
        jdbc.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        jdbc.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','one','unused')");
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'시험',CURRENT_DATE,'RUNNING')");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES "
                +"(1,1,1,'1교시',now(),now()+interval '1 hour','ENDED'),(2,1,2,'2교시',now(),now()+interval '1 hour','PREPARING')");
        for(long id:List.of(27L,28L,29L)) jdbc.update("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json,layout_version) VALUES (?,1,?,CAST(? AS jsonb),1)",id,id+"호",layout());
        // 27: 끝난 1교시 + 준비 중 2교시 → 2교시. 28: 끝난 세션뿐 → 그 세션. 29: 진행 중 세션 우선
        jdbc.execute("""
                INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,config_snapshot,started_at) VALUES
                (11,1,27,'ENDED','LIVE','{}','2026-11-01T00:00:00Z'),(12,2,27,'PREPARING','LIVE',NULL,NULL),
                (13,1,28,'ENDED','LIVE','{}','2026-11-01T00:00:00Z'),
                (14,1,29,'RUNNING','LIVE','{"sensors":[]}','2026-11-01T00:00:00Z'),(15,2,29,'PREPARING','LIVE',NULL,NULL)""");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (3,1,'감독관','PROCTOR')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (3,29,1)");
        jdbc.execute("""
                INSERT INTO sensor_node(sensor_node_id,organization_id,exam_room_id,node_uid,label,placement_json,capabilities_json,status)
                VALUES (1,1,29,'OBS-B01','B1','{"x":1,"y":1,"z":1,"enabled":true}','{}','ONLINE')""");
    }

    @Test void analyzerGetsOneSessionPerRoomAndCallbackAcceptsAnyState() throws Exception {
        var rooms=call(HttpMethod.GET,"/internal/v1/analysis/active-rooms",null,KEY);
        code(rooms,200);
        var data=rooms.getBody().path("data").path("rooms");
        assertThat(data.findValuesAsText("sessionId")).as("고사실마다 하나: 진행 중 → 끝나지 않은 → 끝난 세션").containsExactly("12","13","14");
        assertThat(data.findValuesAsText("state")).containsExactly("PREPARING","ENDED","RUNNING");
        assertThat(data.get(0).path("layoutVersion").isInt()).as("스냅샷 없는 PREPARING 세션도 현재 배치 버전을 받음").isTrue();
        assertThat(data.findValues("layoutVersion")).extracting(JsonNode::asInt).containsExactly(1,1,1);

        var created=call(HttpMethod.PUT,"/internal/v1/sessions/12/events/trk-demo",event("27"),KEY);
        code(created,200);
        assertThat(created.getBody().path("data").path("outcome").asText()).isEqualTo("CREATED");
        assertThat(jdbc.queryForObject("SELECT count(*) FROM detection_event WHERE session_id=12",Integer.class)).isEqualTo(1);
    }

    /**
     * 진행 중 세션도, 지금 교시 시간 안의 세션도 없는 고사실에서 분석기 문맥(active-rooms)과 고사실 사건 목록이 같은 세션을 고르는지 확인합니다(S15P31B104-241).
     * dev 고사실 21 재현: 어제 교시의 PREPARING 세션 넷(예전 분석기 규칙은 가장 앞 교시 22, 목록은 40을 골라 사건이 화면에 안 보였음).
     * 대체 순서(끝난 세션 → session_id 큰 세션)는 고사실 31로 고정해 둡니다. 이 순서는 팀 확인이 필요한 항목입니다.
     */
    @Test void analyzerContextAndRoomEventListPickSameSessionWithoutRunningSession() throws Exception {
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (2,1,'어제 시험',CURRENT_DATE-1,'PREPARING')");
        for(int no=1;no<=4;no++) jdbc.update("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (?,2,?,?,"
                +"now()-interval '1 day'+make_interval(hours=>?),now()-interval '1 day'+make_interval(hours=>?)+interval '50 minutes','PREPARING')",no+2,no,no+"교시",no,no);
        for(long id:List.of(30L,31L)) jdbc.update("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json,layout_version) VALUES (?,1,?,CAST(? AS jsonb),1)",id,id+"호",layout());
        // 30: 모두 PREPARING(어제 교시). 31: 이틀 전에 끝난 세션 + 어제 교시 PREPARING
        jdbc.execute("""
                INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,config_snapshot,started_at,ended_at) VALUES
                (22,3,30,'PREPARING','LIVE',NULL,NULL,NULL),(28,4,30,'PREPARING','LIVE',NULL,NULL,NULL),
                (34,5,30,'PREPARING','LIVE',NULL,NULL,NULL),(40,6,30,'PREPARING','LIVE',NULL,NULL,NULL),
                (41,3,31,'ENDED','LIVE','{}',now()-interval '3 days',now()-interval '2 days'),(42,4,31,'PREPARING','LIVE',NULL,NULL,NULL)""");

        var rooms=call(HttpMethod.GET,"/internal/v1/analysis/active-rooms",null,KEY);
        code(rooms,200);
        var picked=new java.util.HashMap<String,String>();
        rooms.getBody().path("data").path("rooms").forEach(r->picked.put(r.path("roomId").asText(),r.path("sessionId").asText()));
        assertThat(picked).containsEntry("30","40").containsEntry("31","41");

        for(String room:List.of("30","31")) {
            String session=picked.get(room);
            var put=call(HttpMethod.PUT,"/internal/v1/sessions/"+session+"/events/trk-pick-"+room,event(room),KEY);
            code(put,200);
            var listed=call(HttpMethod.GET,"/api/v1/rooms/"+room+"/events",null,token("ORG",1));
            code(listed,200);
            assertThat(listed.getBody().path("data").findValuesAsText("sessionId")).as("고사실 %s 화면 목록은 분석기가 쓴 세션 %s의 사건을 보여 줌",room,session)
                    .isNotEmpty().containsOnly(session);
        }
    }

    @Test void seatsAndSensorsCanBeChangedDuringExam() {
        // 기관: 진행 중 세션이 있는 고사실의 좌석 배치·센서 위치
        code(call(HttpMethod.PUT,"/api/v1/rooms/29/layout",Map.of("expectedVersion",1,"layout",read(layout()),"confirmed",true),token("ORG",1)),200);
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",placement(2),token("ORG",1)),200);
        // 감독관: 시험 중에도 준비 쓰기 권한이 있고 배정 고사실 센서를 옮길 수 있다
        var permissions=new ArrayList<String>();
        call(HttpMethod.GET,"/api/v1/me",null,token("OPERATOR",3)).getBody().path("data").path("permissions").forEach(p->permissions.add(p.asText()));
        assertThat(permissions).contains("PREPARATION_WRITE");
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",placement(3),token("OPERATOR",3)),200);
        assertThat(jdbc.queryForObject("SELECT placement_json->>'x' FROM sensor_node WHERE sensor_node_id=1",String.class)).isEqualTo("3");
    }

    private String layout() { return "{\"schemaVersion\":1,\"unit\":\"m\",\"origin\":\"FRONT_LEFT\",\"width\":10,\"depth\":8,\"height\":3,\"boundary\":[[0,0],[10,0],[10,8],[0,8]],\"objects\":[],\"seats\":[],\"zones\":[]}"; }
    private Map<String,Object> placement(int x) { return Map.of("roomId","29","label","B1","placement",Map.of("x",x,"y",1,"z",1,"enabled",true)); }
    private JsonNode event(String roomId) throws Exception {
        return mapper.readTree("""
                {"schemaVersion":1,"revision":1,"roomId":"%s","severity":"SUSPICIOUS","signalKey":"ble:trk-demo",
                 "firstObservedAt":"2026-11-20T01:12:00.000Z","lastObservedAt":"2026-11-20T01:12:31.000Z",
                 "seatCandidates":[],"message":null,
                 "analysis":{"pipeline":"gp-1","location":{"state":"UNAVAILABLE"},"dataKind":"LIVE"}}""".formatted(roomId));
    }
    private JsonNode read(String text) { try { return mapper.readTree(text); } catch(Exception e) { throw new AssertionError(e); } }
    private String token(String type,long id) {
        var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id))
                .issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();
        return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();
    }
    private ResponseEntity<JsonNode> call(HttpMethod method,String path,Object body,String bearer) {
        var headers=new HttpHeaders();if(bearer!=null) headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);
        return client.exchange(URI.create(client.getRootUri()+path),method,new HttpEntity<>(body instanceof JsonNode n?n.toString():body,headers),JsonNode.class);
    }
    private void code(ResponseEntity<JsonNode> response,int status) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);}
}
