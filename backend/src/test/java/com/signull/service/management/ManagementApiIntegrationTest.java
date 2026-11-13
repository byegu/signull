package com.signull.service.management;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.test.context.*;
import org.springframework.test.annotation.DirtiesContext;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.*;

@Tag("integration") @Testcontainers
@DirtiesContext(classMode=DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT, properties={
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
        "auth.jwt.access-token-ttl=PT5M"})
class ManagementApiIntegrationTest {
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void db(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl); r.add("spring.datasource.username",POSTGRES::getUsername); r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;
    static final String HASH=new BCryptPasswordEncoder().encode("test-only-password");

    @BeforeEach void fixtures() {
        jdbc.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        jdbc.update("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','org1',?),(2,'기관2','org2',?)",HASH,HASH);
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'내 시험','2026-10-28','PREPARING'),(2,2,'비공개 시험','2026-10-28','PREPARING'),(3,1,'다른 시험','2026-11-01','READY')");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','PREPARING'),(2,2,1,'외부 교시',now(),now()+interval '1 hour','PREPARING')");
        jdbc.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (1,1,'A실','{}'),(2,1,'B실','{}'),(3,2,'외부실','{}'),(4,1,'다른 시험 방','{}')");
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind) VALUES (1,1,1,'PREPARING','SYNTHETIC'),(2,1,2,'PREPARING','SYNTHETIC'),(3,2,3,'PREPARING','SYNTHETIC')");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (1,1,'본부','HQ'),(2,1,'복도','HALLWAY'),(3,1,'감독관','PROCTOR')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (2,1,1),(3,1,1)");
        jdbc.execute("SELECT setval('exam_exam_id_seq',3),setval('exam_period_period_id_seq',2),setval('exam_room_exam_room_id_seq',4)");
    }

    @Test void organizationCreatesExamAndPeriodsAtomicallyWithServerOwnedIdentity() {
        var result=call(HttpMethod.POST,"/api/v1/exams",examInput(),"ORG",1);
        assertThat(result.getStatusCode().value()).isEqualTo(201);
        var data=result.getBody().path("data");
        assertThat(data.path("examId").isTextual()).isTrue();
        assertThat(data.path("periods").get(0).path("periodId").isTextual()).isTrue();
        long id=Long.parseLong(data.path("examId").asText());
        assertThat(jdbc.queryForObject("SELECT organization_id FROM exam WHERE exam_id=?",Long.class,id)).isEqualTo(1);
        assertThat(jdbc.queryForObject("SELECT status FROM exam WHERE exam_id=?",String.class,id)).isEqualTo("PREPARING");
        assertThat(result.getHeaders().getLocation().getPath()).isEqualTo("/api/v1/exams/"+id);
        var detail=call(HttpMethod.GET,"/api/v1/exams/"+id,null,"ORG",1);
        assertThat(detail.getBody().path("data").path("name").asText()).isEqualTo("생성 시험");
    }
    @Test void invalidAndDuplicatePeriodsDoNotPartiallyCreateExam() {
        var bad=examInput(); bad.put("periods",List.of(period(1,"2026-10-28T02:00:00Z","2026-10-28T01:00:00Z")));
        assertCode(call(HttpMethod.POST,"/api/v1/exams",bad,"ORG",1),400,"INVALID_REQUEST");
        bad.put("periods",List.of(period(1,"2026-10-28T01:00:00Z","2026-10-28T02:00:00Z"),period(1,"2026-10-28T03:00:00Z","2026-10-28T04:00:00Z")));
        assertCode(call(HttpMethod.POST,"/api/v1/exams",bad,"ORG",1),400,"INVALID_REQUEST");
        assertThat(jdbc.queryForObject("SELECT count(*) FROM exam",Integer.class)).isEqualTo(3);
    }
    @Test void listsApplyInstitutionAndAssignedExamScopeBeforePagination() {
        var first=call(HttpMethod.GET,"/api/v1/exams?limit=1",null,"ORG",1).getBody().path("data");
        assertThat(first.path("items").get(0).path("examId").asText()).isEqualTo("1");
        var second=call(HttpMethod.GET,"/api/v1/exams?limit=1&cursor="+first.path("nextCursor").asText(),null,"ORG",1).getBody().path("data");
        assertThat(second.path("items").get(0).path("examId").asText()).isEqualTo("3");
        assertThat(second.path("nextCursor").isNull()).isTrue();
        var operator=call(HttpMethod.GET,"/api/v1/exams",null,"OPERATOR",1).getBody().path("data").path("items");
        assertThat(operator.size()).isEqualTo(1);
        assertThat(operator.get(0).path("examId").asText()).isEqualTo("1");
        var filtered=call(HttpMethod.GET,"/api/v1/exams?status=READY&date=2026-11-01",null,"ORG",1).getBody();
        assertThat(filtered.path("data").path("items").size()).isEqualTo(1);
    }
    @Test void examDetailNeverLeaksUnassignedRoomsOrUnknownReadiness() {
        var detail=call(HttpMethod.GET,"/api/v1/exams/1",null,"OPERATOR",2);
        assertThat(detail.getStatusCode().value()).isEqualTo(200);
        var sessions=detail.getBody().path("data").path("periods").get(0).path("sessions");
        assertThat(sessions.size()).isEqualTo(1);
        assertThat(sessions.get(0).path("roomId").asText()).isEqualTo("1");
        assertThat(sessions.get(0).path("readiness").isNull()).isTrue();
        assertThat(sessions.get(0).path("analysisState").isNull()).isTrue();
        assertCode(call(HttpMethod.GET,"/api/v1/exams/2",null,"ORG",1),403,"ACCESS_DENIED");
        assertCode(call(HttpMethod.GET,"/api/v1/exams/3",null,"OPERATOR",1),403,"ACCESS_DENIED");
    }
    @Test void operatorsCannotCreateExamsAndUnknownPolicyCannotExposeScope() {
        assertCode(call(HttpMethod.POST,"/api/v1/exams",examInput(),"OPERATOR",1),403,"ACCESS_DENIED");
        jdbc.update("UPDATE operator_room SET validity_json='{\"unknown\":true}' WHERE operator_id=2");
        assertCode(call(HttpMethod.GET,"/api/v1/exams/1",null,"OPERATOR",2),403,"ACCESS_DENIED");
    }
    @Test void malformedFiltersAndIdentifiersReturnContract400() {
        for (var path:List.of("/exams?limit=0","/exams?limit=101","/exams?limit=x","/exams?cursor=bad","/exams?status=INVALID","/exams?date=2026-99-99","/exams/not-an-id","/exams/9223372036854775808"))
            assertCode(call(HttpMethod.GET,"/api/v1"+path,null,"ORG",1),400,"INVALID_REQUEST");
    }
    @Test void roomRegistrationIsOrganizationOwnedAndStartsUnconfirmedAtVersionOne() throws Exception {
        var created=call(HttpMethod.POST,"/api/v1/rooms",Map.of("name","수동 고사실","layout",layout(),"organizationId","2"),"ORG",1);
        assertThat(created.getStatusCode().value()).isEqualTo(201);
        var id=created.getBody().path("data").path("roomId").asText();
        assertThat(created.getBody().path("data").path("layoutVersion").asInt()).isEqualTo(1);
        var detail=call(HttpMethod.GET,"/api/v1/rooms/"+id,null,"ORG",1).getBody().path("data");
        assertThat(detail.path("confirmed").asBoolean()).isFalse();
        assertThat(detail.path("layout")).isEqualTo(layout());
        assertThat(detail.path("scanStatus").isNull()).isTrue();
        assertThat(jdbc.queryForObject("SELECT organization_id FROM exam_room WHERE exam_room_id=?",Long.class,Long.parseLong(id))).isEqualTo(1);
        assertCode(call(HttpMethod.POST,"/api/v1/rooms",Map.of("name","금지","layout",layout()),"OPERATOR",1),403,"ACCESS_DENIED");
    }
    @Test void videoCloudIsStoredPerRoomAndReadableByHeadquarters() {
        var b64=java.util.Base64.getEncoder();
        var cloud=new java.util.HashMap<String,Object>(Map.of("count",2,"positions",b64.encodeToString(new byte[]{1,0,2,0,3,0,-24,3,0,0,0,0}),"colors",b64.encodeToString(new byte[]{(byte)255,0,0,0,(byte)255,0})));
        cloud.put("board",List.of(3.5,0.0));
        assertThat(call(HttpMethod.GET,"/api/v1/rooms/1/cloud",null,"ORG",1).getBody().path("data").isNull()).isTrue();
        assertThat(call(HttpMethod.PUT,"/api/v1/rooms/1/cloud",cloud,"OPERATOR",3).getStatusCode().value()).isEqualTo(204);
        // 본부(HQ)는 쓰지는 못해도 같은 시험 고사실의 점군을 읽어 모니터링 화면에 그린다
        var read=call(HttpMethod.GET,"/api/v1/rooms/1/cloud",null,"OPERATOR",1).getBody().path("data");
        assertThat(read.path("count").asInt()).isEqualTo(2);
        assertThat(read.path("positions").asText()).isEqualTo(cloud.get("positions"));
        assertThat(read.path("colors").asText()).isEqualTo(cloud.get("colors"));
        assertThat(read.path("board").get(0).asDouble()).isEqualTo(3.5);
        cloud.put("board",null); cloud.put("count",1); cloud.put("positions",b64.encodeToString(new byte[6])); cloud.put("colors",b64.encodeToString(new byte[3]));
        assertThat(call(HttpMethod.PUT,"/api/v1/rooms/1/cloud",cloud,"ORG",1).getStatusCode().value()).isEqualTo(204);
        var replaced=call(HttpMethod.GET,"/api/v1/rooms/1/cloud",null,"ORG",1).getBody().path("data");
        assertThat(replaced.path("count").asInt()).isEqualTo(1);
        assertThat(replaced.path("board").isNull()).isTrue();
        assertThat(jdbc.queryForObject("SELECT count(*) FROM exam_room_cloud",Integer.class)).isEqualTo(1);
        // 크기 불일치·문자열 숫자·비정상 board·잘못된 base64는 저장하지 않는다
        for (var bad:List.<Map<String,Object>>of(Map.of("count",2),Map.of("count","1"),Map.of("board",List.of(1.0)),Map.of("board",List.of(1.0,"2")),Map.of("positions","%%%")))
            { var body=new java.util.HashMap<>(cloud); body.putAll(bad); assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/cloud",body,"ORG",1),400,"INVALID_REQUEST"); }
        assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/cloud",cloud,"OPERATOR",2),403,"ACCESS_DENIED");
        assertCode(call(HttpMethod.GET,"/api/v1/rooms/2/cloud",null,"OPERATOR",2),403,"ACCESS_DENIED");
        assertCode(call(HttpMethod.GET,"/api/v1/rooms/3/cloud",null,"ORG",1),403,"ACCESS_DENIED");
        assertThat(call(HttpMethod.DELETE,"/api/v1/rooms/1/cloud",null,"OPERATOR",3).getStatusCode().value()).isEqualTo(204);
        assertThat(call(HttpMethod.GET,"/api/v1/rooms/1/cloud",null,"ORG",1).getBody().path("data").isNull()).isTrue();
    }
    @Test void roomListAndDetailsUseRoleExamAndCurrentAssignmentBoundaries() {
        assertThat(call(HttpMethod.GET,"/api/v1/rooms",null,"ORG",1).getBody().path("data").path("items").size()).isEqualTo(3);
        assertThat(call(HttpMethod.GET,"/api/v1/rooms",null,"OPERATOR",1).getBody().path("data").path("items").size()).isEqualTo(2);
        assertThat(call(HttpMethod.GET,"/api/v1/rooms",null,"OPERATOR",3).getBody().path("data").path("items").size()).isEqualTo(1);
        assertCode(call(HttpMethod.GET,"/api/v1/rooms",null,"OPERATOR",2),403,"ACCESS_DENIED");
        assertThat(call(HttpMethod.GET,"/api/v1/rooms/1",null,"OPERATOR",2).getStatusCode().value()).isEqualTo(200);
        assertCode(call(HttpMethod.GET,"/api/v1/rooms/2",null,"OPERATOR",2),403,"ACCESS_DENIED");
        assertCode(call(HttpMethod.GET,"/api/v1/rooms/3",null,"ORG",1),403,"ACCESS_DENIED");
        assertThat(call(HttpMethod.GET,"/api/v1/rooms?query=B",null,"ORG",1).getBody().path("data").path("items").size()).isEqualTo(1);
        assertThat(call(HttpMethod.GET,"/api/v1/rooms?query=%25",null,"ORG",1).getBody().path("data").path("items").size()).isZero();
        jdbc.update("DELETE FROM operator_room WHERE operator_id=3");
        assertThat(call(HttpMethod.GET,"/api/v1/rooms",null,"OPERATOR",3).getBody().path("data").path("items").size()).isZero();
    }
    @Test void roomDetailReturnsLatestScanAndOnlyOwnedSensorMetadata() {
        jdbc.execute("INSERT INTO room_scan(scan_id,exam_room_id,file_key,status,base_layout_version) VALUES (1,1,'private/a','FAILED',0),(2,1,'private/b','QUEUED',0)");
        jdbc.execute("INSERT INTO sensor_node(organization_id,exam_room_id,node_uid,label,placement_json,capabilities_json,status) VALUES (1,1,'owned','정상','{}','{}','UNKNOWN'),(2,1,'foreign','숨김','{}','{}','UNKNOWN')");
        var data=call(HttpMethod.GET,"/api/v1/rooms/1",null,"ORG",1).getBody().path("data");
        assertThat(data.path("scanStatus").asText()).isEqualTo("QUEUED");
        assertThat(data.path("sensors").size()).isEqualTo(1);
        assertThat(data.path("sensors").get(0).path("heartbeatAt").isNull()).isTrue();
        assertThat(data.toString()).doesNotContain("private/a","private/b","foreign");
    }
    @Test void roomSearchTreatsWildcardAndEscapeCharactersAsLiteralText() {
        jdbc.update("UPDATE exam_room SET name='A%_!실' WHERE exam_room_id=1");
        var result=call(HttpMethod.GET,"/api/v1/rooms?query=%25_!",null,"ORG",1).getBody().path("data").path("items");
        assertThat(result.size()).isEqualTo(1);
        assertThat(result.get(0).path("roomId").asText()).isEqualTo("1");
    }
    @Test void integerVersionsAndBooleanConfirmationDoNotAcceptLossyJsonCoercion() throws Exception {
        assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",0.5,"layout",layout(),"confirmed",true),"ORG",1),400,"INVALID_REQUEST");
        assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",0,"layout",layout(),"confirmed","true"),"ORG",1),400,"INVALID_REQUEST");
        assertThat(jdbc.queryForObject("SELECT layout_version FROM exam_room WHERE exam_room_id=1",Integer.class)).isZero();
    }
    @Test void layoutWritesIncrementVersionAndRejectStaleOrForbiddenChanges() throws Exception {
        var saved=call(HttpMethod.PUT,"/api/v1/rooms/1/layout",save(0),"OPERATOR",3);
        assertThat(saved.getStatusCode().value()).isEqualTo(200);
        assertThat(saved.getBody().path("data").path("layoutVersion").asInt()).isEqualTo(1);
        assertThat(saved.getBody().path("data").path("confirmed").asBoolean()).isTrue();
        var conflict=call(HttpMethod.PUT,"/api/v1/rooms/1/layout",save(0),"ORG",1);
        assertCode(conflict,409,"LAYOUT_VERSION_CONFLICT");
        assertThat(conflict.getBody().path("error").path("details").path("currentVersion").asInt()).isEqualTo(1);
        assertCode(call(HttpMethod.PUT,"/api/v1/rooms/2/layout",save(0),"OPERATOR",3),403,"ACCESS_DENIED");
        assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",save(1),"OPERATOR",2),403,"ACCESS_DENIED");
    }
    @Test void concurrentLayoutWritesHaveOneWinnerAndOneConflict() throws Exception {
        var ready=new CountDownLatch(2); var start=new CountDownLatch(1);
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            var attempts=new java.util.ArrayList<java.util.concurrent.Future<Integer>>();
            for(int i=0;i<2;i++) attempts.add(pool.submit(()-> { ready.countDown(); start.await(); return call(HttpMethod.PUT,"/api/v1/rooms/1/layout",save(0),"ORG",1).getStatusCode().value(); }));
            assertThat(ready.await(5,java.util.concurrent.TimeUnit.SECONDS)).isTrue(); start.countDown();
            assertThat(List.of(attempts.get(0).get(10,java.util.concurrent.TimeUnit.SECONDS),attempts.get(1).get(10,java.util.concurrent.TimeUnit.SECONDS))).containsExactlyInAnyOrder(200,409);
        }
        assertThat(jdbc.queryForObject("SELECT layout_version FROM exam_room WHERE exam_room_id=1",Integer.class)).isEqualTo(1);
    }
    @Test void frozenAndRunningSessionsBlockLayoutWritesWithoutChangingSnapshot() throws Exception {
        for(String state:List.of("READY","STARTING","RUNNING","STOPPING")) {
            jdbc.update("UPDATE exam_room_session SET state=?,config_snapshot='{\"layout\":{\"historical\":true}}' WHERE session_id=1",state);
            assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",save(0),"ORG",1),409,"SESSION_STATE_CONFLICT");
            assertThat(jdbc.queryForObject("SELECT config_snapshot->'layout'->>'historical' FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo("true");
        }
        // 시험 중에도 감독관은 배정 고사실 배치를 본다 (쓰기는 위에서 막힘)
        assertThat(call(HttpMethod.GET,"/api/v1/rooms/1",null,"OPERATOR",3).getStatusCode().value()).isEqualTo(200);
        var detail=call(HttpMethod.GET,"/api/v1/exams/1",null,"OPERATOR",3).getBody().path("data");
        assertThat(detail.path("periods").get(0).path("sessions").size()).isZero();
    }
    @Test void historicalEndedSnapshotSurvivesEditingCurrentReusableRoom() throws Exception {
        jdbc.update("UPDATE exam_room_session SET state='ENDED',config_snapshot='{\"layout\":{\"historical\":true}}' WHERE session_id=1");
        assertThat(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",save(0),"ORG",1).getStatusCode().value()).isEqualTo(200);
        assertThat(jdbc.queryForObject("SELECT config_snapshot->'layout'->>'historical' FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo("true");
        assertThat(jdbc.queryForObject("SELECT state FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo("ENDED");
    }
    @Test void invalidLayoutsAndMissingConfirmationNeverChangeStoredVersion() throws Exception {
        for(String invalid:List.of("{}",layout().toString().replace("\"schemaVersion\":1","\"schemaVersion\":2"),
                layout().toString().replace("\"x\":1","\"x\":99"),layout().toString().replace("\"deskId\":\"desk-1\"","\"deskId\":\"missing\""))) {
            var object=new com.fasterxml.jackson.databind.ObjectMapper().readTree(invalid);
            assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",0,"layout",object,"confirmed",true),"ORG",1),400,"INVALID_LAYOUT");
        }
        assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",0,"layout",layout()),"ORG",1),400,"INVALID_REQUEST");
        assertThat(jdbc.queryForObject("SELECT layout_version FROM exam_room WHERE exam_room_id=1",Integer.class)).isZero();
    }
    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.ValueSource(booleans={false,true})
    void touchingConcaveBoundaryCannotHideOutsideDeskOrZoneAndStorageStaysUnchanged(boolean zone) throws Exception {
        var mapper=new com.fasterxml.jackson.databind.ObjectMapper();
            var input=(com.fasterxml.jackson.databind.node.ObjectNode)layout();
            input.put("depth",8);input.set("boundary",mapper.readTree("[[0,0],[8,0],[8,8],[6,8],[6,4],[2,4],[2,8],[0,8]]"));
            input.withArray("objects").removeAll();input.withArray("seats").removeAll();
            if(zone) input.withArray("zones").add(mapper.readTree("{\"id\":\"outside\",\"type\":\"COLLECTION\",\"label\":\"구역\",\"polygon\":[[2,4],[6,4],[6,8],[2,8]]}"));
            else input.withArray("objects").add(mapper.readTree("{\"id\":\"outside\",\"type\":\"DESK\",\"x\":2,\"y\":4,\"width\":4,\"depth\":4}"));
            assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",0,"layout",input,"confirmed",true),"ORG",1),400,"INVALID_LAYOUT");
            assertThat(jdbc.queryForObject("SELECT layout_version FROM exam_room WHERE exam_room_id=1",Integer.class)).isZero();
            assertThat(jdbc.queryForObject("SELECT layout_json::text FROM exam_room WHERE exam_room_id=1",String.class)).isEqualTo("{}");
    }
    @Test void rotatedObjectsRoundTripThroughCreateSaveAndReadWithoutLosingMetadata() throws Exception {
        var input=(com.fasterxml.jackson.databind.node.ObjectNode)layout();
        var desk=(com.fasterxml.jackson.databind.node.ObjectNode)input.withArray("objects").get(0);
        desk.put("rotation",30.25).put("scanObjectId","scan-desk-42");
        var created=call(HttpMethod.POST,"/api/v1/rooms",Map.of("name","회전 교실","layout",input),"ORG",1);
        assertThat(created.getStatusCode().value()).isEqualTo(201);
        var id=created.getBody().path("data").path("roomId").asText();
        assertThat(call(HttpMethod.GET,"/api/v1/rooms/"+id,null,"ORG",1).getBody().path("data").path("layout")).isEqualTo(input);
        desk.put("rotation",-12.5);
        var saved=call(HttpMethod.PUT,"/api/v1/rooms/"+id+"/layout",Map.of("expectedVersion",1,"confirmed",true,"layout",input),"ORG",1);
        assertThat(saved.getStatusCode().value()).isEqualTo(200);
        var detail=call(HttpMethod.GET,"/api/v1/rooms/"+id,null,"ORG",1).getBody().path("data");
        assertThat(detail.path("layoutVersion").asInt()).isEqualTo(2);
        assertThat(detail.path("layout")).isEqualTo(input);
    }
    @Test void invalidRotationsAndRotatedOverhangNeverChangeStoredLayoutOrVersion() throws Exception {
        var input=(com.fasterxml.jackson.databind.node.ObjectNode)layout();
        var desk=(com.fasterxml.jackson.databind.node.ObjectNode)input.withArray("objects").get(0);desk.put("rotation",30);
        assertThat(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",0,"confirmed",true,"layout",input),"ORG",1).getStatusCode().value()).isEqualTo(200);
        var before=jdbc.queryForMap("SELECT layout_version,layout_confirmed,layout_json::text FROM exam_room WHERE exam_room_id=1");
        for(JsonNode value:List.of(com.fasterxml.jackson.databind.node.TextNode.valueOf("30"),com.fasterxml.jackson.databind.node.NullNode.instance,
                com.fasterxml.jackson.databind.node.IntNode.valueOf(-180),com.fasterxml.jackson.databind.node.IntNode.valueOf(181))) {
            desk.set("rotation",value);
            assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",1,"confirmed",true,"layout",input),"ORG",1),400,"INVALID_LAYOUT");
            assertThat(jdbc.queryForMap("SELECT layout_version,layout_confirmed,layout_json::text FROM exam_room WHERE exam_room_id=1")).isEqualTo(before);
        }
        desk.put("x",0).put("y",1).put("width",1).put("depth",1).put("rotation",45);
        assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",1,"confirmed",true,"layout",input),"ORG",1),400,"INVALID_LAYOUT");
        assertThat(jdbc.queryForMap("SELECT layout_version,layout_confirmed,layout_json::text FROM exam_room WHERE exam_room_id=1")).isEqualTo(before);
    }
    @Test void rotationDoesNotBypassAssignmentVersionOrFrozenSessionGuards() throws Exception {
        var input=(com.fasterxml.jackson.databind.node.ObjectNode)layout();
        ((com.fasterxml.jackson.databind.node.ObjectNode)input.withArray("objects").get(0)).put("rotation",30);
        var body=Map.of("expectedVersion",0,"confirmed",true,"layout",input);
        assertCode(call(HttpMethod.PUT,"/api/v1/rooms/2/layout",body,"OPERATOR",3),403,"ACCESS_DENIED");
        assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",body,"OPERATOR",2),403,"ACCESS_DENIED");
        assertThat(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",body,"OPERATOR",3).getStatusCode().value()).isEqualTo(200);
        assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",body,"ORG",1),409,"LAYOUT_VERSION_CONFLICT");
        var before=jdbc.queryForMap("SELECT layout_version,layout_confirmed,layout_json::text FROM exam_room WHERE exam_room_id=1");
        for(String state:List.of("READY","STARTING","RUNNING","STOPPING")) {
            jdbc.update("UPDATE exam_room_session SET state=?,config_snapshot='{\"layout\":{\"historical\":true}}' WHERE session_id=1",state);
            assertCode(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",1,"confirmed",true,"layout",input),"ORG",1),409,"SESSION_STATE_CONFLICT");
            assertThat(jdbc.queryForMap("SELECT layout_version,layout_confirmed,layout_json::text FROM exam_room WHERE exam_room_id=1")).isEqualTo(before);
            assertThat(jdbc.queryForObject("SELECT config_snapshot->'layout'->>'historical' FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo("true");
        }
    }
    JsonNode layout() throws Exception {
        return new com.fasterxml.jackson.databind.ObjectMapper().readTree("""
            {"schemaVersion":1,"unit":"m","origin":"FRONT_LEFT","width":8,"depth":10,"height":3,
             "boundary":[[0,0],[8,0],[8,10],[0,10]],"objects":[{"id":"desk-1","type":"DESK","x":1,"y":2,"width":1,"depth":0.6}],
             "seats":[{"id":"seat-1","label":"1","x":1,"y":2.4,"deskId":"desk-1"}],"zones":[]}
            """);
    }
    Map<String,Object> save(int version) throws Exception { return Map.of("expectedVersion",version,"layout",layout(),"confirmed",true); }
    Map<String,Object> examInput() {
        return new java.util.HashMap<>(Map.of("name","생성 시험","examDate","2026-10-28","organizationId","2","periods",List.of(period(1,"2026-10-28T01:00:00Z","2026-10-28T02:00:00Z"))));
    }
    Map<String,Object> period(int no,String start,String end) { return Map.of("periodNo",no,"name","1교시","scheduledStart",start,"scheduledEnd",end); }
    ResponseEntity<JsonNode> call(HttpMethod method,String path,Object body,String type,long id) {
        var now=Instant.now();
        var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id))
                .issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();
        var token=encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();
        var headers=new HttpHeaders(); headers.setBearerAuth(token); headers.setContentType(MediaType.APPLICATION_JSON);
        // 명시적으로 인코딩한 query의 %가 RestTemplate String 템플릿에서 다시 인코딩되지 않게 합니다.
        return client.exchange(java.net.URI.create(client.getRootUri()+path),method,new HttpEntity<>(body,headers),JsonNode.class);
    }
    void assertCode(ResponseEntity<JsonNode> response,int status,String code) {
        assertThat(response.getStatusCode().value()).isEqualTo(status);
        assertThat(response.getBody().path("error").path("code").asText()).isEqualTo(code);
    }
}
