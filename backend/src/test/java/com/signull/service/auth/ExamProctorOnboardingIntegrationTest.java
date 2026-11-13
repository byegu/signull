package com.signull.service.auth;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.*;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

@Tag("integration")
@Testcontainers
@ActiveProfiles("dev")
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
        "auth.jwt.access-token-ttl=PT5M", "auth.login.max-attempts=1000", "signull.proctor.max-registrations=3"
})
class ExamProctorOnboardingIntegrationTest {
    @Container static final PostgreSQLContainer<?> POSTGRES = new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry p) {
        p.add("spring.datasource.url", POSTGRES::getJdbcUrl);
        p.add("spring.datasource.username", POSTGRES::getUsername);
        p.add("spring.datasource.password", POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;

    @Test void approvalAddsOnlyCurrentAssignmentsAndRotationRevokesOldCredentials() {
        long exam = exam(); String org = token("ORG", "1");
        var invitation = call(HttpMethod.POST, invitations(exam), org, null);
        assertThat(invitation.getStatusCode().value()).isEqualTo(201);
        assertThat(invitation.getHeaders().getCacheControl()).contains("no-store");
        assertThat(jdbc.queryForObject("SELECT issued_by FROM exam_invitation WHERE exam_id=?",Long.class,exam)).isEqualTo(1L);
        String invite = invitation.getBody().at("/data/invitationCode").asText();
        assertThat(invite).matches("I-[0-9A-F]{24}");
        var registered = register(invite.toLowerCase().replace("-", ""), " 동명이인 ");
        assertThat(registered.getStatusCode().value()).isEqualTo(201);
        var data = registered.getBody().path("data");
        String id = data.path("operatorId").asText(), code = data.path("personalCode").asText();
        assertThat(code).matches("[0-9A-F]{8}");
        String formatted = code.substring(0,4).toLowerCase()+" – "+code.substring(4).toLowerCase();
        assertThat(loginResponse("동명이인", formatted).getStatusCode().value()).isEqualTo(200);
        assertThat(loginResponse("동명이인", code+"0").getStatusCode().value()).isEqualTo(400);
        String pending = login("동명이인", code);
        jdbc.update("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (?,1,1)",Long.parseLong(id));
        var me = call(HttpMethod.GET, "/api/v1/me", pending, null).getBody().path("data");
        assertThat(me.path("subjectId").asText()).isEqualTo(id);
        assertThat(me.path("role").asText()).isEqualTo("PENDING_PROCTOR");
        assertThat(me.path("enrollmentStatus").asText()).isEqualTo("PENDING");
        assertThat(me.path("permissions").size()).isZero();
        assertThat(me.path("roomIds").size()).isZero();
        assertThat(me.path("periodIds").size()).isZero();
        assertThat(call(HttpMethod.GET, "/api/v1/rooms/1", pending, null).getStatusCode().value()).isEqualTo(403);
        assertThat(call(HttpMethod.PUT, "/api/v1/operators/"+id+"/rooms", org, Map.of("roomIds", List.of("1"))).getStatusCode().value()).isEqualTo(409);
        assertThat(call(HttpMethod.GET, "/api/v1/me", token("OPERATOR", id), null).getStatusCode().value()).isEqualTo(401);
        var approved = call(HttpMethod.POST, registration(exam,id)+"/approve",org,Map.of("roomIds",List.of("1"),"expectedVersion",0));
        assertThat(approved.getStatusCode().value()).isEqualTo(200);
        assertThat(approved.getBody().at("/data/status").asText()).isEqualTo("APPROVED");
        assertThat(jdbc.queryForObject("SELECT changed_by FROM exam_proctor_registration WHERE operator_id=?",Long.class,Long.parseLong(id))).isEqualTo(1L);
        assertThat(call(HttpMethod.GET,"/api/v1/rooms/1",pending,null).getStatusCode().value()).isEqualTo(200);
        assertThat(call(HttpMethod.GET,"/api/v1/rooms/2",pending,null).getStatusCode().value()).isEqualTo(403);
        assertThat(call(HttpMethod.POST,registration(exam,id)+"/approve",org,Map.of("roomIds",List.of("1"),"expectedVersion",0)).getStatusCode().value()).isEqualTo(409);
        var rotated=call(HttpMethod.POST,registration(exam,id)+"/personal-code",org,Map.of("expectedVersion",1));
        assertThat(rotated.getStatusCode().value()).isEqualTo(200);
        assertThat(call(HttpMethod.GET,"/api/v1/me",pending,null).getStatusCode().value()).isEqualTo(401);
        assertThat(loginResponse("동명이인",code).getStatusCode().value()).isEqualTo(401);
        String newToken=login("동명이인",rotated.getBody().at("/data/personalCode").asText());
        assertThat(call(HttpMethod.PUT,"/api/v1/operators/"+id+"/rooms",org,Map.of("roomIds",List.of("2"))).getStatusCode().value()).isEqualTo(200);
        String legacy="P-"+"0123456789ABCDEF".repeat(2);
        jdbc.update("UPDATE exam_proctor_registration SET code_digest=encode(sha256(convert_to(?,'UTF8')),'hex') WHERE operator_id=?",legacy.replace("-",""),Long.parseLong(id));
        assertThat(loginResponse("동명이인",legacy).getStatusCode().value()).isEqualTo(200);
        assertThat(call(HttpMethod.GET,"/api/v1/rooms/1",newToken,null).getStatusCode().value()).isEqualTo(403);
        assertThat(call(HttpMethod.GET,"/api/v1/rooms/2",newToken,null).getStatusCode().value()).isEqualTo(200);
        assertThat(call(HttpMethod.POST,registration(exam,id)+"/revoke",org,Map.of("expectedVersion",2)).getStatusCode().value()).isEqualTo(200);
        assertThat(call(HttpMethod.GET,"/api/v1/me",newToken,null).getStatusCode().value()).isEqualTo(401);
        assertThat(jdbc.queryForObject("SELECT count(*) FROM operator_room WHERE operator_id=?",Long.class,Long.parseLong(id))).isZero();
        assertThat(call(HttpMethod.PUT,"/api/v1/operators/"+id+"/rooms",org,Map.of("roomIds",List.of("1"))).getStatusCode().value()).isEqualTo(409);
    }

    @Test void concurrentApprovalHasOneWinnerAndCannotAssignForeignRooms() throws Exception {
        long exam=exam();String org=token("ORG","1");
        String id=register(issue(exam,org),"경합").getBody().at("/data/operatorId").asText();
        jdbc.update("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (9002,'외부2','onboard-foreign2','unused') ON CONFLICT DO NOTHING");
        jdbc.update("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (9002,9002,'외부실','{}') ON CONFLICT DO NOTHING");
        assertThat(call(HttpMethod.POST,registration(exam,id)+"/approve",org,Map.of("roomIds",List.of("9002"),"expectedVersion",0)).getStatusCode().value()).isEqualTo(403);
        assertThat(call(HttpMethod.POST,registration(exam,id)+"/approve",token("ORG","9002"),Map.of("roomIds",List.of("1"),"expectedVersion",0)).getStatusCode().value()).isEqualTo(403);
        assertThat(call(HttpMethod.POST,registration(exam,id)+"/approve",org,Map.of("roomIds",List.of(),"expectedVersion",0)).getStatusCode().value()).isEqualTo(400);
        var ready=new CountDownLatch(2);var start=new CountDownLatch(1);
        try(var executor=Executors.newFixedThreadPool(2)) {
            Callable<Integer> approve=()->{ready.countDown();start.await();return call(HttpMethod.POST,registration(exam,id)+"/approve",org,Map.of("roomIds",List.of("1"),"expectedVersion",0)).getStatusCode().value();};
            var first=executor.submit(approve);var second=executor.submit(approve);
            assertThat(ready.await(5,TimeUnit.SECONDS)).isTrue();start.countDown();
            assertThat(List.of(first.get(10,TimeUnit.SECONDS),second.get(10,TimeUnit.SECONDS))).containsExactlyInAnyOrder(200,409);
        }
        assertThat(jdbc.queryForObject("SELECT count(*) FROM operator_room WHERE operator_id=?",Long.class,Long.parseLong(id))).isEqualTo(1);
    }

    @Test void activePeriodBlocksRegistrationAndApprovalEvenWhenExamAggregateIsStale() {
        long exam=exam();String org=token("ORG","1"),invite=issue(exam,org);
        String id=register(invite,"진행확인").getBody().at("/data/operatorId").asText();
        jdbc.update("INSERT INTO exam_period(exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (?,1,'진행교시',now(),now()+interval '1 hour','RUNNING')",exam);
        assertThat(register(invite,"지연등록").getStatusCode().value()).isEqualTo(401);
        assertThat(call(HttpMethod.POST,registration(exam,id)+"/approve",org,Map.of("roomIds",List.of("1"),"expectedVersion",0)).getStatusCode().value()).isEqualTo(409);
    }

    @Test void sameNamesRemainSeparateAndInvitationRotationCannotResetCumulativeLimit() {
        long exam=exam(); String org=token("ORG","1");
        String invite=issue(exam,org);
        var first=register(invite,"동명").getBody().path("data");
        var second=register(invite,"동명").getBody().path("data");
        assertThat(first.path("operatorId")).isNotEqualTo(second.path("operatorId"));
        assertThat(loginResponse("틀린이름",first.path("personalCode").asText()).getStatusCode().value()).isEqualTo(401);
        assertThat(loginResponse("동명",invite).getStatusCode().value()).isEqualTo(400);
        assertThat(register(first.path("personalCode").asText(),"동명").getStatusCode().value()).isEqualTo(400);
        String replaced=issue(exam,org);
        assertThat(register(invite,"실패").getStatusCode().value()).isEqualTo(401);
        assertThat(register(replaced,"세번째").getStatusCode().value()).isEqualTo(201);
        assertThat(register(issue(exam,org),"네번째").getStatusCode().value()).isEqualTo(409);
        var page=call(HttpMethod.GET,"/api/v1/exams/"+exam+"/registrations?limit=1",org,null).getBody().path("data");
        assertThat(page.path("items").size()).isEqualTo(1);
        assertThat(page.path("nextCursor").isTextual()).isTrue();
        var status=call(HttpMethod.GET,invitations(exam),org,null).getBody();
        assertThat(status.at("/data/registrationCount").asInt()).isEqualTo(3);
        assertThat(status.toString()).doesNotContain("invitationCode",replaced,first.path("personalCode").asText());
        assertThat(call(HttpMethod.DELETE,invitations(exam),org,null).getStatusCode().value()).isEqualTo(204);
        assertThat(call(HttpMethod.GET,invitations(exam),org,null).getBody().at("/data/available").asBoolean()).isFalse();
        assertThat(loginResponse("동명",first.path("personalCode").asText()).getStatusCode().value()).isEqualTo(200);
    }

    @Test void expirationEndedExamAndForeignOwnershipDenyAccess() {
        long exam=exam(); String org=token("ORG","1");
        String invite=issue(exam,org);
        var registered=register(invite,"만료").getBody().path("data");
        String id=registered.path("operatorId").asText(), code=registered.path("personalCode").asText();
        String user=login("만료",code);
        jdbc.update("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (9001,'외부','onboard-foreign','unused') ON CONFLICT DO NOTHING");
        assertThat(call(HttpMethod.GET,invitations(exam),token("ORG","9001"),null).getStatusCode().value()).isEqualTo(403);
        jdbc.update("UPDATE exam SET status='ENDED' WHERE exam_id=?",exam);
        assertThat(loginResponse("만료",code).getStatusCode().value()).isEqualTo(401);
        assertThat(call(HttpMethod.GET,"/api/v1/me",user,null).getStatusCode().value()).isEqualTo(401);
        assertThat(call(HttpMethod.POST,registration(exam,id)+"/approve",org,Map.of("roomIds",List.of("1"),"expectedVersion",0)).getStatusCode().value()).isEqualTo(409);
        jdbc.update("UPDATE exam SET status='PREPARING' WHERE exam_id=?",exam);
        jdbc.update("UPDATE exam_proctor_registration SET expires_at=now()-interval '1 second' WHERE operator_id=?",Long.parseLong(id));
        assertThat(loginResponse("만료",code).getStatusCode().value()).isEqualTo(401);
        assertThat(call(HttpMethod.GET,"/api/v1/me",user,null).getStatusCode().value()).isEqualTo(401);
        jdbc.update("UPDATE exam_invitation SET expires_at=now()-interval '1 second' WHERE exam_id=?",exam);
        assertThat(register(invite,"만료초대").getStatusCode().value()).isEqualTo(401);
    }

    private long exam() { return jdbc.queryForObject("INSERT INTO exam(organization_id,name,exam_date,status) VALUES (1,?,CURRENT_DATE,'PREPARING') RETURNING exam_id",Long.class,"가입시험-"+UUID.randomUUID()); }
    private String invitations(long exam) { return "/api/v1/exams/"+exam+"/invitations"; }
    private String registration(long exam,String id) { return "/api/v1/exams/"+exam+"/registrations/"+id; }
    private String issue(long exam,String org) { var r=call(HttpMethod.POST,invitations(exam),org,null); assertThat(r.getStatusCode().value()).isEqualTo(201); return r.getBody().at("/data/invitationCode").asText(); }
    private ResponseEntity<JsonNode> register(String code,String name) { return call(HttpMethod.POST,"/api/v1/auth/proctor/register",null,Map.of("invitationCode",code,"name",name)); }
    private ResponseEntity<JsonNode> loginResponse(String name,String code) { return call(HttpMethod.POST,"/api/v1/auth/proctor/login",null,Map.of("name",name,"personalCode",code)); }
    private String login(String name,String code) { var r=loginResponse(name,code); assertThat(r.getStatusCode().value()).isEqualTo(200); return r.getBody().at("/data/accessToken").asText(); }
    private ResponseEntity<JsonNode> call(HttpMethod method,String path,String token,Object body) {
        var headers=new HttpHeaders(); if(token!=null) headers.setBearerAuth(token);
        return client.exchange(path,method,new HttpEntity<>(body,headers),JsonNode.class);
    }
    private String token(String type,String id) {
        var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(id)
                .issuedAt(Instant.now().minusSeconds(1)).notBefore(Instant.now().minusSeconds(1)).expiresAt(Instant.now().plusSeconds(300)).claim("principalType",type).build();
        return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();
    }
}

