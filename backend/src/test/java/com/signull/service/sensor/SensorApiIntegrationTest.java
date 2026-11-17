package com.signull.service.sensor;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.net.URI;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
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
class SensorApiIntegrationTest {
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
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'시험',CURRENT_DATE,'PREPARING'),(2,2,'외부',CURRENT_DATE,'PREPARING'),(3,1,'다른시험',CURRENT_DATE,'PREPARING')");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','PREPARING')");
        for(long id:List.of(1L,2L,3L,4L)) jdbc.update("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (?,?,?,CAST(? AS jsonb))",id,id==3?2:1,"방"+id,layout(10,8));
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind) VALUES (1,1,1,'PREPARING','SYNTHETIC'),(2,1,2,'PREPARING','SYNTHETIC')");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (1,1,'본부','HQ'),(2,1,'복도','HALLWAY'),(3,1,'감독관','PROCTOR'),(4,3,'다른시험본부','HQ')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (2,1,1),(3,1,1)");
        for(long id:List.of(1L,2L,3L,4L,5L)) jdbc.update("""
                INSERT INTO sensor_node(sensor_node_id,organization_id,exam_room_id,node_uid,label,placement_json,capabilities_json,status,heartbeat_at)
                VALUES (?,?,?,?,?,CAST(? AS jsonb),CAST(? AS jsonb),'UNKNOWN',NULL)
                """,id,id==3?2:1,id==4?null:id==5?4:id,"node-"+id,"센서"+id,id==4?"{}":"{\"x\":1,\"y\":1,\"z\":2,\"enabled\":true}",
                "{\"hardware\":{\"wifi5GHz\":"+(id==2)+"},\"validated\":{\"wifi5GHzPromiscuous\":false},\"fixtureOnly\":true}");
        org=token("ORG",1);
    }

    @Test void organizationListsRegisteredInventoryWithPlacementCapabilitiesAndUnknownTimes() {
        var response=call(HttpMethod.GET,"/api/v1/sensors",null,org);ok(response);
        var rows=response.getBody().path("data").path("items");assertThat(rows.size()).isEqualTo(4);
        assertThat(rows.get(0).path("nodeId").asText()).isEqualTo("1");assertThat(rows.get(0).path("nodeUid").asText()).isEqualTo("node-1");
        assertThat(rows.get(0).path("roomId").asText()).isEqualTo("1");assertThat(rows.get(0).path("placement").path("z").asInt()).isEqualTo(2);
        assertThat(rows.get(0).path("heartbeatAt").isNull()).isTrue();assertThat(rows.get(0).path("status").asText()).isEqualTo("UNKNOWN");
        assertThat(rows.get(1).path("capabilities").path("hardware").path("wifi5GHz").asBoolean()).isTrue();
        assertThat(rows.get(1).path("capabilities").path("validated").path("wifi5GHzPromiscuous").asBoolean()).isFalse();
        assertThat(rows.get(2).path("roomId").isNull()).isTrue();
    }
    @Test void filtersAndKeysetPaginationCannotEscapeInstitutionOrExamScope() {
        var first=call(HttpMethod.GET,"/api/v1/sensors?limit=1",null,org).getBody().path("data");
        assertThat(first.path("items").get(0).path("nodeId").asText()).isEqualTo("1");
        var next=call(HttpMethod.GET,"/api/v1/sensors?limit=1&cursor="+first.path("nextCursor").asText(),null,org);ok(next);
        assertThat(next.getBody().path("data").path("items").get(0).path("nodeId").asText()).isEqualTo("2");
        assertThat(ids(call(HttpMethod.GET,"/api/v1/sensors?unassigned=true",null,org))).containsExactly("4");
        assertThat(ids(call(HttpMethod.GET,"/api/v1/sensors?unassigned=false",null,org))).containsExactly("1","2","5");
        assertThat(ids(call(HttpMethod.GET,"/api/v1/sensors?roomId=1",null,org))).containsExactly("1");
        assertThat(ids(call(HttpMethod.GET,"/api/v1/sensors",null,token("OPERATOR",1)))).containsExactly("1","2");
        assertThat(ids(call(HttpMethod.GET,"/api/v1/sensors",null,token("OPERATOR",3)))).containsExactly("1");
        assertThat(ids(call(HttpMethod.GET,"/api/v1/sensors",null,token("OPERATOR",4)))).isEmpty();
    }
    @Test void scopeDeniesForeignMissingAndUnassignedInventoryToOperators() {
        code(call(HttpMethod.GET,"/api/v1/sensors?roomId=3",null,org),403,"ACCESS_DENIED");
        code(call(HttpMethod.GET,"/api/v1/sensors?roomId=999",null,org),403,"ACCESS_DENIED");
        code(call(HttpMethod.GET,"/api/v1/sensors?roomId=2",null,token("OPERATOR",3)),403,"ACCESS_DENIED");
        for(long id:List.of(1L,3L)) code(call(HttpMethod.GET,"/api/v1/sensors?unassigned=true",null,token("OPERATOR",id)),403,"ACCESS_DENIED");
        code(call(HttpMethod.GET,"/api/v1/sensors",null,token("OPERATOR",2)),403,"ACCESS_DENIED");
        code(call(HttpMethod.GET,"/api/v1/sensors",null,null),401,"AUTH_REQUIRED");
    }
    @Test void staleHeartbeatIsListedOfflineWithoutRewritingStoredStatus() {
        // LR-11: 노트북 보고가 signull.sensor.heartbeat-stale(기본 15초)보다 오래 끊기면 응답만 OFFLINE
        jdbc.update("UPDATE sensor_node SET status='ONLINE',last_seen_at=now()-interval '1 minute' WHERE sensor_node_id=1");
        jdbc.update("UPDATE sensor_node SET status='DELAYED',last_seen_at=now() WHERE sensor_node_id=2");
        var rows=call(HttpMethod.GET,"/api/v1/sensors",null,org).getBody().path("data").path("items");
        assertThat(rows.get(0).path("status").asText()).isEqualTo("OFFLINE");assertThat(rows.get(0).path("lastSeenAt").isNull()).isFalse();
        assertThat(rows.get(1).path("status").asText()).isEqualTo("DELAYED");assertThat(rows.get(2).path("status").asText()).isEqualTo("UNKNOWN");
        var room=call(HttpMethod.GET,"/api/v1/rooms/1",null,org);ok(room);
        assertThat(room.getBody().path("data").path("sensors").get(0).path("status").asText()).isEqualTo("OFFLINE");
        assertThat(jdbc.queryForObject("SELECT status FROM sensor_node WHERE sensor_node_id=1",String.class)).isEqualTo("ONLINE");
        jdbc.update("UPDATE sensor_node SET last_seen_at=now() WHERE sensor_node_id=1");
        assertThat(call(HttpMethod.GET,"/api/v1/sensors?roomId=1",null,org).getBody().path("data").path("items").get(0).path("status").asText()).isEqualTo("ONLINE");
        assertThat(call(HttpMethod.GET,"/api/v1/rooms/1",null,org).getBody().path("data").path("sensors").get(0).path("status").asText()).isEqualTo("ONLINE");
    }
    @Test void malformedFiltersAreNotSilentlyCoerced() {
        for(var q:List.of("roomId=01","roomId=0","roomId=9223372036854775808","unassigned=1","unassigned=foo","unassigned=","roomId=1&unassigned=true","limit=0","cursor=invalid"))
            code(call(HttpMethod.GET,"/api/v1/sensors?"+q,null,org),400,"INVALID_REQUEST");
    }
    @Test void savingChangesOnlyInstallDraftAndDoesNotForgeHardwareOrTelemetry() {
        var input=save("2",3,4,2,true);input.put("status","ONLINE");input.put("nodeUid","forged");input.put("capabilities",Map.of("validated",true));
        var before=jdbc.queryForMap("SELECT capabilities_json::text,heartbeat_at,observed_at,last_seen_at FROM sensor_node WHERE sensor_node_id=1");
        var result=call(HttpMethod.PUT,"/api/v1/sensors/1/placement",input,org);ok(result);
        var data=result.getBody().path("data");assertThat(data.path("roomId").asText()).isEqualTo("2");assertThat(data.path("label").asText()).isEqualTo("새 위치");
        assertThat(data.path("nodeUid").asText()).isEqualTo("node-1");assertThat(data.path("status").asText()).isEqualTo("UNKNOWN");
        assertThat(jdbc.queryForMap("SELECT capabilities_json::text,heartbeat_at,observed_at,last_seen_at FROM sensor_node WHERE sensor_node_id=1")).isEqualTo(before);
        assertThat(data.has("readiness")).isFalse();assertThat(data.has("minimumSensorCount")).isFalse();
    }
    @Test void orgInstallsInventoryButOperatorNeedsBothSourceAndTargetRoomPermission() {
        ok(call(HttpMethod.PUT,"/api/v1/sensors/4/placement",save("1",0,0,0,true),org));
        ok(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("1",10,8,3,true),token("OPERATOR",3)));
        code(call(HttpMethod.PUT,"/api/v1/sensors/2/placement",save("1",1,1,1,true),token("OPERATOR",3)),403,"ACCESS_DENIED");
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("2",1,1,1,true),token("OPERATOR",3)),403,"ACCESS_DENIED");
        ok(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("2",1,1,1,true),token("OPERATOR",1)));
    }
    @Test void foreignMissingOrOutOfExamSensorsCannotBeClaimed() {
        for(String id:List.of("3","999")) code(call(HttpMethod.PUT,"/api/v1/sensors/"+id+"/placement",save("1",1,1,1,true),org),403,"ACCESS_DENIED");
        for(String room:List.of("3","999")) code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save(room,1,1,1,true),org),403,"ACCESS_DENIED");
        for(String id:List.of("4","5")) code(call(HttpMethod.PUT,"/api/v1/sensors/"+id+"/placement",save("1",1,1,1,true),token("OPERATOR",1)),403,"ACCESS_DENIED");
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("1",1,1,1,true),token("OPERATOR",2)),403,"ACCESS_DENIED");
        assertThat(room(1)).isEqualTo(1);
    }
    @Test void missingRoomIdIsNotInterpretedAsAnUninstallCommand() {
        var input=save("1",1,1,1,true);input.put("roomId",null);
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",input,org),400,"INVALID_REQUEST");assertThat(room(1)).isEqualTo(1);
    }
    @Test void malformedCoordinatesAndTypesFailWithoutPartialMutation() {
        for(Object[] xyz:List.of(new Object[]{-0.1,1,1},new Object[]{11,1,1},new Object[]{1,9,1},new Object[]{1,1,3.01},new Object[]{1,1,-1},new Object[]{"1",1,1},new Object[]{true,1,1},new Object[]{1,1,"NaN"}))
            code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("2",xyz[0],xyz[1],xyz[2],true),org),400,"INVALID_PLACEMENT");
        var missing=save("2",1,1,1,true);((Map<?,?>)missing.get("placement")).remove("x");
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",missing,org),400,"INVALID_PLACEMENT");
        var bad=save("2",1,1,1,true);((Map<String,Object>)bad.get("placement")).put("enabled","false");
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",bad,org),400,"INVALID_PLACEMENT");
        bad=save("2",1,1,1,true);bad.put("roomId",2);code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",bad,org),400,"INVALID_REQUEST");
        bad=save("2",1,1,1,true);bad.put("label"," ");code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",bad,org),400,"INVALID_REQUEST");
        assertThat(room(1)).isEqualTo(1);
    }
    @Test void concaveBoundaryRejectsOutsidePointButAcceptsWallAndHeightLimits() {
        var shape=layout(10,8).replace("[[0,0],[10,0],[10,8],[0,8]]","[[0,0],[10,0],[10,2],[2,2],[2,8],[0,8]]");
        jdbc.update("UPDATE exam_room SET layout_json=CAST(? AS jsonb) WHERE exam_room_id=2",shape);
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("2",5,5,1,true),org),400,"INVALID_PLACEMENT");
        ok(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("2",2,5,3,true),org));
    }
    @ParameterizedTest @ValueSource(strings={"READY","STARTING","RUNNING","STOPPING"})
    void confirmedOrRunningSourceOrTargetSessionCannotBeChanged(String state) {
        jdbc.update("UPDATE exam_room_session SET state=?,config_snapshot='{}' WHERE session_id=1",state);
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("2",1,1,1,true),org),409,"SESSION_STATE_CONFLICT");
        code(call(HttpMethod.PUT,"/api/v1/sensors/2/placement",save("1",1,1,1,true),org),409,"SESSION_STATE_CONFLICT");
        assertThat(room(1)).isEqualTo(1);assertThat(room(2)).isEqualTo(2);
    }
    @Test void frozenPeriodAndExamAlsoPreventMoves() {
        jdbc.update("UPDATE exam_period SET status='READY' WHERE period_id=1");
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("4",1,1,1,true),org),409,"SESSION_STATE_CONFLICT");
        jdbc.update("UPDATE exam_period SET status='PREPARING' WHERE period_id=1");jdbc.update("UPDATE exam SET status='RUNNING' WHERE exam_id=1");
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("4",1,1,1,true),org),409,"SESSION_STATE_CONFLICT");
    }
    @Test void preparationSnapshotOrBaselineIsPreservedUntilRePreparationPolicyExists() {
        for(var column:List.of("config_snapshot","baseline_json")) {
            jdbc.execute("UPDATE exam_room_session SET "+column+"='{\"keep\":true}' WHERE session_id=1");
            code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("2",1,1,1,true),org),409,"SESSION_STATE_CONFLICT");
            assertThat(jdbc.queryForObject("SELECT "+column+"->>'keep' FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo("true");
            jdbc.execute("UPDATE exam_room_session SET "+column+"=NULL WHERE session_id=1");
        }
    }
    @Test void endedSnapshotAndDraftEnabledAreNotSessionExclusionOrReadiness() {
        jdbc.execute("UPDATE exam_room_session SET state='ENDED',config_snapshot='{\"keep\":true}',baseline_json='{\"valid\":true}' WHERE session_id=1");
        var input=save("1",1,1,1,false);((Map<String,Object>)input.get("placement")).put("reason","설치 초안 확인 중");
        var result=call(HttpMethod.PUT,"/api/v1/sensors/1/placement",input,org);ok(result);
        assertThat(result.getBody().path("data").path("placement").path("enabled").asBoolean()).isFalse();
        assertThat(jdbc.queryForObject("SELECT baseline_json->>'valid' FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo("true");
        assertThat(jdbc.queryForObject("SELECT version FROM exam_room_session WHERE session_id=1",Integer.class)).isZero();
        // 제외 경로는 입력·권한 경계까지만 열렸으며 설치 초안 저장과 여전히 독립적입니다.
        code(call(HttpMethod.POST,"/api/v1/sessions/1/sensor-exclusions",Map.of("nodeId","1"),org),400,"INVALID_REQUEST");
        code(call(HttpMethod.POST,"/api/v1/sessions/1/sensor-exclusions",Map.of("nodeId","1","reason","점검","expectedVersion",0),org),501,"FEATURE_NOT_IMPLEMENTED");
    }
    @Test void currentJwtLosesScopeAfterAssignmentChangeAndUnknownPolicyFailsClosed() {
        var bearer=token("OPERATOR",3);ok(call(HttpMethod.GET,"/api/v1/sensors?roomId=1",null,bearer));
        jdbc.execute("DELETE FROM operator_room WHERE operator_id=3");
        code(call(HttpMethod.GET,"/api/v1/sensors?roomId=1",null,bearer),403,"ACCESS_DENIED");
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("1",1,1,1,true),bearer),403,"ACCESS_DENIED");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by,validity_json) VALUES (3,1,1,'{\"periodIds\":[\"1\"]}')");
        code(call(HttpMethod.GET,"/api/v1/sensors",null,bearer),403,"ACCESS_DENIED");
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("1",1,1,1,true),bearer),403,"ACCESS_DENIED");
        jdbc.execute("UPDATE exam_operator SET access_policy_json='{\"unknown\":true}' WHERE operator_id=3");
        code(call(HttpMethod.GET,"/api/v1/sensors",null,bearer),401,"AUTH_REQUIRED");
    }
    @Test void proctorCannotReadOrChangeSensorsDuringRunningExam() {
        jdbc.execute("UPDATE exam SET status='RUNNING' WHERE exam_id=1");
        code(call(HttpMethod.GET,"/api/v1/sensors",null,token("OPERATOR",3)),403,"ACCESS_DENIED");
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("1",1,1,1,true),token("OPERATOR",3)),403,"ACCESS_DENIED");
    }
    @Test void laterRoomResizeCannotStrandAnInstalledSensorOutsideBoundary() {
        ok(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("1",9,7,2,true),org));
        var before=jdbc.queryForObject("SELECT layout_json::text FROM exam_room WHERE exam_room_id=1",String.class);
        var response=call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",0,"layout",readLayout(2,2),"confirmed",false),org);
        code(response,409,"SENSOR_PLACEMENT_CONFLICT");
        assertThat(jdbc.queryForObject("SELECT layout_json::text FROM exam_room WHERE exam_room_id=1",String.class)).isEqualTo(before);
    }
    @Test void disabledSensorDoesNotBlockLayoutSaveButEnabledSensorStillDoes() {
        // 예비 노드를 배정해 좌표 없이 꺼진 센서, 큰 방 좌표로 꺼진 센서는 영상 배치 저장을 막지 않고 그대로 남습니다.
        for(var stored:List.of("{\"enabled\":false,\"reason\":\"예비 노드\"}","{\"x\":9,\"y\":7,\"z\":2,\"enabled\":false}")) {
            jdbc.update("UPDATE sensor_node SET placement_json=CAST(? AS jsonb) WHERE sensor_node_id=1",stored);
            var before=jdbc.queryForObject("SELECT placement_json::text FROM sensor_node WHERE sensor_node_id=1",String.class);
            int version=jdbc.queryForObject("SELECT layout_version FROM exam_room WHERE exam_room_id=1",Integer.class);
            ok(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",version,"layout",readLayout(2,2),"confirmed",false),org));
            assertThat(jdbc.queryForObject("SELECT placement_json::text FROM sensor_node WHERE sensor_node_id=1",String.class)).isEqualTo(before);
        }
        // 다시 켜려면 센서 저장 API가 새 배치로 검사하므로 경계 밖 좌표로는 켤 수 없습니다.
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("1",9,7,2,true),org),400,"INVALID_PLACEMENT");
        // 켜진 센서가 새 경계 밖이면 지금처럼 거절합니다.
        ok(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("1",1.5,1.5,2,true),org));
        int version=jdbc.queryForObject("SELECT layout_version FROM exam_room WHERE exam_room_id=1",Integer.class);
        code(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",version,"layout",readLayout(1,1),"confirmed",false),org),409,"SENSOR_PLACEMENT_CONFLICT");
    }
    @Test void concurrentMovesNeverDuplicateSensorAndFinalCoordinatesBelongToFinalRoom() throws Exception {
        var start=new CountDownLatch(1);
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            var a=pool.submit(()->{start.await();return call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("2",8,7,1,true),org);});
            var b=pool.submit(()->{start.await();return call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("4",1,2,2,true),org);});
            start.countDown();ok(a.get(10,TimeUnit.SECONDS));ok(b.get(10,TimeUnit.SECONDS));
        }
        assertThat(jdbc.queryForObject("SELECT count(*) FROM sensor_node WHERE node_uid='node-1'",Integer.class)).isEqualTo(1);
        var row=jdbc.queryForMap("SELECT exam_room_id,(placement_json->>'x')::int AS x FROM sensor_node WHERE sensor_node_id=1");
        assertThat(row.get("x")).isEqualTo(((Number)row.get("exam_room_id")).longValue()==2 ? 8:1);
    }

    private long room(long id) { return jdbc.queryForObject("SELECT exam_room_id FROM sensor_node WHERE sensor_node_id=?",Long.class,id); }
    private List<String> ids(ResponseEntity<JsonNode> r) { ok(r);var result=new ArrayList<String>();r.getBody().path("data").path("items").forEach(n->result.add(n.path("nodeId").asText()));return result; }
    private Map<String,Object> save(String room,Object x,Object y,Object z,boolean enabled) {
        return new HashMap<>(Map.of("roomId",room,"label","새 위치","placement",new HashMap<>(Map.of("x",x,"y",y,"z",z,"enabled",enabled))));
    }
    private String layout(int width,int depth) { return "{\"schemaVersion\":1,\"unit\":\"m\",\"origin\":\"FRONT_LEFT\",\"width\":"+width+",\"depth\":"+depth+",\"height\":3,\"boundary\":[[0,0],["+width+",0],["+width+","+depth+"],[0,"+depth+"]],\"objects\":[],\"seats\":[],\"zones\":[]}"; }
    private Object readLayout(int w,int d) { try{return new com.fasterxml.jackson.databind.ObjectMapper().readTree(layout(w,d));}catch(Exception e){throw new AssertionError(e);} }
    private String token(String type,long id) {
        var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id))
                .issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();
        return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();
    }
    private ResponseEntity<JsonNode> call(HttpMethod method,String path,Object body,String bearer) {
        var headers=new HttpHeaders();if(bearer!=null)headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);
        return client.exchange(URI.create(client.getRootUri()+path),method,new HttpEntity<>(body,headers),JsonNode.class);
    }
    @Test void rotatedRoomAllowsSensorSaveAndLayoutResaveButStillRejectsSensorOutsideNewBoundary() throws Exception {
        var mapper=new com.fasterxml.jackson.databind.ObjectMapper();
        var input=(com.fasterxml.jackson.databind.node.ObjectNode)mapper.readTree(layout(10,8));
        input.withArray("objects").add(mapper.readTree("{\"id\":\"d\",\"type\":\"DESK\",\"x\":0.5,\"y\":1,\"width\":0.5,\"depth\":0.5,\"rotation\":30}"));
        jdbc.update("UPDATE exam_room SET layout_json=CAST(? AS jsonb) WHERE exam_room_id=1",input.toString());
        ok(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("1",3,4,2,true),org));
        var sensorBefore=jdbc.queryForMap("SELECT placement_json::text,capabilities_json::text,status,heartbeat_at,observed_at FROM sensor_node WHERE sensor_node_id=1");
        ok(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",0,"confirmed",true,"layout",input),org));
        assertThat(jdbc.queryForMap("SELECT placement_json::text,capabilities_json::text,status,heartbeat_at,observed_at FROM sensor_node WHERE sensor_node_id=1")).isEqualTo(sensorBefore);
        var roomBefore=jdbc.queryForMap("SELECT layout_version,layout_json::text FROM exam_room WHERE exam_room_id=1");
        input.put("width",2);input.set("boundary",mapper.readTree("[[0,0],[2,0],[2,8],[0,8]]"));
        code(call(HttpMethod.PUT,"/api/v1/rooms/1/layout",Map.of("expectedVersion",1,"confirmed",true,"layout",input),org),409,"SENSOR_PLACEMENT_CONFLICT");
        assertThat(jdbc.queryForMap("SELECT layout_version,layout_json::text FROM exam_room WHERE exam_room_id=1")).isEqualTo(roomBefore);
        assertThat(jdbc.queryForMap("SELECT placement_json::text,capabilities_json::text,status,heartbeat_at,observed_at FROM sensor_node WHERE sensor_node_id=1")).isEqualTo(sensorBefore);
    }
    @Test void sensorSaveRejectsInvalidRotatedLayoutWithoutChangingNode() throws Exception {
        var mapper=new com.fasterxml.jackson.databind.ObjectMapper();var input=(com.fasterxml.jackson.databind.node.ObjectNode)mapper.readTree(layout(10,8));
        input.withArray("objects").add(mapper.readTree("{\"id\":\"d\",\"type\":\"DESK\",\"x\":0,\"y\":1,\"width\":1,\"depth\":1,\"rotation\":45}"));
        jdbc.update("UPDATE exam_room SET layout_json=CAST(? AS jsonb) WHERE exam_room_id=1",input.toString());
        var before=jdbc.queryForMap("SELECT * FROM sensor_node WHERE sensor_node_id=1");
        code(call(HttpMethod.PUT,"/api/v1/sensors/1/placement",save("1",1,2,2,true),org),400,"INVALID_PLACEMENT");
        assertThat(jdbc.queryForMap("SELECT * FROM sensor_node WHERE sensor_node_id=1")).isEqualTo(before);
    }
    private void ok(ResponseEntity<JsonNode> r) { assertThat(r.getStatusCode().value()).describedAs(String.valueOf(r.getBody())).isEqualTo(200); }
    private void code(ResponseEntity<JsonNode> r,int status,String code) {
        assertThat(r.getStatusCode().value()).describedAs(String.valueOf(r.getBody())).isEqualTo(status);assertThat(r.getBody().path("error").path("code").asText()).isEqualTo(code);
    }
}
