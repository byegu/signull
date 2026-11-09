package com.signull.service.auth;

import static com.signull.service.access.Permission.OPERATOR_MANAGE;

import com.signull.service.access.AccessPolicy;
import com.signull.service.common.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.time.Clock;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.temporal.ChronoUnit;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 시험 초대와 감독관 승인을 원자적으로 관리합니다.
 * <p>시험→담당자→등록→고사실 순으로 잠그며 코드 원문은 발급 응답에만 전달합니다.
 * 관리 버전과 JWT 자격 버전을 분리하여 승인·배정 변경은 현재 로그인에 즉시 반영합니다.
 */
@Service
public class ExamProctorService {
    static final String TOKEN_TYPE = "EXAM_PROCTOR";
    static final String TOKEN_VERSION_CLAIM = "examProctorCredentialVersion";
    private final JdbcClient jdbc;
    private final AccessPolicy access;
    private final AuthStore auth;
    private final AccessTokenIssuer issuer;
    private final ExamProctorProperties properties;
    private final Clock clock;
    private final SecureRandom random = new SecureRandom();

    ExamProctorService(JdbcClient jdbc, AccessPolicy access, AuthStore auth, AccessTokenIssuer issuer,
                       ExamProctorProperties properties, Clock clock) {
        this.jdbc=jdbc; this.access=access; this.auth=auth; this.issuer=issuer; this.properties=properties; this.clock=clock;
    }

    record InvitationIssued(String invitationCode, Instant issuedAt, Instant expiresAt, int maxRegistrations, long registrationCount) {
        @Override public String toString() { return "InvitationIssued[REDACTED]"; }
    }
    record InvitationStatus(boolean available, Instant issuedAt, Instant expiresAt, Instant revokedAt, int maxRegistrations, long registrationCount) { }
    record Registered(String operatorId, String name, String examId, String examName, String organizationName, String personalCode, Instant expiresAt) {
        @Override public String toString() { return "Registered[REDACTED]"; }
    }
    record Registration(String operatorId, String name, String status, List<String> roomIds, Instant createdAt, Instant expiresAt, int version) { }
    record PersonalCode(String operatorId, String personalCode, Instant expiresAt, int version) {
        @Override public String toString() { return "PersonalCode[REDACTED]"; }
    }
    record Login(String accessToken) { @Override public String toString() { return "Login[REDACTED]"; } }

    @Transactional
    InvitationIssued issueInvitation(SignullPrincipal subject, long examId) {
        Exam exam=ownedExam(subject,examId,true); requirePreparing(exam);
        String code=randomCode("I-",12); Instant issued=now(), expires=issued.plus(properties.invitationTtl());
        jdbc.sql("""
                INSERT INTO exam_invitation(exam_id,code_digest,issued_at,expires_at,issued_by) VALUES (:exam,:digest,:issued,:expires,:org)
                ON CONFLICT (exam_id) DO UPDATE SET code_digest=EXCLUDED.code_digest,issued_at=EXCLUDED.issued_at,
                expires_at=EXCLUDED.expires_at,issued_by=EXCLUDED.issued_by,revoked_at=NULL
                """).param("exam",examId).param("digest",digest(code)).param("issued",at(issued)).param("expires",at(expires)).param("org",exam.organization()).update();
        return new InvitationIssued(code,issued,expires,properties.maxRegistrations(),registrationCount(examId));
    }

    @Transactional(readOnly=true)
    InvitationStatus invitation(SignullPrincipal subject,long examId) {
        Exam exam=ownedExam(subject,examId,false); long count=registrationCount(examId);
        return jdbc.sql("SELECT issued_at,expires_at,revoked_at FROM exam_invitation WHERE exam_id=:exam").param("exam",examId)
                .query((r,n)->new InvitationStatus(r.getObject(3)==null && instant(r.getObject(2,OffsetDateTime.class)).isAfter(clock.instant())
                        && preparing(exam) && count<properties.maxRegistrations(),instant(r.getObject(1,OffsetDateTime.class)),
                        instant(r.getObject(2,OffsetDateTime.class)),instant(r.getObject(3,OffsetDateTime.class)),properties.maxRegistrations(),count))
                .optional().orElse(new InvitationStatus(false,null,null,null,properties.maxRegistrations(),count));
    }

    @Transactional
    void revokeInvitation(SignullPrincipal subject,long examId) {
        ownedExam(subject,examId,true);
        jdbc.sql("UPDATE exam_invitation SET revoked_at=COALESCE(revoked_at,:now) WHERE exam_id=:exam")
                .param("now",at(now())).param("exam",examId).update();
    }

    @Transactional
    Registered register(String invitationCode,String rawName) {
        String normalized=normalize(invitationCode,"I",24), name=rawName.strip();
        if(name.isEmpty()) throw ApiProblem.invalid();
        String hash=digest(normalized);
        long examId=jdbc.sql("SELECT exam_id FROM exam_invitation WHERE code_digest=:hash").param("hash",hash)
                .query(Long.class).optional().orElseThrow(ExamProctorService::invalidCredentials);
        Exam exam=exam(examId,true);
        boolean valid=jdbc.sql("SELECT expires_at>:now AND revoked_at IS NULL FROM exam_invitation WHERE exam_id=:exam AND code_digest=:hash")
                .param("now",at(clock.instant())).param("exam",examId).param("hash",hash).query(Boolean.class).optional().orElse(false);
        if(!valid || !preparing(exam)) throw invalidCredentials();
        if(registrationCount(examId)>=properties.maxRegistrations()) throw conflict("PROCTOR_REGISTRATION_LIMIT","시험의 감독관 등록 한도에 도달했습니다.");
        String code=randomCode("P-",16); Instant created=now(),expires=created.plus(properties.credentialTtl());
        long operator=jdbc.sql("INSERT INTO exam_operator(exam_id,name,role) VALUES (:exam,:name,'PROCTOR') RETURNING operator_id")
                .param("exam",examId).param("name",name).query(Long.class).single();
        jdbc.sql("""
                INSERT INTO exam_proctor_registration(operator_id,status,code_digest,credential_version,created_at,expires_at,updated_at)
                VALUES (:id,'PENDING',:hash,:version,:created,:expires,:created)
                """).param("id",operator).param("hash",digest(code)).param("version",UUID.randomUUID())
                .param("created",at(created)).param("expires",at(expires)).update();
        return new Registered(Long.toString(operator),name,Long.toString(examId),exam.name(),auth.organizationName(exam.organization()),code,expires);
    }

    @Transactional(readOnly=true)
    Login login(String name,String personalCode) {
        String normalized=normalize(personalCode,"P",32);
        var credential=jdbc.sql("""
                SELECT r.operator_id,r.credential_version,r.expires_at FROM exam_proctor_registration r
                JOIN exam_operator o ON o.operator_id=r.operator_id JOIN exam e ON e.exam_id=o.exam_id
                WHERE r.code_digest=:hash AND o.name=:name AND r.status IN ('PENDING','APPROVED')
                  AND r.expires_at>:now AND e.status<>'ENDED' AND o.role='PROCTOR'
                """).param("hash",digest(normalized)).param("name",name.strip()).param("now",at(clock.instant()))
                .query((r,n)->new Credential(r.getLong(1),r.getString(2),instant(r.getObject(3,OffsetDateTime.class))))
                .optional().orElseThrow(ExamProctorService::invalidCredentials);
        var principal=auth.resolve(SignullPrincipal.Type.OPERATOR,credential.operator());
        return new Login(issuer.issueExamProctor(principal,credential.expires(),credential.version()));
    }

    /** JWT의 자격 버전을 매 요청 현재 상태·만료와 함께 검사합니다. */
    boolean validVersion(long operator,String version) {
        if(version==null) return false;
        return jdbc.sql("""
                SELECT EXISTS(SELECT 1 FROM exam_proctor_registration r JOIN exam_operator o ON o.operator_id=r.operator_id
                JOIN exam e ON e.exam_id=o.exam_id WHERE r.operator_id=:id AND r.credential_version::text=:version
                AND r.status IN ('PENDING','APPROVED') AND r.expires_at>:now AND e.status<>'ENDED' AND o.role='PROCTOR')
                """).param("id",operator).param("version",version).param("now",at(clock.instant())).query(Boolean.class).single();
    }

    @Transactional(readOnly=true)
    CursorPage<Registration> registrations(SignullPrincipal subject,long examId,ListQuery query) {
        ownedExam(subject,examId,false);
        var ids=jdbc.sql("""
                SELECT r.operator_id FROM exam_proctor_registration r JOIN exam_operator o ON o.operator_id=r.operator_id
                WHERE o.exam_id=:exam AND r.operator_id>:after ORDER BY r.operator_id LIMIT :limit
                """).param("exam",examId).param("after",query.afterId()).param("limit",query.limit()+1).query(Long.class).list();
        return CursorPage.of(ids.stream().map(this::view).toList(),query,"registrations",Registration::operatorId);
    }

    @Transactional
    Registration approve(SignullPrincipal subject,long examId,long operator,List<String> roomIds,int expectedVersion) {
        Exam exam=ownedExam(subject,examId,true); requirePreparing(exam);
        Registration row=lockRegistration(examId,operator,expectedVersion);
        if(!row.status().equals("PENDING")) throw conflict("REGISTRATION_STATE_CONFLICT","승인 대기 중인 등록만 승인할 수 있습니다.");
        if(!row.expiresAt().isAfter(clock.instant())) throw conflict("REGISTRATION_EXPIRED","개인 코드를 먼저 재발급해 주세요.");
        var rooms=new TreeSet<Long>();
        for(String room:roomIds) if(!rooms.add(ListQuery.id(room))) throw ApiProblem.invalid();
        if(rooms.isEmpty()) throw ApiProblem.invalid();
        for(long room:rooms) {
            long owner=jdbc.sql("SELECT organization_id FROM exam_room WHERE exam_room_id=:id FOR UPDATE").param("id",room)
                    .query(Long.class).optional().orElseThrow(ExamProctorService::denied);
            if(owner!=exam.organization()) throw denied();
        }
        jdbc.sql("DELETE FROM operator_room WHERE operator_id=:id").param("id",operator).update();
        for(long room:rooms) jdbc.sql("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (:id,:room,:org)")
                .param("id",operator).param("room",room).param("org",exam.organization()).update();
        jdbc.sql("UPDATE exam_proctor_registration SET status='APPROVED',version=version+1,changed_by=:org,updated_at=:now WHERE operator_id=:id")
                .param("id",operator).param("org",exam.organization()).param("now",at(now())).update();
        return view(operator);
    }

    @Transactional
    Registration revoke(SignullPrincipal subject,long examId,long operator,int expectedVersion) {
        ownedExam(subject,examId,true); Registration row=lockRegistration(examId,operator,expectedVersion);
        if(row.status().equals("REVOKED")) throw conflict("REGISTRATION_STATE_CONFLICT","이미 해제된 등록입니다.");
        jdbc.sql("DELETE FROM operator_room WHERE operator_id=:id").param("id",operator).update();
        jdbc.sql("UPDATE exam_proctor_registration SET status='REVOKED',version=version+1,credential_version=:version,changed_by=:org,updated_at=:now WHERE operator_id=:id")
                .param("id",operator).param("version",UUID.randomUUID()).param("org",subject.organizationId()).param("now",at(now())).update();
        return view(operator);
    }

    @Transactional
    PersonalCode rotate(SignullPrincipal subject,long examId,long operator,int expectedVersion) {
        Exam exam=ownedExam(subject,examId,true); Registration row=lockRegistration(examId,operator,expectedVersion);
        if(row.status().equals("REVOKED") || exam.status().equals("ENDED")) throw conflict("REGISTRATION_STATE_CONFLICT","종료되거나 해제된 등록은 재발급할 수 없습니다.");
        String code=randomCode("P-",16); Instant expires=now().plus(properties.credentialTtl());
        jdbc.sql("UPDATE exam_proctor_registration SET code_digest=:hash,credential_version=:credential,expires_at=:expires,version=version+1,changed_by=:org,updated_at=:now WHERE operator_id=:id")
                .param("hash",digest(code)).param("credential",UUID.randomUUID()).param("expires",at(expires)).param("id",operator)
                .param("org",exam.organization()).param("now",at(now())).update();
        return new PersonalCode(Long.toString(operator),code,expires,row.version()+1);
    }

    private Registration lockRegistration(long exam,long operator,int expectedVersion) {
        if(expectedVersion<0) throw ApiProblem.invalid();
        jdbc.sql("SELECT operator_id FROM exam_operator WHERE operator_id=:id AND exam_id=:exam FOR UPDATE")
                .param("id",operator).param("exam",exam).query(Long.class).optional().orElseThrow(ExamProctorService::notFound);
        int version=jdbc.sql("SELECT version FROM exam_proctor_registration WHERE operator_id=:id FOR UPDATE")
                .param("id",operator).query(Integer.class).optional().orElseThrow(ExamProctorService::notFound);
        if(version!=expectedVersion) throw conflict("REGISTRATION_VERSION_CONFLICT","등록 상태가 변경되었습니다. 새로고침해 주세요.");
        return view(operator);
    }
    private Registration view(long operator) {
        var rooms=jdbc.sql("SELECT exam_room_id::text FROM operator_room WHERE operator_id=:id ORDER BY exam_room_id").param("id",operator).query(String.class).list();
        return jdbc.sql("SELECT o.name,r.status,r.created_at,r.expires_at,r.version FROM exam_proctor_registration r JOIN exam_operator o ON o.operator_id=r.operator_id WHERE r.operator_id=:id")
                .param("id",operator).query((r,n)->new Registration(Long.toString(operator),r.getString(1),r.getString(2),rooms,
                        instant(r.getObject(3,OffsetDateTime.class)),instant(r.getObject(4,OffsetDateTime.class)),r.getInt(5)))
                .optional().orElseThrow(ExamProctorService::notFound);
    }
    private Exam ownedExam(SignullPrincipal subject,long examId,boolean lock) {
        access.requireOrganization(subject,OPERATOR_MANAGE);
        Exam exam=exam(examId,lock);
        if(exam.organization()!=subject.organizationId()) throw denied();
        return exam;
    }
    private Exam exam(long id,boolean lock) {
        return jdbc.sql("SELECT exam_id,organization_id,name,status FROM exam WHERE exam_id=:id"+(lock?" FOR NO KEY UPDATE":""))
                .param("id",id).query((r,n)->new Exam(r.getLong(1),r.getLong(2),r.getString(3),r.getString(4))).optional().orElseThrow(ExamProctorService::notFound);
    }
    private boolean preparing(Exam exam) {
        if(!Set.of("PREPARING","READY").contains(exam.status())) return false;
        return jdbc.sql("""
                SELECT NOT EXISTS(SELECT 1 FROM exam_period WHERE exam_id=:exam AND status IN ('STARTING','RUNNING','STOPPING'))
                AND NOT EXISTS(SELECT 1 FROM exam_room_session s JOIN exam_period p ON p.period_id=s.period_id
                WHERE p.exam_id=:exam AND s.state IN ('STARTING','RUNNING','STOPPING'))
                """).param("exam",exam.id()).query(Boolean.class).single();
    }
    private void requirePreparing(Exam exam) { if(!preparing(exam)) throw conflict("EXAM_ONBOARDING_CLOSED","준비 중인 시험에서만 초대와 승인이 가능합니다."); }
    private long registrationCount(long exam) {
        return jdbc.sql("SELECT count(*) FROM exam_proctor_registration r JOIN exam_operator o ON o.operator_id=r.operator_id WHERE o.exam_id=:exam")
                .param("exam",exam).query(Long.class).single();
    }
    private String randomCode(String prefix,int length) { byte[] bytes=new byte[length];random.nextBytes(bytes);return prefix+HexFormat.of().withUpperCase().formatHex(bytes); }
    private static String normalize(String value,String prefix,int length) {
        String code=value.strip().replace("-","").toUpperCase(Locale.ROOT);
        if(!code.matches(prefix+"[0-9A-F]{"+length+"}")) throw ApiProblem.invalid();
        return code;
    }
    private static String digest(String code) {
        try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(code.replace("-","").getBytes(StandardCharsets.UTF_8))); }
        catch(NoSuchAlgorithmException e) { throw new IllegalStateException("SHA-256 unavailable",e); }
    }
    private Instant now() { return clock.instant().truncatedTo(ChronoUnit.SECONDS); }
    private static OffsetDateTime at(Instant value) { return value.atOffset(java.time.ZoneOffset.UTC); }
    private static Instant instant(OffsetDateTime value) { return value==null?null:value.toInstant(); }
    private static ApiProblem conflict(String code,String message) { return new ApiProblem(HttpStatus.CONFLICT,code,message,Map.of()); }
    private static ApiProblem notFound() { return new ApiProblem(HttpStatus.NOT_FOUND,"RESOURCE_NOT_FOUND","요청한 등록 또는 시험을 찾을 수 없습니다.",Map.of()); }
    private static AccessDeniedException denied() { return new AccessDeniedException("Resource access denied"); }
    private static BadCredentialsException invalidCredentials() { return new BadCredentialsException("Invalid proctor credentials"); }
    private record Exam(long id,long organization,String name,String status) { }
    private record Credential(long operator,String version,Instant expires) { @Override public String toString() { return "Credential[REDACTED]"; } }
}
