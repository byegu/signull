package com.signull.service.auth;

import com.signull.service.common.ApiProblem;
import java.security.SecureRandom;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.HexFormat;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.regex.Pattern;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 전용 시험의 임시 자격만 확인합니다. 배정과 업무 권한은 기존 DB 가드가 검사합니다. */
@Service
@ConditionalOnProperty(name = "signull.dev-proctor.enabled", havingValue = "true")
class DevProctorAuth {
    static final String TOKEN_TYPE = "DEV_PROCTOR";
    static final String TOKEN_VERSION_CLAIM = "devProctorCredentialVersion";
    private static final String FIXTURE_SCOPE = """
            FROM exam_operator o
            JOIN exam e ON e.exam_id = o.exam_id
            JOIN organization g ON g.organization_id = e.organization_id
            WHERE g.login_id = 'signull-proctor-test'
              AND e.name = '감독관 API 연동 시험'
              AND o.role = 'PROCTOR' AND o.access_policy_json = '{}'::jsonb
              AND o.credential_hash LIKE 'dev-proctor:%'
            """;
    private static final Pattern CREDENTIAL = Pattern.compile(
            "dev-proctor:([0-9]{1,12}):([a-f0-9-]{36}):(\\$2[aby]\\$10\\$[A-Za-z0-9./]{53})");
    private static final String DUMMY_HASH = "$2a$10$K/7JSns/jZpRYfhYwl8LDevOoODvQqgQe1/W13VxzgMEIZXytTL4q";
    /** provision SQL과 같은 잠금. 가입과 일괄 재발급이 같은 이름을 동시에 만들지 않게 합니다. */
    private static final long PROVISION_LOCK = 315104145L;
    /** 개발 서버에 열린 가입이라 테스트 시험의 감독관 수를 묶어 둡니다 (provision 12명 포함). */
    static final int SIGNUP_LIMIT = 100;
    private static final Duration CODE_TTL = Duration.ofDays(7);
    private final SecureRandom random = new SecureRandom();
    private final BCryptPasswordEncoder passwords = new BCryptPasswordEncoder();
    private final JdbcClient jdbc;
    private final AuthStore store;
    private final AccessTokenIssuer issuer;
    private final Clock clock;

    DevProctorAuth(JdbcClient jdbc, AuthStore store, AccessTokenIssuer issuer, Clock clock) {
        this.jdbc = jdbc;
        this.store = store;
        this.issuer = issuer;
        this.clock = clock;
    }

    String login(String name, String accessCode) {
        var rows = jdbc.sql("SELECT o.operator_id, o.credential_hash " + FIXTURE_SCOPE + " AND o.name = :name LIMIT 2")
                .param("name", name.strip())
                .query((rs, n) -> credential(rs.getLong(1), rs.getString(2))).list();
        var candidate = rows.size() == 1 ? rows.getFirst() : Optional.<Credential>empty();
        String code = accessCode.replace("-", "").replace(" ", "").toUpperCase(Locale.ROOT);
        boolean matches = passwords.matches(code, candidate.map(Credential::hash).orElse(DUMMY_HASH));
        if (!matches || candidate.isEmpty()) {
            throw invalidCredentials();
        }
        var credential = candidate.orElseThrow();
        var principal = store.resolve(SignullPrincipal.Type.OPERATOR, credential.id());
        if (principal.role() != SignullPrincipal.Role.PROCTOR || store.scope(principal).roomIds().isEmpty()) {
            throw invalidCredentials();
        }
        return issuer.issue(principal, credential.expiresAt(), credential.version());
    }

    /**
     * 개발자용 임시 가입입니다. provision SQL이 만든 테스트 시험에 감독관 한 명을 만들어 A/B실 중 하나에 배정하고 코드를 한 번만 돌려줍니다.
     * 저장 형식(BCrypt 해시·7일 만료·발급 버전)이 provision과 같아 {@link #login}이 그대로 받습니다.
     *
     * @param name 감독관 이름. 로그인이 이름으로 한 명을 찾으므로 테스트 시험 안에서 겹치면 409입니다
     * @param room "A" 또는 "B"
     * @return 발급한 이름·코드·고사실·만료 시각
     */
    @Transactional
    Issued signup(String name, String room) {
        jdbc.sql("SELECT pg_advisory_xact_lock(:lock)").param("lock", PROVISION_LOCK).query().listOfRows();
        String roomName = "B".equals(room) ? "연동 테스트 B실" : "연동 테스트 A실";
        var fixture = jdbc.sql("""
                SELECT e.exam_id, g.organization_id, r.exam_room_id FROM organization g
                JOIN exam e ON e.organization_id = g.organization_id AND e.name = '감독관 API 연동 시험'
                JOIN exam_room r ON r.organization_id = g.organization_id AND r.name = :room
                WHERE g.login_id = 'signull-proctor-test'
                """).param("room", roomName).query((rs, n) -> new long[] {rs.getLong(1), rs.getLong(2), rs.getLong(3)})
                .optional().orElseThrow(() -> new ApiProblem(HttpStatus.CONFLICT, "DEV_PROCTOR_NOT_PROVISIONED",
                        "테스트 시험이 없습니다. infra/provision-dev-proctors.sql을 먼저 실행해 주세요.", Map.of()));
        String trimmed = name.strip();
        var counts = jdbc.sql("SELECT count(*), count(*) FILTER (WHERE name = :name) FROM exam_operator WHERE exam_id = :exam")
                .param("name", trimmed).param("exam", fixture[0])
                .query((rs, n) -> new long[] {rs.getLong(1), rs.getLong(2)}).single();
        if (counts[1] > 0) {
            throw new ApiProblem(HttpStatus.CONFLICT, "DEV_PROCTOR_NAME_TAKEN", "이미 있는 이름입니다. 다른 이름을 써 주세요.", Map.of());
        }
        if (counts[0] >= SIGNUP_LIMIT) {
            throw new ApiProblem(HttpStatus.CONFLICT, "DEV_PROCTOR_LIMIT", "테스트 감독관이 너무 많습니다. provision SQL로 정리해 주세요.", Map.of());
        }
        byte[] bytes = new byte[4];
        random.nextBytes(bytes);
        String code = HexFormat.of().withUpperCase().formatHex(bytes);
        Instant expiresAt = clock.instant().plus(CODE_TTL).truncatedTo(ChronoUnit.SECONDS);
        String hash = "dev-proctor:" + expiresAt.getEpochSecond() + ":" + UUID.randomUUID() + ":" + passwords.encode(code);
        long operatorId = jdbc.sql("INSERT INTO exam_operator(exam_id, name, role, credential_hash) VALUES (:exam, :name, 'PROCTOR', :hash) RETURNING operator_id")
                .param("exam", fixture[0]).param("name", trimmed).param("hash", hash).query(Long.class).single();
        jdbc.sql("INSERT INTO operator_room(operator_id, exam_room_id, assigned_by) VALUES (:op, :room, :org)")
                .param("op", operatorId).param("room", fixture[2]).param("org", fixture[1]).update();
        return new Issued(trimmed, code.substring(0, 4) + "-" + code.substring(4), Long.toString(fixture[2]), expiresAt);
    }

    /** 가입 응답입니다. 코드는 이때 한 번만 보여 줍니다. */
    record Issued(String name, String accessCode, String roomId, Instant expiresAt) {
        @Override public String toString() { return "Issued[REDACTED]"; }
    }

    boolean validVersion(long operatorId, String version) {
        return jdbc.sql("SELECT o.credential_hash " + FIXTURE_SCOPE + " AND o.operator_id = :id")
                .param("id", operatorId).query(String.class).optional()
                .flatMap(value -> credential(operatorId, value))
                .filter(credential -> credential.expiresAt().isAfter(clock.instant()) && credential.version().equals(version))
                .isPresent();
    }

    private static Optional<Credential> credential(long id, String stored) {
        var matcher = CREDENTIAL.matcher(stored);
        if (!matcher.matches()) {
            return Optional.empty();
        }
        return Optional.of(new Credential(id, Instant.ofEpochSecond(Long.parseLong(matcher.group(1))),
                matcher.group(2), matcher.group(3)));
    }

    private static BadCredentialsException invalidCredentials() {
        return new BadCredentialsException("Invalid test proctor credentials");
    }

    private record Credential(long id, Instant expiresAt, String version, String hash) {
        @Override public String toString() { return "Credential[REDACTED]"; }
    }
}
