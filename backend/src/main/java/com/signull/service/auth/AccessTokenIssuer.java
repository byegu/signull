package com.signull.service.auth;

import java.time.Clock;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.JwsHeader;
import org.springframework.security.oauth2.jwt.JwtClaimsSet;
import org.springframework.security.oauth2.jwt.JwtEncoder;
import org.springframework.security.oauth2.jwt.JwtEncoderParameters;
import org.springframework.stereotype.Component;

/** 기관과 개발용 감독관이 동일한 JWT 서명·수명 설정을 사용하도록 발급을 담당합니다. */
@Component
class AccessTokenIssuer {
    private final JwtEncoder encoder;
    private final AuthProperties properties;
    private final Clock clock;

    AccessTokenIssuer(JwtEncoder encoder, AuthProperties properties, Clock clock) {
        this.encoder = encoder;
        this.properties = properties;
        this.clock = clock;
    }

    String issue(SignullPrincipal principal, Instant deadline, String devCredentialVersion) {
        return issue(principal,deadline,devCredentialVersion==null?principal.type().name():DevProctorAuth.TOKEN_TYPE,
                DevProctorAuth.TOKEN_VERSION_CLAIM,devCredentialVersion);
    }

    String issueExamProctor(SignullPrincipal principal,Instant deadline,String version) {
        return issue(principal,deadline,ExamProctorService.TOKEN_TYPE,ExamProctorService.TOKEN_VERSION_CLAIM,version);
    }

    private String issue(SignullPrincipal principal,Instant deadline,String tokenType,String versionClaim,String version) {
        var now = clock.instant();
        if (deadline != null && !deadline.isAfter(now)) {
            throw new BadCredentialsException("Expired login credentials");
        }
        var expiresAt = now.plus(properties.jwt().accessTokenTtl());
        if (deadline != null && deadline.isBefore(expiresAt)) {
            expiresAt = deadline;
        }
        var claims = JwtClaimsSet.builder()
                .issuer(properties.jwt().issuer()).audience(List.of(properties.jwt().audience()))
                .subject(Long.toString(principal.subjectId())).issuedAt(now).notBefore(now)
                .expiresAt(expiresAt).id(UUID.randomUUID().toString())
                .claim("principalType", tokenType);
        if (version != null) {
            claims.claim(versionClaim, version);
        }
        return encoder.encode(JwtEncoderParameters.from(
                JwsHeader.with(MacAlgorithm.HS256).build(), claims.build())).getTokenValue();
    }
}
