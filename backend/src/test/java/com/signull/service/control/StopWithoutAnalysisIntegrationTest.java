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
 * 분석 서버가 설정되지 않은 환경의 교시 종료(S15P31B104-217).
 * 종료 요청이 바로 적용되어 세션·교시·시험이 끝나고, 세션마다 종료 보고서가 생기며, 종료 뒤 현장 결과는 새 개정판에 반영됩니다.
 */
@Tag("integration") @Testcontainers @DirtiesContext
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
    "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
    "auth.jwt.access-token-ttl=PT5M","control.dispatch-enabled=false","control.analysis-base-url="})
class StopWithoutAnalysisIntegrationTest {
    @Container static final PostgreSQLContainer<?> PG=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void db(DynamicPropertyRegistry r) {r.add("spring.datasource.url",PG::getJdbcUrl);r.add("spring.datasource.username",PG::getUsername);r.add("spring.datasource.password",PG::getPassword);}
    @Autowired TestRestTemplate http; @Autowired JdbcTemplate db; @Autowired JwtEncoder encoder; @Autowired com.signull.service.event.EventStore events; @Autowired ObjectMapper json;
    String org;

    @BeforeEach void fixtures() {
        db.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        db.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES(1,'기관','one','unused')");
        db.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES(1,1,'시험',CURRENT_DATE,'PREPARING')");
        db.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES(1,1,1,'1교시',now()-interval '1 minute',now()+interval '1 hour','PREPARING')");
        String layout="{\"schemaVersion\":1,\"unit\":\"m\",\"origin\":\"FRONT_LEFT\",\"width\":10,\"depth\":8,\"height\":3,\"boundary\":[[0,0],[10,0],[10,8],[0,8]],\"objects\":[],\"seats\":[],\"zones\":[]}";
        for(int room=1;room<=2;room++) {
            db.update("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json,layout_confirmed) VALUES(?,1,?,CAST(? AS jsonb),true)",room,"방"+room,layout);
            // 시작 명령 없이 준비 중인 세션(분석 서버가 없는 개발 서버의 실제 모습). 설정 스냅샷도 없다
            db.update("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,control_json) VALUES(?,1,?,'PREPARING','SYNTHETIC','{}')",room,room);
        }
        db.execute("""
            INSERT INTO detection_event(detection_event_id,session_id,source_event_id,revision,signal_key,severity,status,analysis_json,first_observed_at,last_observed_at)
            VALUES(1,1,'e-1',1,'dev','SUSPICIOUS','OPEN','{}',now(),now())""");
        db.execute("SELECT setval(pg_get_serial_sequence('detection_event','detection_event_id'),100)");
        org=token("ORG",1);
    }

    @Test void stopAppliesImmediatelyAndCreatesReportsThenLateFieldResultMakesNewRevision() {
        var stop=call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",UUID.randomUUID().toString()),org);
        code(stop,202);
        var receipt=stop.getBody().path("data");
        assertThat(receipt.path("state").asText()).isEqualTo("ENDED");
        assertThat(receipt.path("sessions")).extracting(s->s.path("state").asText()).containsOnly("ENDED");
        assertThat(db.queryForList("SELECT state FROM exam_room_session ORDER BY session_id",String.class)).containsExactly("ENDED","ENDED");
        assertThat(db.queryForObject("SELECT count(*) FROM exam_room_session WHERE ended_at IS NULL OR started_at IS NULL OR started_at > ended_at",Integer.class)).isZero();
        assertThat(db.queryForObject("SELECT status FROM exam_period WHERE period_id=1",String.class)).isEqualTo("ENDED");
        assertThat(db.queryForObject("SELECT status FROM exam WHERE exam_id=1",String.class)).isEqualTo("ENDED");
        // 분석 서버로 보낼 명령이 남지 않는다
        assertThat(db.queryForList("SELECT state FROM session_control_command",String.class)).containsOnly("APPLIED");
        // 세션마다 보고서 1개, 미처리 사건 1건이 들어간다
        assertThat(db.queryForObject("SELECT count(*) FROM exam_report WHERE revision_no=1",Integer.class)).isEqualTo(2);
        var list=call(HttpMethod.GET,"/api/v1/reports?periodId=1",null,org);
        code(list,200);
        assertThat(list.getBody().path("data").path("items")).hasSize(2);

        // 종료 뒤 같은 요청을 다시 보내면 처음 영수증, 새 요청은 거부
        var again=call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",receipt.path("commandId").asText()),org);
        code(again,202);
        assertThat(again.getBody().path("data")).isEqualTo(receipt);
        code(call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",UUID.randomUUID().toString()),org),409);

        // 미처리 사건에 종료 뒤 현장 결과가 들어오면 그 세션 보고서만 새 개정판이 된다
        var result=call(HttpMethod.POST,"/api/v1/events/1/actions",Map.of("requestId",UUID.randomUUID().toString(),"actionType","FIELD_RESULT",
                "actedAt",Instant.now().toString(),"actor",Map.of("organizationId","1"),"result","NO_DEVICE"),org);
        code(result,201);
        assertThat(db.queryForList("SELECT revision_no FROM exam_report WHERE session_id=1 ORDER BY revision_no",Integer.class)).containsExactly(1,2);
        assertThat(db.queryForList("SELECT revision_no FROM exam_report WHERE session_id=2",Integer.class)).containsExactly(1);
        assertThat(db.queryForObject("SELECT summary_json::text FROM exam_report WHERE session_id=1 AND revision_no=2",String.class)).contains("NO_DEVICE");
    }

    @Test void periodBeforeScheduledStartIsNotEnded() {
        // 앞 교시를 끝낸 직후 다음 교시를 잘못 눌러도 예정 시작 전이면 잠기지 않는다
        db.execute("UPDATE exam_period SET scheduled_start=now()+interval '1 hour',scheduled_end=now()+interval '2 hours' WHERE period_id=1");
        var stop=call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",UUID.randomUUID().toString()),org);
        code(stop,409);
        assertThat(stop.getBody().path("error").path("details").toString()+stop.getBody().path("error").path("code").asText()).contains("PERIOD_NOT_STARTED");
        assertThat(db.queryForList("SELECT state FROM exam_room_session ORDER BY session_id",String.class)).containsExactly("PREPARING","PREPARING");
        assertThat(db.queryForObject("SELECT count(*) FROM period_control_request",Integer.class)).isZero();
    }

    @Test void startedPeriodCanEndEvenBeforeScheduledStart() {
        // 시작 명령을 받은 교시는 예정 시작 전이어도 끝낼 수 있다(STARTING 에 멈추지 않게)
        db.execute("UPDATE exam_period SET scheduled_start=now()+interval '1 hour',scheduled_end=now()+interval '2 hours',status='STARTING' WHERE period_id=1");
        db.execute("UPDATE exam_room_session SET state='STARTING',config_snapshot='{}'");
        code(call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",UUID.randomUUID().toString()),org),202);
        assertThat(db.queryForList("SELECT state FROM exam_room_session ORDER BY session_id",String.class)).containsExactly("ENDED","ENDED");
        assertThat(db.queryForObject("SELECT count(*) FROM exam_room_session WHERE started_at > ended_at",Integer.class)).isZero();
    }

    @Test void runningAndStoppingSessionsEndLocallyKeepingTheFirstStopTime() {
        db.execute("UPDATE exam_room_session SET state='RUNNING',config_snapshot='{}',started_at=now()-interval '10 minutes' WHERE session_id=1");
        db.execute("UPDATE exam_room_session SET state='STOPPING',config_snapshot='{}',started_at=now()-interval '10 minutes',ended_at=now()-interval '1 minute' WHERE session_id=2");
        db.execute("UPDATE exam_period SET status='STOPPING' WHERE period_id=1");
        var firstStop=db.queryForObject("SELECT ended_at FROM exam_room_session WHERE session_id=2",java.sql.Timestamp.class);
        var started=db.queryForObject("SELECT started_at FROM exam_room_session WHERE session_id=1",java.sql.Timestamp.class);
        code(call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",UUID.randomUUID().toString()),org),202);
        assertThat(db.queryForList("SELECT state FROM exam_room_session ORDER BY session_id",String.class)).containsExactly("ENDED","ENDED");
        assertThat(db.queryForObject("SELECT ended_at FROM exam_room_session WHERE session_id=2",java.sql.Timestamp.class)).isEqualTo(firstStop);
        assertThat(db.queryForObject("SELECT started_at FROM exam_room_session WHERE session_id=1",java.sql.Timestamp.class)).isEqualTo(started);
        assertThat(db.queryForObject("SELECT config_snapshot::text FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo("{}");
        assertThat(db.queryForObject("SELECT count(*) FROM exam_report",Integer.class)).isEqualTo(2);
    }

    @Test void alreadyEndedSessionsAreLeftAloneWhenTheRestEnd() {
        db.execute("UPDATE exam_room_session SET state='ENDED',config_snapshot='{}',started_at=now()-interval '10 minutes',ended_at=now()-interval '5 minutes',version=3 WHERE session_id=1");
        db.execute("UPDATE exam_room_session SET state='RUNNING',config_snapshot='{}',started_at=now()-interval '10 minutes' WHERE session_id=2");
        db.execute("UPDATE exam_period SET status='RUNNING' WHERE period_id=1");
        var stop=call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",UUID.randomUUID().toString()),org);
        code(stop,202);
        assertThat(stop.getBody().path("data").path("sessions")).extracting(x->x.path("sessionId").asText()).containsExactly("2");
        assertThat(db.queryForObject("SELECT version FROM exam_room_session WHERE session_id=1",Integer.class)).isEqualTo(3);
        assertThat(db.queryForObject("SELECT status FROM exam_period WHERE period_id=1",String.class)).isEqualTo("ENDED");
    }

    @Test void eventLandingInAnEndedSessionRefreshesItsReport() {
        code(call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",UUID.randomUUID().toString()),org),202);
        // 모든 세션이 끝난 고사실 1에 사건이 오면 끝난 세션에 저장되고, 그 세션 보고서가 새 개정판이 된다
        var input=json.createObjectNode().put("roomId","1").put("sourceEventId","late-1").put("severity","HIGH");
        events.record(1,input);
        assertThat(db.queryForList("SELECT revision_no FROM exam_report WHERE session_id=1 ORDER BY revision_no",Integer.class)).containsExactly(1,2);
    }

    ResponseEntity<JsonNode> call(HttpMethod method,String path,Object body,String bearer) {var headers=new HttpHeaders();if(bearer!=null)headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);return http.exchange(URI.create(http.getRootUri()+path),method,new HttpEntity<>(body,headers),JsonNode.class);}
    void code(ResponseEntity<JsonNode> response,int status) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);}
    String token(String type,long id) {var now=Instant.now();return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id)).issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(3600)).claim("principalType",type).build())).getTokenValue();}
}
