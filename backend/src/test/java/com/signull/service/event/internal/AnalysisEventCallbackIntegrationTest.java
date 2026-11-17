package com.signull.service.event.internal;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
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

/** 분석 콜백의 멱등·revision 순서·감독관 상태 보존·내부 인증을 실제 PostgreSQL에서 확인합니다. */
@Tag("integration") @Testcontainers
@DirtiesContext(classMode=DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=","auth.jwt.access-token-ttl=PT5M",
        "control.service-token="+AnalysisEventCallbackIntegrationTest.KEY})
class AnalysisEventCallbackIntegrationTest {
    static final String KEY="test-only-analysis-service-key-32-bytes-minimum";
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl);r.add("spring.datasource.username",POSTGRES::getUsername);r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;
    @Autowired ObjectMapper mapper;
    final HttpClient http=HttpClient.newHttpClient();
    /** 테스트가 연 SSE 연결. 같은 컨텍스트의 허브에 구독자가 남지 않게 매 테스트 뒤 닫는다 */
    final List<InputStream> streams=new ArrayList<>();

    @AfterEach void closeStreams() {
        for(var s:streams) { try { s.close(); } catch(Exception ignored) { } }
        streams.clear();
    }

    @BeforeEach void fixtures() {
        jdbc.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        jdbc.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','one','unused')");
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'시험','2026-11-20','RUNNING')");
        jdbc.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (27,1,'101호','{}'),(28,1,'102호','{}')");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','RUNNING')");
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,config_snapshot) VALUES (11,1,27,'RUNNING','LIVE','{}'),(12,1,28,'ENDED','LIVE','{}')");
    }

    @Test void createsOnceIgnoresSameOrLowerRevisionAndDeliversAfterCommit() throws Exception {
        var stream=open(token());
        var created=put("11","trk-1",body(7,"SUSPICIOUS"),KEY);
        code(created,200);
        var data=created.getBody().path("data");
        assertThat(data.path("outcome").asText()).isEqualTo("CREATED");
        assertThat(data.path("applied").asBoolean()).isTrue();
        assertThat(data.path("revision").asInt()).isEqualTo(7);
        // 전달 수는 다른 테스트가 남긴 연결에 따라 달라질 수 있어 하한만 보고, 내 스트림 수신으로 확인한다
        assertThat(data.path("delivered").asInt()).isGreaterThanOrEqualTo(1);
        String got=stream.poll(5,TimeUnit.SECONDS);
        assertThat(got).contains("\"type\":\"EVENT_CREATED\"").contains("\"roomId\":\"27\"").contains("\"status\":\"OPEN\"").contains("\"seatLabel\":\"12\"");
        String eventId=data.path("eventId").asText();
        assertThat(row(eventId)).isEqualTo("7:0:OPEN:SUSPICIOUS:gp-1:12");

        // 같은 revision·같은 본문 재전송: 변경·전달 없음
        var dup=put("11","trk-1",body(7,"SUSPICIOUS"),KEY);
        code(dup,200);
        assertThat(dup.getBody().path("data").path("outcome").asText()).isEqualTo("DUPLICATE");
        assertThat(dup.getBody().path("data").path("applied").asBoolean()).isFalse();
        // 같은 revision·다른 본문: 명세 미정이라 변경 없이 무시하고 구분 가능한 결과를 준다
        var conflict=put("11","trk-1",body(7,"HIGH"),KEY);
        code(conflict,200);
        assertThat(conflict.getBody().path("data").path("outcome").asText()).isEqualTo("REVISION_CONFLICT_IGNORED");
        // 낮은 revision: 무시
        var stale=put("11","trk-1",body(3,"HIGH"),KEY);
        code(stale,200);
        assertThat(stale.getBody().path("data").path("outcome").asText()).isEqualTo("STALE_IGNORED");
        assertThat(stale.getBody().path("data").path("revision").asInt()).isEqualTo(7);
        assertThat(row(eventId)).isEqualTo("7:0:OPEN:SUSPICIOUS:gp-1:12");
        assertThat(stream.poll(300,TimeUnit.MILLISECONDS)).as("무시된 요청은 보내지 않는다").isNull();
        assertThat(jdbc.queryForObject("SELECT count(*) FROM detection_event",Integer.class)).isEqualTo(1);
    }

    @Test void higherRevisionUpdatesAnalysisButKeepsProctorStatusAndFieldResult() throws Exception {
        String eventId=put("11","trk-2",body(1,"SUSPICIOUS"),KEY).getBody().path("data").path("eventId").asText();
        jdbc.update("UPDATE detection_event SET status='REVIEWING', field_result='NOT_FOUND', version=version+1 WHERE detection_event_id=?",Long.parseLong(eventId));
        var stream=open(token());

        ObjectNode next=body(2,"HIGH");
        next.putNull("seatCandidates");
        next.put("lastObservedAt","2026-11-20T01:13:00Z");
        var updated=put("11","trk-2",next,KEY);
        code(updated,200);
        assertThat(updated.getBody().path("data").path("outcome").asText()).isEqualTo("UPDATED");
        assertThat(updated.getBody().path("data").path("eventVersion").asText()).isEqualTo("2");
        assertThat(jdbc.queryForObject("SELECT revision||':'||status||':'||field_result||':'||severity||':'||jsonb_typeof(analysis_json->'seatCandidates')||':'||last_observed_at AT TIME ZONE 'UTC' FROM detection_event WHERE detection_event_id="+eventId,String.class))
                .isEqualTo("2:REVIEWING:NOT_FOUND:HIGH:null:2026-11-20 01:13:00");
        assertThat(stream.poll(5,TimeUnit.SECONDS)).contains("\"type\":\"EVENT_UPDATED\"").contains("\"status\":\"REVIEWING\"").contains("\"seatCandidates\":null");

        // 빈 후보([])는 null과 구분해 저장한다
        ObjectNode hold=body(3,"HIGH");
        hold.putArray("seatCandidates");
        code(put("11","trk-2",hold,KEY),200);
        assertThat(jdbc.queryForObject("SELECT jsonb_typeof(analysis_json->'seatCandidates')||':'||jsonb_array_length(analysis_json->'seatCandidates') FROM detection_event WHERE detection_event_id="+eventId,String.class)).isEqualTo("array:0");
    }

    @Test void seatLabelsComeFromSessionLayoutBySeatId() {
        // 화면은 좌석 번호로 좌석을 찾으므로, 분석기가 표기를 빼거나 다르게 보내도 배치의 번호로 맞춘다
        jdbc.execute("UPDATE exam_room SET layout_json='{\"seats\":[{\"id\":\"s-12\",\"label\":\"B9\"}]}' WHERE exam_room_id=27");
        jdbc.execute("UPDATE exam_room_session SET config_snapshot='{\"layout\":{\"seats\":[{\"id\":\"s-12\",\"label\":\"A3\"},{\"id\":\"s-13\",\"label\":\"A4\"}]}}' WHERE session_id=11");
        ObjectNode sent=body(1,"SUSPICIOUS");
        sent.putArray("seatCandidates").add(mapper.createObjectNode().put("seatId","s-12").put("seatLabel","P1").put("score",0.8))
                .add(mapper.createObjectNode().put("seatId","s-13").put("score",0.1)).add(mapper.createObjectNode().put("seatId","s-99").put("score",0.1));
        String eventId=put("11","trk-4",sent,KEY).getBody().path("data").path("eventId").asText();
        String labels="SELECT string_agg(coalesce(c->>'seatLabel','-'),',') FROM detection_event, jsonb_array_elements(analysis_json->'seatCandidates') c WHERE detection_event_id=";
        // 시작 때 고정한 배치가 지금 고사실 배치보다 먼저, 배치에 없는 좌석은 보낸 그대로
        assertThat(jdbc.queryForObject(labels+eventId,String.class)).isEqualTo("A3,A4,-");
        // 고정 구성이 없는 세션은 지금 고사실 배치를 쓴다
        jdbc.execute("UPDATE exam_room_session SET config_snapshot='{}' WHERE session_id=11");
        code(put("11","trk-4",body(2,"SUSPICIOUS"),KEY),200);
        assertThat(jdbc.queryForObject(labels+eventId,String.class)).isEqualTo("B9");
    }

    @Test void rejectsBadAuthBodySessionAndEndedSession() {
        code(put("11","trk-3",body(1,"SUSPICIOUS"),null),401);
        code(put("11","trk-3",body(1,"SUSPICIOUS"),"wrong-key"),401);
        // 사용자 JWT로는 내부 콜백을 쓸 수 없다
        var userJwt=put("11","trk-3",body(1,"SUSPICIOUS"),token());
        code(userJwt,401);
        assertThat(userJwt.getBody().path("error").path("code").asText()).isEqualTo("AUTH_REQUIRED");

        invalid(body(1,"CRITICAL"),"severity");
        ObjectNode withStatus=body(1,"SUSPICIOUS");withStatus.put("status","CLOSED");invalid(withStatus,"status");
        ObjectNode noSeats=body(1,"SUSPICIOUS");noSeats.remove("seatCandidates");invalid(noSeats,"seatCandidates");
        ObjectNode noSignal=body(1,"SUSPICIOUS");noSignal.remove("signalKey");invalid(noSignal,"signalKey");
        ObjectNode zero=body(0,"SUSPICIOUS");invalid(zero,"revision");
        ObjectNode schema=body(1,"SUSPICIOUS");schema.put("schemaVersion",2);invalid(schema,"schemaVersion");
        ObjectNode room=body(1,"SUSPICIOUS");room.put("roomId","28");invalid(room,"roomId");
        ObjectNode order=body(1,"SUSPICIOUS");order.put("lastObservedAt","2026-11-20T01:11:00Z");invalid(order,"lastObservedAt");
        ObjectNode noAnalysis=body(1,"SUSPICIOUS");noAnalysis.remove("analysis");invalid(noAnalysis,"analysis");
        code(put("abc","trk-3",body(1,"SUSPICIOUS"),KEY),400);

        var missing=put("999","trk-3",body(1,"SUSPICIOUS"),KEY);
        code(missing,404);
        assertThat(missing.getBody().path("error").path("code").asText()).isEqualTo("RESOURCE_NOT_FOUND");
        ObjectNode endedBody=body(1,"SUSPICIOUS");endedBody.put("roomId","28");
        var ended=put("12","trk-3",endedBody,KEY);
        code(ended,409);
        assertThat(ended.getBody().path("error").path("code").asText()).isEqualTo("SESSION_STATE_CONFLICT");
        assertThat(ended.getBody().path("meta").path("requestId").asText()).isNotBlank();
        assertThat(jdbc.queryForObject("SELECT count(*) FROM detection_event",Integer.class)).isZero();
    }

    void invalid(ObjectNode body,String field) {
        var response=put("11","trk-3",body,KEY);
        code(response,400);
        assertThat(response.getBody().path("error").path("code").asText()).isEqualTo("INVALID_REQUEST");
        assertThat(response.getBody().path("error").path("details").path("field").asText()).as(field).isEqualTo(field);
    }
    ObjectNode body(int revision,String severity) {
        try {
            return (ObjectNode)mapper.readTree("""
                {"schemaVersion":1,"revision":%d,"roomId":"27","severity":"%s","signalKey":"ble:trk-1",
                 "firstObservedAt":"2026-11-20T01:12:00.000Z","lastObservedAt":"2026-11-20T01:12:31.000Z",
                 "seatCandidates":[{"seatId":"s-12","seatLabel":"12","score":0.91}],"message":null,
                 "analysis":{"pipeline":"gp-1","location":{"state":"CONFIRMED","posteriorType":"hmm_seat_posterior_uncalibrated"},"dataKind":"LIVE"}}
                """.formatted(revision,severity));
        } catch(Exception e) { throw new IllegalStateException(e); }
    }
    String row(String eventId) {
        return jdbc.queryForObject("SELECT revision||':'||version||':'||status||':'||severity||':'||(analysis_json->'analysis'->>'pipeline')||':'||(analysis_json->'seatCandidates'->0->>'seatLabel') FROM detection_event WHERE detection_event_id="+eventId,String.class);
    }
    ResponseEntity<JsonNode> put(String session,String source,JsonNode body,String bearer) {
        var headers=new HttpHeaders();if(bearer!=null) headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);
        return client.exchange(URI.create(client.getRootUri()+"/internal/v1/sessions/"+session+"/events/"+source),HttpMethod.PUT,new HttpEntity<>(body.toString(),headers),JsonNode.class);
    }
    /** 기관 계정으로 실시간 스트림을 열고 data 줄을 큐에 넣는다. */
    LinkedBlockingQueue<String> open(String bearer) throws Exception {
        var request=HttpRequest.newBuilder(URI.create(client.getRootUri()+"/api/v1/events/stream")).header("Accept","text/event-stream").header("Authorization","Bearer "+bearer).build();
        var response=http.send(request,HttpResponse.BodyHandlers.ofInputStream());
        streams.add(response.body());
        assertThat(response.statusCode()).isEqualTo(200);
        var reader=new BufferedReader(new InputStreamReader(response.body(),StandardCharsets.UTF_8));
        assertThat(List.of(reader.readLine(),reader.readLine())).contains("retry:3000",":connected");
        var lines=new LinkedBlockingQueue<String>();
        Thread.ofVirtual().start(() -> { try { for(String line;(line=reader.readLine())!=null;) if(line.startsWith("data:")) lines.add(line); } catch(Exception closed) { } });
        return lines;
    }
    String token() {var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject("1").issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType","ORG").build();return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();}
    void code(ResponseEntity<JsonNode> response,int status) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);}
}
