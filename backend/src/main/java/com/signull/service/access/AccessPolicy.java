package com.signull.service.access;

import com.signull.service.auth.AuthStore;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.auth.SignullPrincipal.Role;
import com.signull.service.auth.SignullPrincipal.Type;
import java.util.List;
import java.util.Set;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;

/**
 * 역할과 실제 DB 소유권·시험·배정을 함께 검사하는 업무 권한 경계입니다.
 * <p>각 업무 Service는 변경 트랜잭션 안에서 이 가드를 호출해야 합니다.
 * 이 컴포넌트가 업무 상태 전이·동시 변경 잠금까지 대신하지는 않습니다.
 */
@Service
public class AccessPolicy {
    /** 감독관이 시험 중에도 배정 고사실을 모니터링하고 사건을 확인(PROCTOR_ACK)하려고 쓰는 기능. 준비 쓰기는 시험 중에 계속 막힙니다. */
    static final Set<Permission> PROCTOR_LIVE=Set.of(Permission.EXAM_READ,Permission.ROOM_READ,Permission.EVENT_READ,Permission.ACTION_WRITE);
    private final JdbcClient jdbc;
    private final AuthStore store;
    /** 시연 모드(signull.demo.open, 기본 꺼짐. 서버 .env 의 SIGNULL_DEMO_OPEN=true). 켜면 시험 진행 중에도 감독관 준비 쓰기(배치·센서·기준선)를 막지 않습니다. 운영에서는 켜지 않습니다(S15P31B104-221). */
    @Value("${signull.demo.open:false}") boolean demoOpen;
    AccessPolicy(JdbcClient jdbc, AuthStore store) { this.jdbc=jdbc; this.store=store; }

    /** 기관 관리 기능에 기관 주체만 허용합니다.
     * @param subject 인증 주체
     * @param permission 필요한 기능
     */
    public void requireOrganization(SignullPrincipal subject, Permission permission) {
        var p=current(subject,permission);
        if (p.type()!=Type.ORG) throw denied();
    }

    /** 기관 소유권과 담당 시험을 검사합니다. 감독관 준비 쓰기는 대상 고사실/세션 가드가 필요합니다.
     * @param subject 인증 주체
     * @param examId 대상 시험
     * @param permission 필요한 기능
     */
    public void requireExam(SignullPrincipal subject,long examId,Permission permission) {
        var p=current(subject,permission);
        if (p.role()==Role.PROCTOR && permission==Permission.PREPARATION_WRITE) throw denied();
        long owner=jdbc.sql("SELECT organization_id FROM exam WHERE exam_id=:id").param("id",examId)
                .query(Long.class).optional().orElseThrow(AccessPolicy::denied);
        if (owner!=p.organizationId() || (p.type()==Type.OPERATOR && p.examId()!=examId)) throw denied();
    }

    /** 교시의 실제 시험을 따라 권한을 검사합니다.
     * @param subject 인증 주체
     * @param periodId 대상 교시
     * @param permission 필요한 기능
     */
    public void requirePeriod(SignullPrincipal subject,long periodId,Permission permission) {
        long exam=jdbc.sql("SELECT exam_id FROM exam_period WHERE period_id=:id").param("id",periodId)
                .query(Long.class).optional().orElseThrow(AccessPolicy::denied);
        requireExam(subject,exam,permission);
    }

    /** 고사실 소유권과 시험 참여/현재 배정을 검사합니다.
     * @param subject 인증 주체
     * @param roomId 대상 고사실
     * @param permission 필요한 기능
     */
    public void requireRoom(SignullPrincipal subject,long roomId,Permission permission) {
        var p=current(subject,permission);
        long owner=jdbc.sql("SELECT organization_id FROM exam_room WHERE exam_room_id=:id").param("id",roomId)
                .query(Long.class).optional().orElseThrow(AccessPolicy::denied);
        if (owner!=p.organizationId()) throw denied();
        if (p.type()==Type.ORG) return;
        if (p.role()==Role.HQ) {
            boolean member=jdbc.sql("""
                    SELECT EXISTS(SELECT 1 FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id
                    WHERE s.exam_room_id=:room AND ep.exam_id=:exam) OR
                    EXISTS(SELECT 1 FROM operator_room a JOIN exam_operator o ON o.operator_id=a.operator_id
                    WHERE a.exam_room_id=:room AND o.exam_id=:exam AND a.assigned_by=:org)
                    """).param("room",roomId).param("exam",p.examId()).param("org",p.organizationId()).query(Boolean.class).single();
            if (!member) throw denied();
        } else if (!assigned(p,roomId)) throw denied();
        if (p.role()==Role.PROCTOR && !PROCTOR_LIVE.contains(permission) && !preparationOpen(p.examId())) throw denied();
    }

    /** 세션의 시험·교시·고사실과 감독관 준비 상태를 함께 검사합니다.
     * @param subject 인증 주체
     * @param sessionId 대상 세션
     * @param permission 필요한 기능
     */
    public void requireSession(SignullPrincipal subject,long sessionId,Permission permission) {
        var p=current(subject,permission);
        var s=jdbc.sql("""
                SELECT ep.exam_id,r.exam_room_id,r.organization_id AS room_org,e.organization_id AS exam_org,
                s.state,ep.status AS period_state
                FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id
                JOIN exam e ON e.exam_id=ep.exam_id JOIN exam_room r ON r.exam_room_id=s.exam_room_id WHERE s.session_id=:id
                """).param("id",sessionId).query((rs,n)->new SessionScope(rs.getLong("exam_id"),rs.getLong("exam_room_id"),
                        rs.getLong("room_org"),rs.getLong("exam_org"),rs.getString("state"),rs.getString("period_state")))
                .optional().orElseThrow(AccessPolicy::denied);
        if (s.roomOrg()!=p.organizationId() || s.examOrg()!=p.organizationId()) throw denied();
        if (p.type()==Type.ORG) return;
        if (s.examId()!=p.examId()) throw denied();
        if (p.role()!=Role.HQ && !assigned(p,s.roomId())) throw denied();
        if (p.role()==Role.PROCTOR && !PROCTOR_LIVE.contains(permission) && !demoOpen
                && (!readyState(s.state()) || !readyState(s.periodState()) || !preparationOpen(p.examId()))) throw denied();
    }

    /** 사건이 실제 속한 세션으로 범위를 확인합니다.
     * @param subject 인증 주체
     * @param eventId 대상 사건
     * @param permission 필요한 기능
     */
    public void requireEvent(SignullPrincipal subject,long eventId,Permission permission) {
        long session=jdbc.sql("SELECT session_id FROM detection_event WHERE detection_event_id=:id").param("id",eventId)
                .query(Long.class).optional().orElseThrow(AccessPolicy::denied);
        requireSession(subject,session,permission);
    }

    /** 현재 상태에서 가능한 기능을 반환합니다. 각 자원의 범위 검사를 생략할 수는 없습니다.
     * @param subject 인증 주체
     * @return 현재 기능 코드 목록
     */
    public List<String> permissionsFor(SignullPrincipal subject) {
        var p=store.resolve(subject.type(),subject.subjectId());
        return Permission.namesFor(p.role()).stream().filter(name -> p.role()!=Role.PROCTOR || preparationOpen(p.examId())
                || PROCTOR_LIVE.contains(Permission.valueOf(name))).toList();
    }
    /** 목록 조회용 최신 주체와 기능 권한을 확인합니다. 반환값만으로 자원 접근은 허용되지 않습니다.
     * @param subject 인증 주체
     * @param permission 조회 기능
     * @return DB에서 다시 읽은 주체. SQL에는 기관·시험·현재 배정 범위를 추가해야 함
     */
    public SignullPrincipal requireCapability(SignullPrincipal subject,Permission permission) {
        return current(subject,permission);
    }
    private SignullPrincipal current(SignullPrincipal subject,Permission permission) {
        if (subject==null || permission==null) throw denied();
        var p=store.resolve(subject.type(),subject.subjectId());
        if (!permission.allows(p.role())) throw denied();
        if (p.role()==Role.PROCTOR && !PROCTOR_LIVE.contains(permission) && !preparationOpen(p.examId())) throw denied();
        return p;
    }
    private boolean assigned(SignullPrincipal p,long room) {
        return jdbc.sql("""
                SELECT a.validity_json='{}'::jsonb AND a.assigned_by=:org AND r.organization_id=:org
                FROM operator_room a JOIN exam_room r ON r.exam_room_id=a.exam_room_id
                WHERE a.operator_id=:operator AND a.exam_room_id=:room
                """).param("org",p.organizationId()).param("operator",p.subjectId()).param("room",room)
                .query(Boolean.class).optional().orElse(false);
    }
    private boolean preparationOpen(long exam) {
        if (demoOpen) return true;
        return jdbc.sql("""
                SELECT e.status IN ('PREPARING','READY') AND
                NOT EXISTS(SELECT 1 FROM exam_period ep WHERE ep.exam_id=e.exam_id AND ep.status IN ('STARTING','RUNNING','STOPPING')) AND
                NOT EXISTS(SELECT 1 FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id
                WHERE ep.exam_id=e.exam_id AND s.state IN ('STARTING','RUNNING','STOPPING'))
                FROM exam e WHERE e.exam_id=:exam
                """).param("exam",exam).query(Boolean.class).optional().orElse(false);
    }
    private static boolean readyState(String state) { return state.equals("PREPARING") || state.equals("READY"); }
    private static AccessDeniedException denied() { return new AccessDeniedException("Resource access denied"); }
    private record SessionScope(long examId,long roomId,long roomOrg,long examOrg,String state,String periodState) { }
}
