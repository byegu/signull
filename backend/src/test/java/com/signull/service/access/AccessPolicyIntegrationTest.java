package com.signull.service.access;

import static org.assertj.core.api.Assertions.*;
import static com.signull.service.access.Permission.*;

import com.signull.service.auth.AuthStore;
import com.signull.service.auth.SignullPrincipal;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.test.context.*;
import org.springframework.transaction.annotation.Transactional;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.*;

@Tag("integration") @Testcontainers @ActiveProfiles("dev") @Transactional
@SpringBootTest(properties={"auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=", "auth.jwt.access-token-ttl=PT5M"})
class AccessPolicyIntegrationTest {
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl); r.add("spring.datasource.username",POSTGRES::getUsername); r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired JdbcTemplate jdbc;
    @Autowired AuthStore store;
    @Autowired AccessPolicy policy;
    SignullPrincipal org,hq,hall,proctor;

    @BeforeEach void fixtures() {
        org=store.resolve(SignullPrincipal.Type.ORG,1);
        hq=store.resolve(SignullPrincipal.Type.OPERATOR,1);
        hall=store.resolve(SignullPrincipal.Type.OPERATOR,2);
        proctor=store.resolve(SignullPrincipal.Type.OPERATOR,3);
        jdbc.update("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (100,'타기관','other','hash')");
        jdbc.update("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (100,100,'타기관 시험',CURRENT_DATE,'PREPARING'),(200,1,'같은 기관 다른 시험',CURRENT_DATE,'PREPARING')");
        jdbc.update("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (100,100,1,'교시',now(),now()+interval '1 hour','PREPARING'),(200,200,1,'교시',now(),now()+interval '1 hour','PREPARING')");
        jdbc.update("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (100,100,'타기관 방','{}'),(200,1,'다른 시험 방','{}')");
        jdbc.update("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind) VALUES (100,100,100,'PREPARING','SYNTHETIC'),(200,200,200,'PREPARING','SYNTHETIC')");
    }

    @Test void organizationIsHeadquartersForOwnedExamsOnly() {
        assertThatCode(()->policy.requireExam(org,1,EXAM_MANAGE)).doesNotThrowAnyException();
        denied(()->policy.requireExam(org,100,EXAM_MANAGE));
        policy.requirePeriod(org,1,PERIOD_CONTROL);
        policy.requireSession(org,1,DASHBOARD_READ);
        policy.requireSession(org,1,EVENT_READ);
        policy.requireSession(org,1,ACTION_WRITE);
        denied(()->policy.requirePeriod(org,100,PERIOD_CONTROL));
        denied(()->policy.requireSession(org,100,EVENT_READ));
    }
    @Test void hqCanAccessWholeAssignedExamButNotAnotherExamInSameOrganization() {
        policy.requireSession(hq,2,DASHBOARD_READ); policy.requirePeriod(hq,1,PERIOD_CONTROL);
        denied(()->policy.requireSession(hq,200,DASHBOARD_READ));
        denied(()->policy.requirePeriod(hq,100,PERIOD_CONTROL));
        denied(()->policy.requireRoom(hq,200,ROOM_READ));
    }
    @Test void hallwayAssignmentRevocationTakesEffectWithoutNewToken() {
        policy.requireSession(hall,2,EVENT_READ);
        jdbc.update("DELETE FROM operator_room WHERE operator_id=2 AND exam_room_id=2");
        denied(()->policy.requireSession(hall,2,EVENT_READ));
        denied(()->policy.requirePeriod(hall,1,PERIOD_CONTROL));
    }
    @Test void hallwayCanReadAssignedRoomDetailsButNotRoomListOrUnassignedRoom() {
        policy.requireRoom(hall,1,ROOM_READ);
        assertThat(policy.permissionsFor(hall)).contains("ROOM_READ").doesNotContain("ROOM_LIST");
        assertThat(Permission.valueOf("ROOM_LIST").allows(hall.role())).isFalse();
        denied(()->policy.requireRoom(hall,200,ROOM_READ));
    }
    @Test void proctorPreparationCannotBeAuthorizedWithoutTargetRoom() {
        denied(()->policy.requireExam(proctor,1,PREPARATION_WRITE));
        denied(()->policy.requirePeriod(proctor,1,PREPARATION_WRITE));
        policy.requireSession(proctor,1,PREPARATION_WRITE);
    }
    @Test void proctorPreparationIsRestrictedByRoleAndAssignedRoom() {
        policy.requireSession(proctor,1,PREPARATION_WRITE); policy.requireRoom(proctor,1,ROOM_READ);
        denied(()->policy.requireSession(proctor,2,PREPARATION_WRITE));
        policy.requireSession(proctor,1,EVENT_READ);
        // 배정 고사실 사건 확인(PROCTOR_ACK)은 기록할 수 있다. 확인 종류 제한은 EventActionService 가 한다
        policy.requireSession(proctor,1,ACTION_WRITE);
        denied(()->policy.requireSession(proctor,2,ACTION_WRITE));
        denied(()->policy.requireExam(proctor,1,EXAM_MANAGE));
    }
    @Test void proctorCannotPrepareRunningSession() {
        jdbc.update("UPDATE exam_room_session SET config_snapshot='{}',state='RUNNING' WHERE session_id=1");
        denied(()->policy.requireSession(proctor,1,PREPARATION_WRITE));
        denied(()->policy.requireRoom(proctor,1,PREPARATION_WRITE));
        denied(()->policy.requireExam(proctor,1,PREPARATION_WRITE));
        denied(()->policy.requirePeriod(proctor,1,PREPARATION_WRITE));
        // 시험 중에도 배정 고사실 모니터링(배치·사건 조회)과 사건 확인은 열려 있다
        policy.requireRoom(proctor,1,ROOM_READ); policy.requireSession(proctor,1,EVENT_READ); policy.requireSession(proctor,1,ACTION_WRITE);
    }
    @Test void proctorCannotBypassAggregateOrPeriodStateMismatch() {
        jdbc.update("UPDATE exam_period SET status='RUNNING' WHERE period_id=1");
        denied(()->policy.requireSession(proctor,1,PREPARATION_WRITE));
        jdbc.update("UPDATE exam_period SET status='PREPARING' WHERE period_id=1");
        jdbc.update("UPDATE exam SET status='RUNNING' WHERE exam_id=1");
        denied(()->policy.requireRoom(proctor,1,PREPARATION_WRITE));
    }
    @Test void guardReloadsRoleInsteadOfTrustingStalePrincipal() {
        jdbc.update("UPDATE exam_operator SET role='PROCTOR' WHERE operator_id=2");
        // 복도만 쓰는 기능. 저장된 주체(복도)가 아니라 DB의 현재 역할(감독관)로 판단해야 막힌다
        denied(()->policy.requireSession(hall,1,DASHBOARD_READ));
    }
    @Test void unknownAssignmentRestrictionIsNotTreatedAsUnrestricted() {
        jdbc.update("UPDATE operator_room SET validity_json='{\"periodIds\":[\"1\"]}' WHERE operator_id=2 AND exam_room_id=1");
        denied(()->policy.requireSession(hall,1,EVENT_READ));
    }
    @Test void inconsistentParentsAndAssigningInstitutionAreDenied() {
        jdbc.update("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind) VALUES (101,1,100,'PREPARING','SYNTHETIC')");
        denied(()->policy.requireSession(hq,101,EVENT_READ));
        jdbc.update("UPDATE operator_room SET assigned_by=100 WHERE operator_id=2 AND exam_room_id=1");
        denied(()->policy.requireSession(hall,1,EVENT_READ));
    }
    @Test void eventPermissionResolvesItsActualSessionScope() {
        jdbc.update("INSERT INTO detection_event(detection_event_id,session_id,source_event_id,revision,signal_key,severity,status,analysis_json,first_observed_at,last_observed_at) VALUES (1,1,'owned',1,'key','INFO','OPEN','{}',now(),now()),(100,100,'foreign',1,'key','INFO','OPEN','{}',now(),now())");
        policy.requireEvent(hq,1,EVENT_READ);
        denied(()->policy.requireEvent(hq,100,EVENT_READ));
    }
    private void denied(org.assertj.core.api.ThrowableAssert.ThrowingCallable action) {
        assertThatThrownBy(action).isInstanceOf(AccessDeniedException.class);
    }
}
