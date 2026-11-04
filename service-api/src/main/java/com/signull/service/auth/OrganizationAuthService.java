package com.signull.service.auth;

import java.nio.charset.StandardCharsets;
import java.time.Clock;
import java.util.List;
import java.util.UUID;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.http.HttpStatus;

/** 기관 비밀번호를 확인하고 ORG 토큰만 발급합니다. 담당자 자격 발급 경로는 제공하지 않습니다. */
@Service
public class OrganizationAuthService {
    private static final String DUMMY_HASH = "$2a$10$K/7JSns/jZpRYfhYwl8LDevOoODvQqgQe1/W13VxzgMEIZXytTL4q";
    private final AuthStore store;
    private final JwtEncoder encoder;
    private final AuthProperties properties;
    private final Clock clock;
    private final BCryptPasswordEncoder passwords = new BCryptPasswordEncoder();
    OrganizationAuthService(AuthStore store, JwtEncoder encoder, AuthProperties properties, Clock clock) {
        this.store=store; this.encoder=encoder; this.properties=properties; this.clock=clock;
    }
    record LoginResult(String accessToken, OrganizationIdentity principal) {
        @Override public String toString() { return "LoginResult[accessToken=REDACTED, principal="+principal+"]"; }
    }
    record OrganizationIdentity(SignullPrincipal.Type type, String organizationId) { }

    LoginResult login(String loginId, String password) {
        if (password.getBytes(StandardCharsets.UTF_8).length > 72)
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        var account = store.credentials(loginId);
        boolean matches = passwords.matches(password,account.map(AuthStore.Credentials::passwordHash).orElse(DUMMY_HASH));
        if (!matches || account.isEmpty()) throw new BadCredentialsException("Invalid login credentials");
        var principal = store.resolve(SignullPrincipal.Type.ORG,account.get().id());
        var now = clock.instant();
        var claims = JwtClaimsSet.builder().issuer(properties.jwt().issuer()).audience(List.of(properties.jwt().audience()))
                .subject(Long.toString(principal.subjectId())).issuedAt(now).notBefore(now)
                .expiresAt(now.plus(properties.jwt().accessTokenTtl())).id(UUID.randomUUID().toString())
                .claim("principalType",SignullPrincipal.Type.ORG.name()).build();
        String token = encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();
        return new LoginResult(token,new OrganizationIdentity(SignullPrincipal.Type.ORG,Long.toString(principal.organizationId())));
    }
}
