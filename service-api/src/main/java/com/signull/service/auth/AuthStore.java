package com.signull.service.auth;

import java.util.List;
import java.util.Optional;
import java.time.Clock;
import java.time.Instant;
import java.time.OffsetDateTime;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Repository;

/** 인증·범위의 현재 값을 읽는 전용 조회 저장소입니다. 원시 비밀번호·토큰은 저장하지 않습니다. */
@Repository
public class AuthStore {
    private final JdbcClient jdbc;
    private final Clock clock;
    AuthStore(JdbcClient jdbc,Clock clock) { this.jdbc = jdbc;this.clock=clock; }

    record Credentials(long id, String passwordHash) {
        @Override public String toString() { return "Credentials[id=" + id + ", passwordHash=REDACTED]"; }
    }
    Optional<Credentials> credentials(String loginId) {
        return jdbc.sql("SELECT organization_id,password_hash FROM organization WHERE login_id=:loginId")
                .param("loginId", loginId).query((rs,n) -> new Credentials(rs.getLong(1),rs.getString(2))).optional();
    }

    /** 검증된 인증 주체의 소속기관 표시명을 조회합니다. 요청 파라미터로 기관을 선택하지 않습니다.
     * @param organizationId 현재 DB에서 확인한 소속기관 ID
     * @return 소속기관의 현재 이름
     */
    String organizationName(long organizationId) {
        return jdbc.sql("SELECT name FROM organization WHERE organization_id=:id").param("id", organizationId)
                .query(String.class).optional().orElseThrow(AuthStore::invalidIdentity);
    }

    /** DB의 최신 역할·소속으로 주체를 다시 구성합니다.
     * @param type 서명 검증을 마친 주체 구분
     * @param id 주체 ID
     * @return 현재 DB의 인증 주체
     */
    public SignullPrincipal resolve(SignullPrincipal.Type type, long id) {
        if (id <= 0) throw invalidIdentity();
        if (type == SignullPrincipal.Type.ORG) {
            return jdbc.sql("SELECT organization_id,name FROM organization WHERE organization_id=:id").param("id",id)
                    .query((rs,n) -> new SignullPrincipal(type,id,rs.getLong(1),null,SignullPrincipal.Role.ORG,rs.getString(2)))
                    .optional().orElseThrow(AuthStore::invalidIdentity);
        }
        return jdbc.sql("""
                SELECT o.operator_id,e.organization_id,o.exam_id,o.role,o.name,o.access_policy_json='{}'::jsonb AS known_policy,
                r.status AS enrollment_status,r.expires_at,e.status AS exam_status
                FROM exam_operator o JOIN exam e ON e.exam_id=o.exam_id JOIN organization g ON g.organization_id=e.organization_id
                LEFT JOIN exam_proctor_registration r ON r.operator_id=o.operator_id
                WHERE o.operator_id=:id
                """).param("id",id).query((rs,n) -> {
                    if (!rs.getBoolean("known_policy")) throw invalidIdentity();
                    String enrollment=rs.getString("enrollment_status");
                    if(enrollment!=null && (enrollment.equals("REVOKED") || rs.getString("exam_status").equals("ENDED")
                            || !rs.getObject("expires_at",OffsetDateTime.class).toInstant().isAfter(clock.instant())
                            || !rs.getString("role").equals("PROCTOR"))) throw invalidIdentity();
                    return new SignullPrincipal(type,id,rs.getLong("organization_id"),rs.getLong("exam_id"),
                            "PENDING".equals(enrollment)?SignullPrincipal.Role.PENDING_PROCTOR:SignullPrincipal.Role.valueOf(rs.getString("role")),rs.getString("name"));
                }).optional().orElseThrow(AuthStore::invalidIdentity);
    }

    /** 현재 DB 배정 범위입니다. 기관의 빈 배열은 기관 전체 접근을 뜻하는 허용 목록이 아닙니다.
     * @param roomIds 현재 접근 범위 고사실
     * @param periodIds 담당 시험 교시
     */
    public record Scope(List<String> roomIds, List<String> periodIds) { }
    /** 미정 제한을 거부하며 담당자의 실제 배정을 조회합니다.
     * @param p resolve 또는 AccessPolicy로 갱신한 주체
     * @return 현재 배정. 목록 SQL의 추가 필터에만 사용
     */
    public Scope scope(SignullPrincipal p) {
        if (p.type() == SignullPrincipal.Type.ORG || p.role()==SignullPrincipal.Role.PENDING_PROCTOR) return new Scope(List.of(),List.of());
        if (p.role() != SignullPrincipal.Role.HQ) {
            boolean unresolved = jdbc.sql("""
                    SELECT EXISTS(SELECT 1 FROM operator_room a JOIN exam_room r ON r.exam_room_id=a.exam_room_id
                    WHERE a.operator_id=:id AND (a.validity_json<>'{}'::jsonb OR r.organization_id<>:org OR a.assigned_by<>:org))
                    """).param("id",p.subjectId()).param("org",p.organizationId()).query(Boolean.class).single();
            if (unresolved) throw new AccessDeniedException("Unresolved or inconsistent assignment policy");
        }
        List<String> rooms = p.role() == SignullPrincipal.Role.HQ
                ? jdbc.sql("""
                    SELECT DISTINCT r.exam_room_id FROM exam_room r WHERE r.organization_id=:org AND
                    (EXISTS(SELECT 1 FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id WHERE s.exam_room_id=r.exam_room_id AND ep.exam_id=:exam)
                    OR EXISTS(SELECT 1 FROM operator_room a JOIN exam_operator o ON o.operator_id=a.operator_id WHERE a.exam_room_id=r.exam_room_id AND o.exam_id=:exam AND a.assigned_by=:org))
                    ORDER BY r.exam_room_id
                    """).param("org",p.organizationId()).param("exam",p.examId()).query(String.class).list()
                : jdbc.sql("SELECT exam_room_id FROM operator_room WHERE operator_id=:id ORDER BY exam_room_id")
                    .param("id",p.subjectId()).query(String.class).list();
        var periods = jdbc.sql("SELECT period_id FROM exam_period WHERE exam_id=:exam ORDER BY period_no")
                .param("exam",p.examId()).query(String.class).list();
        return new Scope(rooms,periods);
    }
    boolean managedRegistration(long operator) {
        return jdbc.sql("SELECT EXISTS(SELECT 1 FROM exam_proctor_registration WHERE operator_id=:id)").param("id",operator).query(Boolean.class).single();
    }
    record Enrollment(String examName,String status,Instant expiresAt) { }
    Enrollment enrollment(SignullPrincipal p) {
        if(p.type()==SignullPrincipal.Type.ORG) return new Enrollment(null,null,null);
        return jdbc.sql("SELECT e.name,r.status,r.expires_at FROM exam_operator o JOIN exam e ON e.exam_id=o.exam_id LEFT JOIN exam_proctor_registration r ON r.operator_id=o.operator_id WHERE o.operator_id=:id")
                .param("id",p.subjectId()).query((r,n)->new Enrollment(r.getString(1),r.getString(2),r.getObject(3)==null?null:r.getObject(3,OffsetDateTime.class).toInstant())).single();
    }
    private static BadCredentialsException invalidIdentity() { return new BadCredentialsException("Invalid authenticated identity"); }
}
