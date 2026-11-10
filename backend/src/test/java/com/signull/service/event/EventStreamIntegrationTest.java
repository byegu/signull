package com.signull.service.event;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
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

@Tag("integration") @Testcontainers
@DirtiesContext(classMode=DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={"signull.dev-proctor.enabled=true",
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=","auth.jwt.access-token-ttl=PT5M"})
class EventStreamIntegrationTest {
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl);r.add("spring.datasource.username",POSTGRES::getUsername);r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;
    final HttpClient http=HttpClient.newHttpClient();

    @BeforeEach void fixtures() {
        jdbc.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        jdbc.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','one','unused'),(2,'기관2','two','unused')");
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'시험','2026-11-10','RUNNING')");
        jdbc.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (1,1,'101호','{}'),(2,1,'102호','{}'),(3,2,'외부','{}'),(4,1,'세션 없음','{}')");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','RUNNING')");
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,config_snapshot) VALUES (11,1,1,'RUNNING','SYNTHETIC','{}'),(12,1,2,'RUNNING','SYNTHETIC','{}')");
        // 같은 고사실의 지난 교시 세션에 닫히지 않은 사건이 남아 있다
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (2,1,2,'지난 교시',now()-interval '3 hour',now()-interval '2 hour','ENDED')");
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,config_snapshot) VALUES (9,2,1,'ENDED','SYNTHETIC','{}')");
        jdbc.execute("INSERT INTO detection_event(session_id,source_event_id,revision,signal_key,severity,status,analysis_json,first_observed_at,last_observed_at) VALUES (9,'old',1,'dev','HIGH','OPEN','{}',now()-interval '3 hour',now()-interval '3 hour')");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (3,1,'감독관','PROCTOR')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (3,1,1)");
    }

    @Test void deliversPublishedMessageOnlyToConnectionsWatchingTheRoom() throws Exception {
        var proctor=open(token("OPERATOR",3));
        var org=open(token("ORG",1));

        var room2=publish(token("ORG",1),"2");
        code(room2,200);
        assertThat(room2.getBody().path("data").path("delivered").asInt()).isEqualTo(1);
        assertThat(org.poll(5,TimeUnit.SECONDS)).contains("\"roomId\":\"2\"");

        // 시험 중(RUNNING)인 감독관도 배정 고사실 사건을 받는다
        var room1=publish(token("OPERATOR",3),"1");
        assertThat(room1.getBody().path("data").path("delivered").asInt()).isEqualTo(2);
        String got=proctor.poll(5,TimeUnit.SECONDS);
        assertThat(got).startsWith("data:").contains("\"roomId\":\"1\"").contains("\"type\":\"EVENT_CREATED\"").contains("\"messageId\"");
        assertThat(proctor.poll(300,TimeUnit.MILLISECONDS)).as("102호 메시지는 감독관에게 가지 않는다").isNull();
    }

    @Test void storesEventInRoomSessionAndUpdatesSameSourceEvent() {
        var first=publish(token("ORG",1),"1");
        code(first,200);
        var data=first.getBody().path("data");
        assertThat(data.path("type").asText()).isEqualTo("EVENT_CREATED");
        assertThat(data.path("sessionId").asText()).isEqualTo("11");
        String eventId=data.path("eventId").asText();
        assertThat(jdbc.queryForObject("SELECT source_event_id||':'||severity||':'||version||':'||(analysis_json->'seatCandidates'->0->>'seatLabel') FROM detection_event WHERE detection_event_id="+eventId,String.class))
                .isEqualTo("301:HIGH:0:C3");

        var again=publish(token("ORG",1),"1");
        assertThat(again.getBody().path("data").path("type").asText()).isEqualTo("EVENT_UPDATED");
        assertThat(again.getBody().path("data").path("eventId").asText()).isEqualTo(eventId);
        assertThat(again.getBody().path("data").path("eventVersion").asText()).isEqualTo("1");

        var list=client.exchange(URI.create(client.getRootUri()+"/api/v1/sessions/11/events"),HttpMethod.GET,new HttpEntity<>(auth(token("ORG",1))),JsonNode.class);
        code(list,200);
        assertThat(list.getBody().path("data").path("items").findValuesAsText("eventId")).containsExactly(eventId);
        assertThat(list.getBody().path("data").path("items").get(0).path("revision").asInt()).isEqualTo(2);

        // 시험을 고르지 않은 대시보드는 고사실 단위로 읽는다. 좌석 후보도 함께 온다
        var room=client.exchange(URI.create(client.getRootUri()+"/api/v1/rooms/1/events"),HttpMethod.GET,new HttpEntity<>(auth(token("ORG",1))),JsonNode.class);
        code(room,200);
        assertThat(room.getBody().path("data").path("items").findValuesAsText("eventId")).as("지난 세션 사건은 빠진다").containsExactly(eventId);
        var item=room.getBody().path("data").path("items").get(0);
        assertThat(item.path("eventId").asText()).isEqualTo(eventId);
        assertThat(item.path("roomId").asText()).isEqualTo("1");
        assertThat(item.path("seatCandidates").get(0).path("seatLabel").asText()).isEqualTo("C3");
        code(client.exchange(URI.create(client.getRootUri()+"/api/v1/rooms/3/events"),HttpMethod.GET,new HttpEntity<>(auth(token("ORG",1))),JsonNode.class),403);
        // 시험 중(RUNNING)에도 감독관은 배정 고사실 사건과 배치를 본다. 미배정 고사실은 막힌다
        var proctorRoom=client.exchange(URI.create(client.getRootUri()+"/api/v1/rooms/1/events"),HttpMethod.GET,new HttpEntity<>(auth(token("OPERATOR",3))),JsonNode.class);
        code(proctorRoom,200);
        assertThat(proctorRoom.getBody().path("data").path("items").findValuesAsText("eventId")).contains(eventId);
        code(client.exchange(URI.create(client.getRootUri()+"/api/v1/rooms/1"),HttpMethod.GET,new HttpEntity<>(auth(token("OPERATOR",3))),JsonNode.class),200);
        code(client.exchange(URI.create(client.getRootUri()+"/api/v1/rooms/2/events"),HttpMethod.GET,new HttpEntity<>(auth(token("OPERATOR",3))),JsonNode.class),403);

        var noSession=publish(token("ORG",1),"4");
        code(noSession,409);
        assertThat(noSession.getBody().path("error").path("code").asText()).isEqualTo("SESSION_REQUIRED");
    }

    @Test void rejectsAnonymousOtherOrganizationRoomAndBadBody() throws Exception {
        var anonymous=http.send(HttpRequest.newBuilder(URI.create(client.getRootUri()+"/api/v1/events/stream")).header("Accept","text/event-stream").build(),HttpResponse.BodyHandlers.discarding());
        assertThat(anonymous.statusCode()).isEqualTo(401);
        code(publish(token("ORG",1),"3"),403);
        code(publish(null,"1"),401);
        code(publish(token("ORG",1),"abc"),400);
    }

    /** 스트림을 열고 data 줄을 큐에 넣는다. 연결 확인 주석이 올 때까지 기다린다. */
    LinkedBlockingQueue<String> open(String bearer) throws Exception {
        var request=HttpRequest.newBuilder(URI.create(client.getRootUri()+"/api/v1/events/stream"))
                .header("Accept","text/event-stream").header("Authorization","Bearer "+bearer).build();
        var response=http.send(request,HttpResponse.BodyHandlers.ofInputStream());
        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(response.headers().firstValue("Content-Type")).hasValueSatisfying(v -> assertThat(v).startsWith("text/event-stream"));
        var reader=new BufferedReader(new InputStreamReader(response.body(),StandardCharsets.UTF_8));
        assertThat(List.of(reader.readLine(),reader.readLine())).contains("retry:3000",":connected");
        var lines=new LinkedBlockingQueue<String>();
        Thread.ofVirtual().start(() -> { try { for(String line;(line=reader.readLine())!=null;) if(line.startsWith("data:")) lines.add(line); } catch(Exception closed) { } });
        return lines;
    }
    ResponseEntity<JsonNode> publish(String bearer,String roomId) {
        var headers=auth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);
        String body="{\"event\":{\"eventId\":\"301\",\"roomId\":\""+roomId+"\",\"severity\":\"HIGH\",\"status\":\"OPEN\",\"lastObservedAt\":\"2026-11-10T01:55:10Z\",\"seatCandidates\":[{\"seatLabel\":\"C3\",\"score\":0.7}]}}";
        return client.exchange(URI.create(client.getRootUri()+DevEventPublishController.PATH),HttpMethod.POST,new HttpEntity<>(body,headers),JsonNode.class);
    }
    HttpHeaders auth(String bearer) {var headers=new HttpHeaders();if(bearer!=null) headers.setBearerAuth(bearer);return headers;}
    String token(String type,long id) {var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id)).issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();}
    void code(ResponseEntity<JsonNode> response,int status) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);}
}
