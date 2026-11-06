package com.signull.service.auth;

import java.time.Clock;
import java.time.Instant;
import java.util.Locale;
import java.util.Optional;
import java.util.regex.Pattern;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Service;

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
