package com.signull.service.event;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.auth.SignullPrincipal;
import java.net.URI;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import javax.sql.DataSource;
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
class EventActionApiIntegrationTest {
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl);r.add("spring.datasource.username",POSTGRES::getUsername);r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;
    @Autowired DataSource dataSource;
    @Autowired ObjectMapper json;

    String org;
    static final String BASE="/api/v1/events/1/actions";

    @BeforeEach void fixtures() {
        jdbc.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        jdbc.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','one','unused'),(2,'기관2','two','unused')");
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'내 시험',CURRENT_DATE,'PREPARING'),(2,2,'외부',CURRENT_DATE,'PREPARING'),(3,1,'다른시험',CURRENT_DATE,'PREPARING')");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','PREPARING'),(2,2,1,'외부',now(),now()+interval '1 hour','PREPARING'),(3,3,1,'다른시험',now(),now()+interval '1 hour','PREPARING')");
        jdbc.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (1,1,'A','{}'),(2,1,'B','{}'),(3,2,'외부','{}'),(4,1,'다른시험','{}')");
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,control_json,baseline_json) VALUES (1,1,1,'PREPARING','SYNTHETIC','{\"keep\":true}','{\"legacy\":true,\"valid\":true}'),(2,2,3,'PREPARING','REPLAY','{}',NULL),(3,3,4,'PREPARING','LIVE','{}',NULL),(4,1,2,'PREPARING','SYNTHETIC','{}',NULL)");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (1,1,'본부','HQ'),(2,1,'복도','HALLWAY'),(3,1,'감독관','PROCTOR')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (2,1,1),(3,1,1)");
        jdbc.execute("INSERT INTO detection_event(detection_event_id,session_id,source_event_id,revision,signal_key,severity,status,analysis_json,first_observed_at,last_observed_at) VALUES (1,1,'one',1,'opaque-test','HIGH','OPEN','{\"keep\":true}',now()-interval '1 hour',now()),(2,2,'two',1,'foreign','HIGH','OPEN','{}',now(),now()),(3,3,'three',1,'other','HIGH','OPEN','{}',now(),now()),(4,4,'four',1,'unassigned','HIGH','OPEN','{}',now(),now())");
        org=token("ORG",1);
    }

    @Test void savesAcknowledgementAndMemoWithoutChangingAnalysisOrClosingEvent() {
        var before=event();var input=ack("HQ_ACK",1).put("recorderOperatorId","999");
        var response=post(input,token("OPERATOR",1));code(response,201,null);
        var data=response.getBody().path("data");assertThat(data.path("actionId").isTextual()).isTrue();
        assertThat(data.path("eventStatus").asText()).isEqualTo("OPEN");
        assertThat(Instant.parse(data.path("recordedAt").asText())).isEqualTo(jdbc.queryForObject("SELECT recorded_at FROM event_action",java.sql.Timestamp.class).toInstant());
        assertThat(jdbc.queryForObject("SELECT recorder_operator_id FROM event_action",Long.class)).isEqualTo(1);
        assertThat(jdbc.queryForObject("SELECT note FROM event_action",String.class)).isEqualTo("현장 전달 전 확인");
        assertPreserved(before,1);assertThat(response.getHeaders().getCacheControl()).isEqualTo("no-store");
        var listed=list(token("OPERATOR",1));code(listed,200,null);var row=listed.getBody().path("data").path("items").get(0);
        assertThat(row.path("actor").path("name").asText()).isEqualTo("본부");assertThat(row.path("recorderOperatorId").asText()).isEqualTo("1");
        assertThat(row.path("note").asText()).isEqualTo("현장 전달 전 확인");
        // meta.requestId(난수 UUID)와 meta.serverTime(나노초)에 "999"가 우연히 들어가 무작위로 깨진다.
        // 감시값은 data 가 돌려주면 안 되는 값이므로 data 안에서만 확인한다.
        var listedData=listed.getBody().path("data");
        assertThat(listedData.toString()).doesNotContain("analysis_json","receipt","canonicalRequest","password");
        assertThat(listedData.findValuesAsText("recorderOperatorId")).doesNotContain("999");
    }
    @Test void hallwayAndHeadquartersAcknowledgementsRemainSeparate() {
        code(post(ack("HQ_ACK",1),token("OPERATOR",1)),201,null);
        code(post(ack("HALLWAY_ACK",2),token("OPERATOR",2)),201,null);
        assertThat(jdbc.queryForList("SELECT action_type FROM event_action ORDER BY event_action_id",String.class)).containsExactly("HQ_ACK","HALLWAY_ACK");
        assertThat(version()).isEqualTo(2);
    }
    @Test void optionalNoteAndActorHintsAreSupportedAndSnapshotIsNotRewrittenOnRename() {
        var input=ack("HQ_ACK",1);input.remove("note");input.withObject("actor").put("name","본부").put("role","HQ");
        var bearer=token("OPERATOR",1);var first=post(input,bearer);code(first,201,null);
        jdbc.execute("UPDATE exam_operator SET name='변경된 이름' WHERE operator_id=1");
        var replay=post(input,bearer);code(replay,201,null);assertThat(replay.getBody().path("data")).isEqualTo(first.getBody().path("data"));
        var row=list(bearer).getBody().path("data").path("items").get(0);
        assertThat(row.path("actor").path("name").asText()).isEqualTo("본부");assertThat(row.path("note").isNull()).isTrue();
    }
    @Test void duplicateReceiptSurvivesLaterEventChangesAndChangedPayloadCannotOverwrite() {
        var bearer=token("OPERATOR",1);var input=ack("HQ_ACK",1);var first=post(input,bearer);code(first,201,null);
        jdbc.execute("UPDATE detection_event SET status='CLOSED',version=100,revision=7 WHERE detection_event_id=1");
        var replay=post(input,bearer);code(replay,201,null);assertThat(replay.getBody().path("data")).isEqualTo(first.getBody().path("data"));
        code(post(input.deepCopy().put("note","바꾼 메모"),bearer),409,"COMMAND_PAYLOAD_CONFLICT");
        assertThat(count()).isEqualTo(1);assertThat(version()).isEqualTo(100);
    }
    @Test void duplicateRequestCannotBeClaimedByAnotherRecorder() {
        var input=ack("HQ_ACK",1);code(post(input,token("OPERATOR",1)),201,null);
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (4,1,'다른 본부','HQ')");
        input.withObject("actor").put("operatorId","4");code(post(input,token("OPERATOR",4)),409,"COMMAND_PAYLOAD_CONFLICT");assertThat(count()).isEqualTo(1);
    }
    @Test void concurrentIdenticalRequestCreatesOneRecordAndOneVersion() throws Exception {
        var gate=new CountDownLatch(1);var input=ack("HQ_ACK",1);var bearer=token("OPERATOR",1);
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            var a=pool.submit(()->{gate.await();return post(input,bearer);});var b=pool.submit(()->{gate.await();return post(input,bearer);});gate.countDown();
            var first=a.get(12,TimeUnit.SECONDS);var second=b.get(12,TimeUnit.SECONDS);code(first,201,null);code(second,201,null);
            assertThat(first.getBody().path("data")).isEqualTo(second.getBody().path("data"));
        }
        assertThat(count()).isEqualTo(1);assertThat(version()).isEqualTo(1);
    }
    @Test void differentRequestIdsAppendHistoryRatherThanOverwritingEarlierMemo() {
        var bearer=token("OPERATOR",1);code(post(ack("HQ_ACK",1),bearer),201,null);code(post(ack("HQ_ACK",1).put("note","추가 확인"),bearer),201,null);
        assertThat(jdbc.queryForList("SELECT note FROM event_action ORDER BY event_action_id",String.class)).containsExactly("현장 전달 전 확인","추가 확인");
        assertThat(version()).isEqualTo(2);
    }
    @Test void proctorMissingAuthAndWrongRoleCannotCreateAcknowledgement() {
        code(post(ack("HQ_ACK",1),null),401,"AUTH_REQUIRED");code(list(null),401,"AUTH_REQUIRED");
        // 감독관은 배정 고사실 사건의 조치 이력을 볼 수 있지만 본부 확인은 기록할 수 없다 (자기 확인은 PROCTOR_ACK)
        for(String bearer:List.of(token("OPERATOR",3))) {code(post(ack("HQ_ACK",3),bearer),403,"ACCESS_DENIED");code(list(bearer),200,null);}
        code(post(ack("HQ_ACK",2),token("OPERATOR",2)),403,"ACCESS_DENIED");
        code(post(ack("HALLWAY_ACK",1),token("OPERATOR",1)),403,"ACCESS_DENIED");assertThat(count()).isZero();
    }
    @Test void proctorRecordsOwnAcknowledgementOnAssignedRoomEvenDuringExam() {
        var before=event();var bearer=token("OPERATOR",3);
        // 시험 중(준비 종료)에도 배정 고사실 사건은 확인할 수 있고, 사건 상태·분석 결과는 바뀌지 않는다
        jdbc.execute("UPDATE exam SET status='RUNNING' WHERE exam_id=1");
        var response=post(ack("PROCTOR_ACK",3),bearer);code(response,201,null);
        assertThat(response.getBody().path("data").path("eventStatus").asText()).isEqualTo("OPEN");assertPreserved(before,1);
        var row=list(bearer).getBody().path("data").path("items").get(0);
        assertThat(row.path("actionType").asText()).isEqualTo("PROCTOR_ACK");assertThat(row.path("actor").path("role").asText()).isEqualTo("PROCTOR");
        // 배정 밖 고사실(사건 4)은 거부, 감독관은 다른 확인 종류·정책 미정 조치를 쓸 수 없고, 다른 역할은 PROCTOR_ACK 를 쓸 수 없다
        code(call(HttpMethod.POST,"/api/v1/events/4/actions",ack("PROCTOR_ACK",3),bearer),403,"ACCESS_DENIED");
        for(String type:List.of("HQ_ACK","HALLWAY_ACK","RELAY")) code(post(ack(type,3),bearer),403,"ACCESS_DENIED");
        code(post(ack("PROCTOR_ACK",1),token("OPERATOR",1)),403,"ACCESS_DENIED");
        code(post(ack("PROCTOR_ACK",2),token("OPERATOR",2)),403,"ACCESS_DENIED");
        assertThat(count()).isEqualTo(1);
    }
    @Test void fieldResultUpdatesEventResultKeepsHistoryAndLeavesStatus() {
        var proctor=token("OPERATOR",3);
        jdbc.execute("UPDATE exam SET status='RUNNING' WHERE exam_id=1");
        var found=field("DEVICE_FOUND",3).put("note","AI 글래스 발견, 응시자 가방 안");
        var response=post(found,proctor);code(response,201,null);
        assertThat(response.getBody().at("/data/eventStatus").asText()).isEqualTo("OPEN");
        assertThat(event().get("field_result")).isEqualTo("DEVICE_FOUND");assertThat(event().get("status")).isEqualTo("OPEN");assertThat(version()).isEqualTo(1);
        var row=list(proctor).getBody().at("/data/items/0");
        assertThat(row.path("actionType").asText()).isEqualTo("FIELD_RESULT");assertThat(row.path("result").asText()).isEqualTo("DEVICE_FOUND");
        assertThat(row.path("note").asText()).isEqualTo("AI 글래스 발견, 응시자 가방 안");
        code(post(found,proctor),201,null);assertThat(count()).isEqualTo(1);
        // 다른 담당자가 나중에 남긴 결과가 사건 결과가 되고 앞선 기록은 이력으로 남는다. 확인(ACK)은 결과를 지우지 않는다
        code(post(field("NO_DEVICE",1),token("OPERATOR",1)),201,null);
        code(post(ack("PROCTOR_ACK",3),proctor),201,null);
        assertThat(event().get("field_result")).isEqualTo("NO_DEVICE");assertThat(version()).isEqualTo(3);
        assertThat(jdbc.queryForList("SELECT result_value FROM event_action ORDER BY event_action_id",String.class)).containsExactly("DEVICE_FOUND","NO_DEVICE",null);
    }
    @Test void fieldResultRequiresKnownValueAndRejectsUnrelatedFields() {
        var bearer=token("OPERATOR",3);
        var missing=field("DEVICE_FOUND",3);missing.remove("result");code(post(missing,bearer),400,"INVALID_REQUEST");
        for(String value:List.of("FOUND","device_found"," ")) code(post(field(value,3),bearer),400,"INVALID_REQUEST");
        code(post(field("DEVICE_FOUND",3).put("result",1),bearer),400,"INVALID_REQUEST");
        for(String extra:List.of("recipient","channel","correctsActionId")) code(post(field("DEVICE_FOUND",3).put(extra,"x"),bearer),400,"INVALID_REQUEST");
        code(call(HttpMethod.POST,"/api/v1/events/4/actions",field("DEVICE_FOUND",3),bearer),403,"ACCESS_DENIED");
        assertThat(count()).isZero();assertThat(event().get("field_result")).isNull();
    }
    @Test void organizationAcknowledgementKeepsActualRecorderAndOriginalReceipt() {
        var before=event();var input=organizationAck();
        var first=post(input,org);code(first,201,null);
        assertThat(jdbc.queryForObject("SELECT recorder_organization_id FROM event_action",Long.class)).isEqualTo(1);
        assertThat(jdbc.queryForObject("SELECT recorder_operator_id FROM event_action",Long.class)).isNull();
        assertPreserved(before,1);
        jdbc.execute("UPDATE organization SET name='변경기관' WHERE organization_id=1");
        var replay=post(input,org);code(replay,201,null);
        assertThat(replay.getBody().path("data")).isEqualTo(first.getBody().path("data"));
        var listed=list(org);code(listed,200,null);var row=listed.getBody().at("/data/items/0");
        assertThat(row.path("recorderOrganizationId").asText()).isEqualTo("1");
        assertThat(row.path("recorderOperatorId").isNull()).isTrue();
        assertThat(row.at("/actor/organizationId").asText()).isEqualTo("1");
        assertThat(row.at("/actor/name").asText()).isEqualTo("기관1");
        assertThat(row.at("/actor/role").asText()).isEqualTo("ORG");
        code(post(input.deepCopy().put("note","변경"),org),409,"COMMAND_PAYLOAD_CONFLICT");
    }
    @Test void organizationScopeAndActorTypeCannotBeSpoofed() {
        var input=organizationAck();
        for(String eventId:List.of("2","999")) {
            code(call(HttpMethod.POST,"/api/v1/events/"+eventId+"/actions",input,org),403,"ACCESS_DENIED");
            code(call(HttpMethod.GET,"/api/v1/events/"+eventId+"/actions",null,org),403,"ACCESS_DENIED");
        }
        code(post(input,token("ORG",2)),403,"ACCESS_DENIED");
        code(post(input,token("OPERATOR",1)),403,"ACCESS_DENIED");
        code(post(ack("HQ_ACK",1),org),403,"ACCESS_DENIED");
        code(post(input.deepCopy().put("actionType","HALLWAY_ACK"),org),403,"ACCESS_DENIED");
        input.withObject("actor").put("operatorId","1");code(post(input,org),400,"INVALID_REQUEST");
        input=organizationAck();input.withObject("actor").put("organizationId","2");code(post(input,org),403,"ACCESS_DENIED");
        assertThat(count()).isZero();
        code(call(HttpMethod.POST,"/api/v1/events/3/actions",organizationAck(),org),201,null);
    }
    @Test void identicalNumericIdsDoNotAllowReplayingAnotherPrincipalTypesReceipt() {
        var operator=ack("HQ_ACK",1);var organization=organizationAck().put("requestId",operator.path("requestId").asText());
        code(post(operator,token("OPERATOR",1)),201,null);
        code(post(organization,org),409,"COMMAND_PAYLOAD_CONFLICT");
        operator.put("requestId",UUID.randomUUID().toString());organization.put("requestId",operator.path("requestId").asText());
        code(post(organization,org),201,null);
        code(post(operator,token("OPERATOR",1)),409,"COMMAND_PAYLOAD_CONFLICT");
        assertThat(count()).isEqualTo(2);
    }
    @Test void databaseRequiresExactlyOneExistingRecorder() {
        code(post(organizationAck(),org),201,null);
        assertThatThrownBy(()->jdbc.execute("UPDATE event_action SET recorder_operator_id=1")).isInstanceOf(org.springframework.dao.DataIntegrityViolationException.class);
        assertThatThrownBy(()->jdbc.execute("UPDATE event_action SET recorder_organization_id=NULL")).isInstanceOf(org.springframework.dao.DataIntegrityViolationException.class);
        assertThatThrownBy(()->jdbc.execute("UPDATE event_action SET recorder_organization_id=999")).isInstanceOf(org.springframework.dao.DataIntegrityViolationException.class);
    }
    ObjectNode organizationAck() {var input=ack("HQ_ACK",1);input.putObject("actor").put("organizationId","1");return input;}
    @ParameterizedTest @ValueSource(strings={"2","3","999"})
    void foreignOtherExamAndMissingEventsHaveSameNonDisclosingResponse(String event) {
        var bearer=token("OPERATOR",1);
        code(call(HttpMethod.POST,"/api/v1/events/"+event+"/actions",ack("HQ_ACK",1),bearer),403,"ACCESS_DENIED");
        code(call(HttpMethod.GET,"/api/v1/events/"+event+"/actions",null,bearer),403,"ACCESS_DENIED");
    }
    @Test void hallwayCannotUseUnassignedOrPolicyRestrictedRoomsAndCannotReplayAfterRevocation() {
        var bearer=token("OPERATOR",2);var input=ack("HALLWAY_ACK",2);code(post(input,bearer),201,null);
        code(call(HttpMethod.GET,"/api/v1/events/4/actions",null,bearer),403,"ACCESS_DENIED");
        jdbc.execute("UPDATE operator_room SET validity_json='{\"undecided\":true}' WHERE operator_id=2");
        code(post(input,bearer),403,"ACCESS_DENIED");code(list(bearer),403,"ACCESS_DENIED");
        jdbc.execute("DELETE FROM operator_room WHERE operator_id=2");code(post(input,bearer),403,"ACCESS_DENIED");assertThat(count()).isEqualTo(1);
    }
    @Test void actorIdRoleAndNameAreVerifiedInsteadOfTrustingRequestClaims() {
        var bearer=token("OPERATOR",1);
        var input=ack("HQ_ACK",2);code(post(input,bearer),403,"ACCESS_DENIED");
        input=ack("HQ_ACK",1);input.withObject("actor").put("role","HALLWAY");code(post(input,bearer),400,"INVALID_REQUEST");
        input=ack("HQ_ACK",1);input.withObject("actor").put("name","사칭");code(post(input,bearer),400,"INVALID_REQUEST");assertThat(count()).isZero();
    }
    @ParameterizedTest @ValueSource(strings={"RELAY","CORRECTION"})
    void undecidedActionsAreExplicitlyBlockedAndDoNotChangeState(String type) {
        var before=event();var response=post(ack(type,1),token("OPERATOR",1));code(response,409,"POLICY_UNRESOLVED");assertPreserved(before,0);assertThat(count()).isZero();
    }
    @ParameterizedTest @ValueSource(strings={"requestId","actionType","actedAt","actor"})
    void requiredFieldsRejectMissingWrongTypesAndNull(String field) {
        var bearer=token("OPERATOR",1);var input=ack("HQ_ACK",1);input.remove(field);code(post(input,bearer),400,"INVALID_REQUEST");
        input=ack("HQ_ACK",1).put(field,123);code(post(input,bearer),400,"INVALID_REQUEST");
        input=ack("HQ_ACK",1).putNull(field);code(post(input,bearer),400,"INVALID_REQUEST");assertThat(count()).isZero();
    }
    @Test void timestampUuidMemoAndIrrelevantActionFieldsAreValidatedBeforeDatabaseWrite() {
        var bearer=token("OPERATOR",1);
        for(String uuid:List.of("not-uuid","1-1-1-1-1")) code(post(ack("HQ_ACK",1).put("requestId",uuid),bearer),400,"INVALID_REQUEST");
        for(String time:List.of("yesterday","2026-10-29T10:00:00+09:00","+999999999-01-01T00:00:00Z","0000-01-01T00:00:00Z")) code(post(ack("HQ_ACK",1).put("actedAt",time),bearer),400,"INVALID_REQUEST");
        for(String field:List.of("recipient","channel","result","correctsActionId")) code(post(ack("HQ_ACK",1).put(field,"not-applicable"),bearer),400,"INVALID_REQUEST");
        for(String note:List.of(" ","x".repeat(4001),"bad\u0000text")) code(post(ack("HQ_ACK",1).put("note",note),bearer),400,"INVALID_REQUEST");
        code(post(ack("HQ_ACK",1).put("actionType","NOTE"),bearer),400,"INVALID_REQUEST");
        code(post(ack("HQ_ACK",1).put("note",true),bearer),400,"INVALID_REQUEST");assertThat(count()).isZero();
    }
    @Test void paginatedReadIsEventBoundAndNeverAutomaticallyAcknowledges() {
        var bearer=token("OPERATOR",1);code(list(bearer),200,null);assertThat(count()).isZero();assertThat(version()).isZero();
        code(post(ack("HQ_ACK",1),bearer),201,null);code(post(ack("HQ_ACK",1),bearer),201,null);
        var first=call(HttpMethod.GET,BASE+"?limit=1",null,bearer);code(first,200,null);var page=first.getBody().path("data");
        assertThat(page.path("items").size()).isEqualTo(1);String cursor=page.path("nextCursor").asText();assertThat(cursor).isNotBlank();
        var next=call(HttpMethod.GET,BASE+"?limit=1&cursor="+cursor,null,bearer);code(next,200,null);
        assertThat(next.getBody().path("data").path("nextCursor").isNull()).isTrue();
        assertThat(next.getBody().path("data").path("items").get(0).path("actionId")).isNotEqualTo(page.path("items").get(0).path("actionId"));
        code(call(HttpMethod.GET,"/api/v1/events/4/actions?cursor="+cursor,null,bearer),400,"INVALID_REQUEST");
        code(call(HttpMethod.GET,BASE+"?limit=101",null,bearer),400,"INVALID_REQUEST");assertThat(version()).isEqualTo(2);
    }
    @Test void unknownLegacyMetadataIsPreservedWithoutLeakingRawJsonOrInventingActor() {
        var bearer=token("OPERATOR",1);var input=ack("HQ_ACK",1);code(post(input,bearer),201,null);
        jdbc.execute("UPDATE event_action SET actor_json='{\"secret\":\"never-expose\",\"future\":true}'");var before=jdbc.queryForMap("SELECT * FROM event_action");
        var response=list(bearer);code(response,200,null);assertThat(response.getBody().path("data").path("items").get(0).path("actor").isNull()).isTrue();
        assertThat(response.getBody().toString()).doesNotContain("never-expose","future","secret");
        code(post(input,bearer),409,"POLICY_UNRESOLVED");assertThat(jdbc.queryForMap("SELECT * FROM event_action")).isEqualTo(before);
    }
    @Test void resourceVersionExhaustionRollsBackAndReplayStillWorks() {
        var bearer=token("OPERATOR",1);var input=ack("HQ_ACK",1);code(post(input,bearer),201,null);
        jdbc.execute("UPDATE detection_event SET version=9223372036854775807 WHERE detection_event_id=1");
        code(post(input,bearer),201,null);code(post(ack("HQ_ACK",1),bearer),409,"EVENT_STATE_CONFLICT");assertThat(count()).isEqualTo(1);
    }
    @ParameterizedTest @ValueSource(strings={"actionId","recordedAt","eventStatus"})
    void incompleteStoredReceiptIsPolicyConflictRatherThanBadRequestOrServerError(String field) {
        var input=ack("HQ_ACK",1);var bearer=token("OPERATOR",1);code(post(input,bearer),201,null);
        jdbc.update("UPDATE event_action SET actor_json=jsonb_set(actor_json,'{receipt}',(actor_json->'receipt')-?)",field);
        var before=jdbc.queryForMap("SELECT * FROM event_action");code(post(input,bearer),409,"POLICY_UNRESOLVED");
        assertThat(jdbc.queryForMap("SELECT * FROM event_action")).isEqualTo(before);assertThat(version()).isEqualTo(1);
    }
    @Test void futureMetadataVersionCannotWrapAroundToCurrentVersion() {
        var input=ack("HQ_ACK",1);var bearer=token("OPERATOR",1);code(post(input,bearer),201,null);
        jdbc.execute("UPDATE event_action SET actor_json=jsonb_set(actor_json,'{schemaVersion}','4294967297')");
        code(post(input,bearer),409,"POLICY_UNRESOLVED");
        assertThat(list(bearer).getBody().path("data").path("items").get(0).path("actor").isNull()).isTrue();
    }
    @Test void differentPayloadsSharingRequestIdDoNotBothWinConcurrentWrites() throws Exception {
        var gate=new CountDownLatch(1);var a=ack("HQ_ACK",1);var b=a.deepCopy().put("note","다른 요청");var bearer=token("OPERATOR",1);
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            var first=pool.submit(()->{gate.await();return post(a,bearer);});var second=pool.submit(()->{gate.await();return post(b,bearer);});gate.countDown();
            var one=first.get(12,TimeUnit.SECONDS);var two=second.get(12,TimeUnit.SECONDS);
            assertThat(List.of(one.getStatusCode().value(),two.getStatusCode().value())).containsExactlyInAnyOrder(201,409);
            code(one.getStatusCode().value()==409?one:two,409,"COMMAND_PAYLOAD_CONFLICT");
        }
        assertThat(count()).isEqualTo(1);assertThat(version()).isEqualTo(1);
    }
    @Test void unknownOperatorAccessPolicyFailsClosedOnReadsAndWrites() {
        var bearer=token("OPERATOR",1);jdbc.execute("UPDATE exam_operator SET access_policy_json='{\"undecided\":true}' WHERE operator_id=1");
        code(post(ack("HQ_ACK",1),bearer),401,"AUTH_REQUIRED");code(list(bearer),401,"AUTH_REQUIRED");assertThat(count()).isZero();
    }
    @Test void pendingWriteRechecksAssignmentAfterWaitingForEventLock() throws Exception {
        var bearer=token("OPERATOR",2);var input=ack("HALLWAY_ACK",2);
        try(var held=dataSource.getConnection();var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            held.setAutoCommit(false);try(var statement=held.createStatement()){statement.executeQuery("SELECT detection_event_id FROM detection_event WHERE detection_event_id=1 FOR UPDATE").close();}
            var pending=pool.submit(()->post(input,bearer));boolean waiting=false;long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(5);
            while(System.nanoTime()<deadline) {waiting=Boolean.TRUE.equals(jdbc.queryForObject("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE wait_event_type='Lock' AND query LIKE '%detection_event%FOR UPDATE%')",Boolean.class));if(waiting) break;Thread.sleep(20);}
            try {assertThat(waiting).isTrue();jdbc.execute("DELETE FROM operator_room WHERE operator_id=2");held.commit();} finally {held.rollback();}
            code(pending.get(8,TimeUnit.SECONDS),403,"ACCESS_DENIED");
        }
        assertThat(count()).isZero();assertThat(version()).isZero();
    }

    ObjectNode ack(String type,long actor) {var value=json.createObjectNode().put("requestId",UUID.randomUUID().toString()).put("actionType",type).put("actedAt","2026-10-29T01:00:00.123456Z").put("note","현장 전달 전 확인");value.putObject("actor").put("operatorId",Long.toString(actor));return value;}
    ObjectNode field(String result,long actor) {var value=ack("FIELD_RESULT",actor).put("result",result);value.remove("note");return value;}
    int count() {return jdbc.queryForObject("SELECT count(*) FROM event_action",Integer.class);}
    long version() {return jdbc.queryForObject("SELECT version FROM detection_event WHERE detection_event_id=1",Long.class);}
    Map<String,Object> event() {return jdbc.queryForMap("SELECT session_id,source_event_id,revision,signal_key,severity,status,field_result,analysis_json::text,first_observed_at,last_observed_at,version FROM detection_event WHERE detection_event_id=1");}
    void assertPreserved(Map<String,Object> before,long version) {var expected=new HashMap<>(before);expected.put("version",version);assertThat(event()).isEqualTo(expected);}
    ResponseEntity<JsonNode> post(Object body,String bearer) {return call(HttpMethod.POST,BASE,body,bearer);}
    ResponseEntity<JsonNode> list(String bearer) {return call(HttpMethod.GET,BASE,null,bearer);}
    ResponseEntity<JsonNode> call(HttpMethod method,String path,Object body,String bearer) {var headers=new HttpHeaders();if(bearer!=null) headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);return client.exchange(URI.create(client.getRootUri()+path),method,new HttpEntity<>(body,headers),JsonNode.class);}
    String token(String type,long id) {var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id)).issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();}
    void code(ResponseEntity<JsonNode> response,int status,String error) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);if(error!=null) assertThat(response.getBody().path("error").path("code").asText()).isEqualTo(error);}
}

