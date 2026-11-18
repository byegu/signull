package com.signull.service.event.internal;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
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

/** 감독관 확인 단축키(S15P31B104-229)의 확정·취소·자리 바꿈, 확정 중 분석 사건 억제, 권한을 실제 PostgreSQL에서 확인합니다. */
@Tag("integration") @Testcontainers
@DirtiesContext(classMode=DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=","auth.jwt.access-token-ttl=PT5M",
        "control.dispatch-enabled=false","control.service-token="+ManualDetectionIntegrationTest.KEY})
class ManualDetectionIntegrationTest {
    static final String KEY="test-only-analysis-service-key-32-bytes-minimum";
    static final String SEATS="{\"seats\":[{\"id\":\"s-a1\",\"label\":\"A1\"},{\"id\":\"s-a2\",\"label\":\"A2\"},{\"id\":\"s-b1\",\"label\":\"B1\"},{\"id\":\"s-b2\",\"label\":\"B2\"}]}";
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl);r.add("spring.datasource.username",POSTGRES::getUsername);r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;
    final HttpClient http=HttpClient.newHttpClient();
    final List<InputStream> streams=new ArrayList<>();

    @AfterEach void closeStreams() {
        for(var s:streams) { try { s.close(); } catch(Exception ignored) { } }
        streams.clear();
    }

    @BeforeEach void fixtures() {
        jdbc.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        jdbc.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','one','unused')");
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'시험','2026-11-20','RUNNING')");
        jdbc.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (27,1,'제 1 고사실','"+SEATS+"'),(28,1,'제 2 고사실','"+SEATS+"')");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','RUNNING')");
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,config_snapshot) VALUES (11,1,27,'RUNNING','LIVE','{}'),(12,1,28,'ENDED','LIVE','{}')");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role,credential_hash) VALUES(1,1,'감독관','PROCTOR','private-hash'),(2,1,'복도','HALLWAY','private-hash'),(3,1,'본부','HQ','private-hash'),(4,1,'다른 감독관','PROCTOR','private-hash')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES(1,27,1),(2,27,1),(3,27,1),(4,28,1),(1,28,1)");
    }

    @Test void confirmsSeatLikeServerDetectionThenCancelsOnSamePress() throws Exception {
        var stream=open(token("ORG",1));
        var created=press("A1",1);
        var data=created.getBody().path("data");
        assertThat(data.path("outcome").asText()).isEqualTo("CONFIRMED");
        assertThat(data.path("sessionId").asText()).isEqualTo("11");
        assertThat(data.path("activeSeatLabel").asText()).isEqualTo("A1");
        assertThat(data.path("previousSeatLabel").isNull()).isTrue();
        assertThat(created.getHeaders().getCacheControl()).contains("no-store");
        // 화면이 받는 메시지는 분석 사건과 같은 모양이다
        assertThat(stream.poll(5,TimeUnit.SECONDS)).contains("\"type\":\"EVENT_CREATED\"").contains("\"roomId\":\"27\"").contains("\"status\":\"OPEN\"")
                .contains("\"severity\":\"SUSPICIOUS\"").contains("\"seatId\":\"s-a1\"").contains("\"seatLabel\":\"A1\"").contains("\"message\":null");
        String eventId=data.path("eventId").asText();
        assertThat(manual(eventId)).isEqualTo("manual-1-s-a1:manual:s-a1:1:0:OPEN:MANUAL:true:PROCTOR:1.0");

        // 같은 자리를 다시 누르면 확정을 풀고 측정 모드로 돌아간다. 사건 행·버전·감독관 상태는 그대로, 알림 없음
        var cancelled=press("a1",1).getBody().path("data");
        assertThat(cancelled.path("outcome").asText()).isEqualTo("CANCELLED");
        assertThat(cancelled.path("eventId").asText()).isEqualTo(eventId);
        assertThat(cancelled.path("activeSeatLabel").isNull()).isTrue();
        assertThat(cancelled.path("delivered").asInt()).isZero();
        assertThat(manual(eventId)).isEqualTo("manual-1-s-a1:manual:s-a1:1:0:OPEN:MANUAL:false:PROCTOR:1.0");
        assertThat(jdbc.queryForObject("SELECT analysis_json->'analysis'->'releasedBy'->>'operatorId' FROM detection_event WHERE detection_event_id="+eventId,String.class)).isEqualTo("1");
        assertThat(stream.poll(300,TimeUnit.MILLISECONDS)).isNull();

        assertThat(state().path("activeSeatLabel").isNull()).isTrue();
        // 취소 뒤 같은 자리를 다시 누르면 새로 확정하고 다시 알린다
        var again=press("A1",2).getBody().path("data");
        assertThat(again.path("outcome").asText()).isEqualTo("CONFIRMED");
        assertThat(again.path("eventId").asText()).isNotEqualTo(eventId);
        assertThat(stream.poll(5,TimeUnit.SECONDS)).contains("\"type\":\"EVENT_CREATED\"").contains("\"seatLabel\":\"A1\"");
        assertThat(jdbc.queryForObject("SELECT string_agg(source_event_id||'='||(analysis_json->'analysis'->>'active'),',' ORDER BY detection_event_id) FROM detection_event",String.class))
                .isEqualTo("manual-1-s-a1=false,manual-2-s-a1=true");
    }

    @Test void otherSeatSwitchesFixedSeatAndKeepsSuppressing() throws Exception {
        press("A1",1);
        var stream=open(token("ORG",1));
        var switched=press("B2",2).getBody().path("data");
        assertThat(switched.path("outcome").asText()).isEqualTo("SWITCHED");
        assertThat(switched.path("previousSeatLabel").asText()).isEqualTo("A1");
        assertThat(switched.path("activeSeatLabel").asText()).isEqualTo("B2");
        assertThat(stream.poll(5,TimeUnit.SECONDS)).contains("\"type\":\"EVENT_CREATED\"").contains("\"seatLabel\":\"B2\"");
        assertThat(jdbc.queryForObject("SELECT string_agg(source_event_id||'='||(analysis_json->'analysis'->>'active'),',' ORDER BY detection_event_id) FROM detection_event",String.class))
                .isEqualTo("manual-1-s-a1=false,manual-2-s-b2=true");
        assertThat(callback("trk-x",1).getBody().path("data").path("outcome").asText()).isEqualTo("SUPPRESSED_MANUAL");
        assertThat(state().path("activeSeatLabel").asText()).isEqualTo("B2");
        assertThat(state().path("sessionId").asText()).isEqualTo("11");
        // 확정 중이 아닌 예전 자리(A1)를 누르면 취소가 아니라 그 자리로 다시 바꾼다
        assertThat(press("A1",1).getBody().path("data").path("outcome").asText()).isEqualTo("SWITCHED");
    }

    @Test void suppressesAnalyzerEventsOnlyWhileSeatIsFixed() throws Exception {
        // 확정 전 분석 사건은 그대로 만든다
        assertThat(callback("trk-before",1).getBody().path("data").path("outcome").asText()).isEqualTo("CREATED");
        press("A2",1);
        var stream=open(token("ORG",1));
        // 확정 중에는 자리와 상관없이 새 안경 사건도, 이전 사건 갱신도 저장·전달하지 않는다
        for(var sent:List.of(callback("trk-after",1),callback("trk-before",2))) {
            code(sent,200);
            assertThat(sent.getBody().path("data").path("outcome").asText()).isEqualTo("SUPPRESSED_MANUAL");
            assertThat(sent.getBody().path("data").path("applied").asBoolean()).isFalse();
        }
        assertThat(stream.poll(300,TimeUnit.MILLISECONDS)).isNull();
        assertThat(jdbc.queryForObject("SELECT string_agg(source_event_id||'@'||revision,',' ORDER BY detection_event_id) FROM detection_event",String.class))
                .isEqualTo("trk-before@1,manual-1-s-a2@1");
        // 확인 사건 전용 ID는 분석 콜백이 쓸 수 없다
        var reserved=callback("manual-1-s-a2",5);
        code(reserved,400);
        assertThat(reserved.getBody().path("error").path("details").path("field").asText()).isEqualTo("sourceEventId");

        // 취소하면 측정 모드: 분석 사건을 다시 받는다
        assertThat(press("A2",1).getBody().path("data").path("outcome").asText()).isEqualTo("CANCELLED");
        assertThat(callback("trk-after",2).getBody().path("data").path("outcome").asText()).isEqualTo("CREATED");
        assertThat(callback("trk-before",3).getBody().path("data").path("outcome").asText()).isEqualTo("UPDATED");
    }

    @Test void rejectsOtherRolesRoomsSeatsAndInactiveSession() {
        code(put("27","A1",null),401);
        code(put("27","A1",token("ORG",1)),403);
        code(put("27","A1",token("OPERATOR",3)),403);   // 본부
        code(put("27","A1",token("OPERATOR",4)),403);   // 배정되지 않은 고사실
        code(put("999","A1",token("OPERATOR",1)),403);  // 없는 고사실도 존재를 드러내지 않는다
        code(put("abc","A1",token("OPERATOR",1)),400);
        var seat=put("27","C9",token("OPERATOR",1));
        code(seat,404);
        assertThat(seat.getBody().path("error").path("code").asText()).isEqualTo("RESOURCE_NOT_FOUND");
        var hqState=client.exchange(URI.create(client.getRootUri()+"/api/v1/rooms/27/manual-detections"),HttpMethod.GET,
                new HttpEntity<>(bearer(token("OPERATOR",3))),JsonNode.class);
        code(hqState,403);
        var ended=put("28","A1",token("OPERATOR",1));
        code(ended,409);
        assertThat(ended.getBody().path("error").path("details").path("reason").asText()).isEqualTo("NO_ACTIVE_SESSION");
        assertThat(jdbc.queryForObject("SELECT count(*) FROM detection_event",Integer.class)).isZero();
    }

    ResponseEntity<JsonNode> put(String room,String seat,String bearer) {
        var headers=new HttpHeaders();if(bearer!=null) headers.setBearerAuth(bearer);
        return client.exchange(URI.create(client.getRootUri()+"/api/v1/rooms/"+room+"/manual-detections/"+seat),HttpMethod.POST,new HttpEntity<>(headers),JsonNode.class);
    }
    /** 고사실 27에서 담당자 operator 가 자리 키를 누른다. 200을 확인한다 */
    ResponseEntity<JsonNode> press(String seat,long operator) {
        var response=put("27",seat,token("OPERATOR",operator));
        code(response,200);
        return response;
    }
    JsonNode state() {
        var headers=new HttpHeaders();headers.setBearerAuth(token("OPERATOR",1));
        var response=client.exchange(URI.create(client.getRootUri()+"/api/v1/rooms/27/manual-detections"),HttpMethod.GET,new HttpEntity<>(headers),JsonNode.class);
        code(response,200);
        return response.getBody().path("data");
    }
    HttpHeaders bearer(String token) { var h=new HttpHeaders();h.setBearerAuth(token);return h; }
    String manual(String eventId) {
        return jdbc.queryForObject("SELECT source_event_id||':'||signal_key||':'||revision||':'||version||':'||status||':'||(analysis_json->'analysis'->>'source')||':'||"
                + "(analysis_json->'analysis'->>'active')||':'||(analysis_json->'analysis'->'confirmedBy'->>'role')||':'||(analysis_json->'seatCandidates'->0->>'score') "
                + "FROM detection_event WHERE detection_event_id="+eventId,String.class);
    }
    ResponseEntity<JsonNode> callback(String source,int revision) {
        var headers=new HttpHeaders();headers.setBearerAuth(KEY);headers.setContentType(MediaType.APPLICATION_JSON);
        String body="""
                {"schemaVersion":1,"revision":%d,"roomId":"27","severity":"SUSPICIOUS","signalKey":"ble:%s",
                 "firstObservedAt":"2026-11-20T01:12:00.000Z","lastObservedAt":"2026-11-20T01:12:31.000Z",
                 "seatCandidates":[{"seatId":"s-b1","seatLabel":"B1","score":0.7}],"message":null,
                 "analysis":{"pipeline":"gp-1","location":{"state":"CONFIRMED"},"dataKind":"LIVE"}}
                """.formatted(revision,source);
        return client.exchange(URI.create(client.getRootUri()+"/internal/v1/sessions/11/events/"+source),HttpMethod.PUT,new HttpEntity<>(body,headers),JsonNode.class);
    }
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
    String token(String type,long id) {
        var now=Instant.now();
        var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id))
                .issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();
        return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();
    }
    void code(ResponseEntity<JsonNode> response,int status) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);}
}
