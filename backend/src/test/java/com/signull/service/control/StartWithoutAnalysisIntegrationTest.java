package com.signull.service.control;

import static org.assertj.core.api.Assertions.*;
import com.fasterxml.jackson.databind.*;
import java.net.URI;
import java.time.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.*;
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
 * 분석 서버가 설정되지 않은 환경의 교시 시작(S15P31B104-222).
 * 본부가 시작을 누르면 준비 증거 없이 바로 RUNNING 이 되고, 그 시점의 배치·센서를 구성 스냅샷으로 고정합니다.
 * 분석 서버가 붙은 환경의 기존 흐름(READY·ACK)은 LifecycleApiIntegrationTest·PeriodControlApiIntegrationTest 가 확인합니다.
 */
@Tag("integration") @Testcontainers @DirtiesContext
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
    "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
    "auth.jwt.access-token-ttl=PT5M","control.dispatch-enabled=false","control.analysis-base-url="})
class StartWithoutAnalysisIntegrationTest {
    @Container static final PostgreSQLContainer<?> PG=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void db(DynamicPropertyRegistry r) {r.add("spring.datasource.url",PG::getJdbcUrl);r.add("spring.datasource.username",PG::getUsername);r.add("spring.datasource.password",PG::getPassword);}
    @Autowired TestRestTemplate http; @Autowired JdbcTemplate db; @Autowired JwtEncoder encoder; @Autowired ObjectMapper json;
    String org;

    @BeforeEach void fixtures() {
        db.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        db.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES(1,'기관','one','unused')");
        db.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES(1,1,'시험',CURRENT_DATE,'PREPARING')");
        // 예정 시작 전이어도 본부가 누르면 시작한다
        db.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES"
                +"(1,1,1,'1교시',now()+interval '1 hour',now()+interval '2 hours','PREPARING'),(2,1,2,'2교시',now()+interval '3 hours',now()+interval '4 hours','PREPARING')");
        String layout="{\"schemaVersion\":1,\"unit\":\"m\",\"origin\":\"FRONT_LEFT\",\"width\":10,\"depth\":8,\"height\":3,\"boundary\":[[0,0],[10,0],[10,8],[0,8]],\"objects\":[],\"seats\":[],\"zones\":[]}";
        for(int room=1;room<=2;room++) {
            db.update("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json,layout_confirmed) VALUES(?,1,?,CAST(? AS jsonb),true)",room,"방"+room,layout);
            db.update("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,control_json) VALUES(?,1,?,'PREPARING','LIVE','{\"keep\":true}')",room,room);
            db.update("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,control_json) VALUES(?,2,?,'PREPARING','LIVE','{}')",room+10,room);
        }
        // 방1 센서: 켠 것 하나, 끈 것 하나
        db.execute("INSERT INTO sensor_node(organization_id,exam_room_id,node_uid,label,placement_json,capabilities_json,status) VALUES"
                +"(1,1,'OBS-B01','B1','{\"x\":1,\"y\":1,\"z\":1,\"enabled\":true}','{}','ONLINE'),(1,1,'OBS-B02','B2','{\"x\":2,\"y\":1,\"z\":1,\"enabled\":false}','{}','ONLINE')");
        org=token("ORG",1);
    }

    @Test void startAppliesImmediatelyFreezesCurrentSensorsAndCanBeStopped() throws Exception {
        String command=UUID.randomUUID().toString();
        var start=call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",command),org);
        code(start,202);
        var receipt=start.getBody().path("data");
        assertThat(receipt.path("state").asText()).isEqualTo("RUNNING");
        assertThat(receipt.path("sessions")).extracting(s->s.path("state").asText()).containsOnly("RUNNING");
        assertThat(db.queryForList("SELECT state FROM exam_room_session WHERE period_id=1 ORDER BY session_id",String.class)).containsExactly("RUNNING","RUNNING");
        assertThat(db.queryForObject("SELECT count(*) FROM exam_room_session WHERE period_id=1 AND started_at IS NOT NULL AND ended_at IS NULL",Integer.class)).isEqualTo(2);
        assertThat(db.queryForObject("SELECT status FROM exam_period WHERE period_id=1",String.class)).isEqualTo("RUNNING");
        assertThat(db.queryForObject("SELECT status FROM exam WHERE exam_id=1",String.class)).isEqualTo("RUNNING");
        assertThat(db.queryForList("SELECT state FROM session_control_command",String.class)).containsOnly("APPLIED");
        assertThat(db.queryForObject("SELECT control_json->>'keep' FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo("true");
        // 스냅샷은 READY 와 같은 모양이고, 켠 센서만 담는다
        var snapshot=json.readTree(db.queryForObject("SELECT config_snapshot::text FROM exam_room_session WHERE session_id=1",String.class));
        assertThat(snapshot.path("schemaVersion").asInt()).isEqualTo(2);
        assertThat(snapshot.path("frozenBy").asText()).isEqualTo("SERVICE_WITHOUT_ANALYSIS");
        assertThat(snapshot.path("configHash").asText()).isEqualTo(receipt.path("sessions").get(0).path("configHash").asText()).isNotBlank();
        assertThat(snapshot.path("sensors").findValuesAsText("nodeUid")).containsExactly("OBS-B01");

        // 같은 요청은 처음 영수증, 새 시작 요청은 거부
        var again=call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",command),org);
        code(again,202);
        assertThat(again.getBody().path("data")).isEqualTo(receipt);
        code(call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",UUID.randomUUID().toString()),org),409);

        // 시작한 교시는 예정 시작 전이어도 끝낼 수 있고, 끝나면 보고서가 생긴다
        code(call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",UUID.randomUUID().toString()),org),202);
        assertThat(db.queryForList("SELECT state FROM exam_room_session WHERE period_id=1 ORDER BY session_id",String.class)).containsExactly("ENDED","ENDED");
        assertThat(db.queryForObject("SELECT count(*) FROM exam_room_session WHERE period_id=1 AND started_at > ended_at",Integer.class)).isZero();
        assertThat(db.queryForObject("SELECT count(*) FROM exam_report",Integer.class)).isEqualTo(2);
    }

    @Test void anotherPeriodStillRunningInTheSameRoomBlocksStart() {
        code(call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",UUID.randomUUID().toString()),org),202);
        var blocked=call(HttpMethod.POST,"/api/v1/periods/2/start",Map.of("commandId",UUID.randomUUID().toString()),org);
        code(blocked,409);
        assertThat(blocked.getBody().toString()).contains("ROOM_IN_USE");
        assertThat(db.queryForList("SELECT state FROM exam_room_session WHERE period_id=2",String.class)).containsOnly("PREPARING");
        assertThat(db.queryForObject("SELECT count(*) FROM period_control_request WHERE period_id=2",Integer.class)).isZero();
    }

    @Test void proctorAndOtherOrganizationCannotStart() {
        db.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES(2,'외부','two','unused')");
        db.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES(3,1,'감독관','PROCTOR')");
        db.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES(3,1,1)");
        for(String bearer:List.of(token("OPERATOR",3),token("ORG",2))) code(call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",UUID.randomUUID().toString()),bearer),403);
        assertThat(db.queryForList("SELECT state FROM exam_room_session WHERE period_id=1",String.class)).containsOnly("PREPARING");
    }

    ResponseEntity<JsonNode> call(HttpMethod method,String path,Object body,String bearer) {var headers=new HttpHeaders();if(bearer!=null)headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);return http.exchange(URI.create(http.getRootUri()+path),method,new HttpEntity<>(body,headers),JsonNode.class);}
    void code(ResponseEntity<JsonNode> response,int status) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);}
    String token(String type,long id) {var now=Instant.now();return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id)).issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(3600)).claim("principalType",type).build())).getTokenValue();}
}
