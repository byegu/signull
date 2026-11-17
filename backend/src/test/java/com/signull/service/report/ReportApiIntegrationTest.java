package com.signull.service.report;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.net.URI;
import java.time.Instant;
import java.util.*;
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
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=","auth.jwt.access-token-ttl=PT5M"})
class ReportApiIntegrationTest {
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl);r.add("spring.datasource.username",POSTGRES::getUsername);r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;

    String org;

    @BeforeEach void fixtures() {
        jdbc.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        jdbc.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','one','unused'),(2,'기관2','two','unused')");
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'내 시험','2026-11-10','RUNNING'),(2,2,'외부','2026-11-10','ENDED')");
        jdbc.execute("""
                INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES
                (1,1,1,'1교시 국어',now()-interval '2 hour',now()-interval '1 hour','ENDED'),
                (2,2,1,'외부',now()-interval '2 hour',now()-interval '1 hour','ENDED'),
                (3,1,2,'2교시 수학',now(),now()+interval '1 hour','RUNNING')""");
        jdbc.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (1,1,'101호','{}'),(2,1,'102호','{}'),(3,2,'외부','{}')");
        String snapshot="'{\"layoutVersion\":3,\"configHash\":\"hash-1\",\"policyVersion\":\"control-mvp-v1\"}'";
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,config_snapshot,started_at,ended_at) VALUES "
                +"(1,1,1,'ENDED','SYNTHETIC',"+snapshot+",'2026-11-10T00:00:00Z','2026-11-10T01:00:00Z'),"
                +"(2,1,2,'ENDED','LIVE',"+snapshot+",'2026-11-10T00:00:00Z','2026-11-10T01:00:00Z'),"
                +"(3,2,3,'ENDED','LIVE',"+snapshot+",'2026-11-10T00:00:00Z','2026-11-10T01:00:00Z'),"
                +"(4,3,1,'RUNNING','LIVE',"+snapshot+",'2026-11-10T02:00:00Z',NULL)");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (1,1,'본부','HQ'),(2,1,'복도','HALLWAY'),(3,1,'감독관','PROCTOR')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (2,1,1),(3,1,1)");
        jdbc.execute("""
                INSERT INTO detection_event(detection_event_id,session_id,source_event_id,revision,signal_key,severity,status,field_result,analysis_json,first_observed_at,last_observed_at) VALUES
                (1,1,'a-1',2,'opaque-1','HIGH','OPEN',NULL,'{"secretAnalysis":true}','2026-11-10T00:10:00Z','2026-11-10T00:12:00Z'),
                (2,1,'a-2',1,'opaque-2','INFO','CLOSED','NO_DEVICE','{}','2026-11-10T00:20:00Z','2026-11-10T00:21:00Z'),
                (3,2,'a-3',1,'opaque-3','SUSPICIOUS','OPEN',NULL,'{}','2026-11-10T00:30:00Z','2026-11-10T00:31:00Z')""");
        jdbc.execute("""
                INSERT INTO event_action(detection_event_id,request_id,action_type,recorder_operator_id,actor_json,note,acted_at,recorded_at)
                VALUES (1,'00000000-0000-4000-8000-000000000001','HQ_ACK',1,'{}','확인함','2026-11-10T00:13:00Z','2026-11-10T00:13:01Z')""");
        jdbc.execute("""
                INSERT INTO sensor_node(sensor_node_id,organization_id,exam_room_id,node_uid,label,placement_json,capabilities_json,status)
                VALUES (1,1,1,'node-1','센서1','{}','{}','UNKNOWN')""");
        jdbc.execute("INSERT INTO sensor_fault(session_id,sensor_node_id,fault_type,started_at,recovered_at,detail_json) VALUES (1,1,'HEARTBEAT_LOST','2026-11-10T00:40:00Z',NULL,'{}')");
        org=token("ORG",1);
    }

    @Test void generatesSnapshotOnceAndRevisesOnlyWhenRecordsChange() {
        var first=call(HttpMethod.POST,"/api/v1/sessions/1/reports",org);code(first,202,null);
        var data=first.getBody().path("data");
        assertThat(data.path("reportId").isTextual()).isTrue();
        assertThat(data.path("revisionNo").asInt()).isEqualTo(1);
        assertThat(data.path("status").asText()).isEqualTo("COMPLETED");
        assertThat(data.path("created").asBoolean()).isTrue();
        String reportId=data.path("reportId").asText();

        var again=call(HttpMethod.POST,"/api/v1/sessions/1/reports",token("OPERATOR",1));code(again,202,null);
        assertThat(again.getBody().path("data").path("reportId").asText()).isEqualTo(reportId);
        assertThat(again.getBody().path("data").path("created").asBoolean()).isFalse();
        assertThat(jdbc.queryForObject("SELECT count(*) FROM exam_report",Integer.class)).isEqualTo(1);

        var detail=call(HttpMethod.GET,"/api/v1/reports/"+reportId,org);code(detail,200,null);
        var report=detail.getBody().path("data");
        assertThat(report.path("laterRecordsExist").asBoolean()).isFalse();
        assertThat(report.path("closedAt").asText()).isEqualTo("2026-11-10T01:00:00Z");
        assertThat(report.path("examName").asText()).isEqualTo("내 시험");
        assertThat(report.path("periodNo").asInt()).isEqualTo(1);
        assertThat(report.path("periodName").asText()).isEqualTo("1교시 국어");
        assertThat(report.path("roomId").asText()).isEqualTo("1");
        assertThat(report.path("roomName").asText()).isEqualTo("101호");
        var summary=report.path("summary");
        assertThat(summary.path("incidentCount").asInt()).isEqualTo(2);
        assertThat(summary.path("bySeverity").path("HIGH").asInt()).isEqualTo(1);
        assertThat(summary.path("bySeverity").path("INFO").asInt()).isEqualTo(1);
        assertThat(summary.path("noDeviceCount").asInt()).isEqualTo(1);
        assertThat(summary.path("pendingCount").asInt()).isEqualTo(1);
        assertThat(summary.path("sensorFaultCount").asInt()).isEqualTo(1);
        assertThat(summary.path("unrecoveredSensorFaultCount").asInt()).isEqualTo(1);
        assertThat(report.path("conditions").path("dataKind").asText()).isEqualTo("SYNTHETIC");
        assertThat(report.path("conditions").path("layoutVersion").asInt()).isEqualTo(3);
        assertThat(report.path("events")).hasSize(2);
        assertThat(report.path("events").get(0).path("eventId").asText()).isEqualTo("1");
        assertThat(report.path("actions").get(0).path("recorderRole").asText()).isEqualTo("HQ");
        assertThat(report.toString()).doesNotContain("secretAnalysis").doesNotContain("opaque-1").doesNotContain("sourceFingerprint");

        String stored=jdbc.queryForObject("SELECT summary_json::text FROM exam_report WHERE exam_report_id="+reportId,String.class);
        jdbc.execute("""
                INSERT INTO event_action(detection_event_id,request_id,action_type,recorder_organization_id,recorder_operator_id,actor_json,note,acted_at,recorded_at)
                VALUES (1,'00000000-0000-4000-8000-000000000002','HQ_ACK',1,NULL,'{}','추가','2026-11-10T01:10:00Z','2026-11-10T01:10:01Z')""");
        assertThat(call(HttpMethod.GET,"/api/v1/reports/"+reportId,org).getBody().path("data").path("laterRecordsExist").asBoolean()).isTrue();

        var revised=call(HttpMethod.POST,"/api/v1/sessions/1/reports",org);code(revised,202,null);
        assertThat(revised.getBody().path("data").path("revisionNo").asInt()).isEqualTo(2);
        assertThat(revised.getBody().path("data").path("created").asBoolean()).isTrue();
        assertThat(jdbc.queryForObject("SELECT summary_json::text FROM exam_report WHERE exam_report_id="+reportId,String.class)).isEqualTo(stored);
        var newest=call(HttpMethod.GET,"/api/v1/reports/"+revised.getBody().path("data").path("reportId").asText(),org).getBody().path("data");
        assertThat(newest.path("actions")).hasSize(2);
        assertThat(newest.path("actions").get(1).path("recorderRole").asText()).isEqualTo("ORG");
    }

    @Test void fingerprintIgnoresRecorderRoleChangesAfterGeneration() {
        String reportId=id(call(HttpMethod.POST,"/api/v1/sessions/1/reports",org));
        jdbc.execute("UPDATE exam_operator SET role='HALLWAY' WHERE operator_id=1");
        assertThat(call(HttpMethod.GET,"/api/v1/reports/"+reportId,org).getBody().path("data").path("laterRecordsExist").asBoolean()).isFalse();
        var again=call(HttpMethod.POST,"/api/v1/sessions/1/reports",org);code(again,202,null);
        assertThat(again.getBody().path("data").path("created").asBoolean()).isFalse();
        assertThat(again.getBody().path("data").path("reportId").asText()).isEqualTo(reportId);
    }

    @Test void concurrentGenerationCreatesOneRevision() throws Exception {
        var start=new java.util.concurrent.CountDownLatch(1);
        var pool=java.util.concurrent.Executors.newFixedThreadPool(2);
        try {
            var tasks=new ArrayList<java.util.concurrent.Future<ResponseEntity<JsonNode>>>();
            for(int i=0;i<2;i++) tasks.add(pool.submit(()->{start.await();return call(HttpMethod.POST,"/api/v1/sessions/1/reports",org);}));
            start.countDown();
            var ids=new HashSet<String>();int created=0;
            for(var task:tasks) {
                var response=task.get(30,java.util.concurrent.TimeUnit.SECONDS);code(response,202,null);
                ids.add(response.getBody().path("data").path("reportId").asText());
                if(response.getBody().path("data").path("created").asBoolean()) created++;
            }
            assertThat(ids).hasSize(1);
            assertThat(created).isEqualTo(1);
            assertThat(jdbc.queryForObject("SELECT count(*) FROM exam_report",Integer.class)).isEqualTo(1);
        } finally { pool.shutdownNow(); }
    }

    @Test void rejectsUnendedSessionsAndRolesWithoutCreatePermission() {
        code(call(HttpMethod.POST,"/api/v1/sessions/4/reports",org),409,"REPORT_NOT_READY");
        code(call(HttpMethod.POST,"/api/v1/sessions/1/reports",token("OPERATOR",2)),403,"ACCESS_DENIED");
        code(call(HttpMethod.POST,"/api/v1/sessions/1/reports",token("OPERATOR",3)),403,"ACCESS_DENIED");
        code(call(HttpMethod.POST,"/api/v1/sessions/3/reports",org),403,"ACCESS_DENIED");
        code(call(HttpMethod.POST,"/api/v1/sessions/1/reports",null),401,"AUTH_REQUIRED");
        code(call(HttpMethod.POST,"/api/v1/sessions/abc/reports",org),400,"INVALID_REQUEST");
        assertThat(jdbc.queryForObject("SELECT count(*) FROM exam_report",Integer.class)).isZero();
    }

    @Test void listsLatestRevisionWithinEachRoleScope() {
        String one=id(call(HttpMethod.POST,"/api/v1/sessions/1/reports",org));
        String two=id(call(HttpMethod.POST,"/api/v1/sessions/2/reports",org));
        jdbc.execute("UPDATE detection_event SET status='CLOSED',version=version+1 WHERE detection_event_id=3");
        String twoRevised=id(call(HttpMethod.POST,"/api/v1/sessions/2/reports",org));
        jdbc.execute("INSERT INTO exam_report(session_id,revision_no,status,summary_json,closed_at,generated_at) VALUES (3,1,'COMPLETED','{\"summary\":{}}',now(),now())");

        var all=call(HttpMethod.GET,"/api/v1/reports",org);code(all,200,null);
        assertThat(ids(all)).containsExactly(twoRevised,one);
        var row=all.getBody().path("data").path("items").get(1);
        assertThat(row.path("examName").asText()).isEqualTo("내 시험");
        assertThat(row.path("periodNo").asInt()).isEqualTo(1);
        assertThat(row.path("roomName").asText()).isEqualTo("101호");
        assertThat(row.path("summary").path("incidentCount").asInt()).isEqualTo(2);
        assertThat(row.path("examDate").asText()).isEqualTo("2026-11-10");

        assertThat(ids(call(HttpMethod.GET,"/api/v1/reports",token("OPERATOR",1)))).containsExactly(twoRevised,one);
        assertThat(ids(call(HttpMethod.GET,"/api/v1/reports",token("OPERATOR",2)))).containsExactly(one);
        assertThat(ids(call(HttpMethod.GET,"/api/v1/reports?roomId=1",token("OPERATOR",1)))).containsExactly(one);
        code(call(HttpMethod.GET,"/api/v1/reports",token("OPERATOR",3)),403,"ACCESS_DENIED");
        assertThat(ids(call(HttpMethod.GET,"/api/v1/reports?periodId=1&roomId=2",org))).containsExactly(twoRevised);
        code(call(HttpMethod.GET,"/api/v1/reports?examId=2",org),403,"ACCESS_DENIED");
        code(call(HttpMethod.GET,"/api/v1/reports?roomId=2",token("OPERATOR",2)),403,"ACCESS_DENIED");

        var page=call(HttpMethod.GET,"/api/v1/reports?limit=1",org);
        assertThat(ids(page)).containsExactly(twoRevised);
        String cursor=page.getBody().path("data").path("nextCursor").asText();
        var next=call(HttpMethod.GET,"/api/v1/reports?limit=1&cursor="+cursor,org);
        assertThat(ids(next)).containsExactly(one);
        assertThat(next.getBody().path("data").path("nextCursor").isNull()).isTrue();
        code(call(HttpMethod.GET,"/api/v1/reports?limit=0",org),400,"INVALID_REQUEST");

        code(call(HttpMethod.GET,"/api/v1/reports/"+two,token("OPERATOR",2)),403,"ACCESS_DENIED");
        code(call(HttpMethod.GET,"/api/v1/reports/"+one,token("OPERATOR",2)),200,null);
        code(call(HttpMethod.GET,"/api/v1/reports/999",org),403,"ACCESS_DENIED");
    }

    String id(ResponseEntity<JsonNode> response) {code(response,202,null);return response.getBody().path("data").path("reportId").asText();}
    List<String> ids(ResponseEntity<JsonNode> response) {
        code(response,200,null);var result=new ArrayList<String>();
        response.getBody().path("data").path("items").forEach(item->result.add(item.path("reportId").asText()));return result;
    }
    ResponseEntity<JsonNode> call(HttpMethod method,String path,String bearer) {var headers=new HttpHeaders();if(bearer!=null) headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);return client.exchange(URI.create(client.getRootUri()+path),method,new HttpEntity<>(null,headers),JsonNode.class);}
    String token(String type,long id) {var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id)).issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();}
    void code(ResponseEntity<JsonNode> response,int status,String error) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);if(error!=null) assertThat(response.getBody().path("error").path("code").asText()).isEqualTo(error);}
}
