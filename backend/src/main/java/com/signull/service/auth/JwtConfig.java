package com.signull.service.auth;

import com.nimbusds.jose.jwk.source.ImmutableSecret;
import java.security.SecureRandom;
import java.time.Clock;
import java.time.Duration;
import java.util.Base64;
import java.util.List;
import javax.crypto.SecretKey;
import javax.crypto.spec.SecretKeySpec;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.convert.converter.Converter;
import org.springframework.core.env.Environment;
import org.springframework.core.env.Profiles;
import org.springframework.security.authentication.AbstractAuthenticationToken;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.oauth2.core.*;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.*;

/** Spring Security의 서명·발급자·대상·시각 검증과 DB 기반 주체 변환을 구성합니다. */
@Configuration
@EnableConfigurationProperties({AuthProperties.class,ExamProctorProperties.class})
public class JwtConfig {
    @Bean Clock authClock() { return Clock.systemUTC(); }

    @Bean
    SecretKey jwtSigningKey(AuthProperties properties, Environment environment) {
        var config = properties.jwt();
        if (config.accessTokenTtl().toSeconds() < 1 || properties.login().window().toSeconds() < 1)
            throw new IllegalStateException("Auth durations must be at least one second");
        byte[] key;
        if (config.secretBase64() == null || config.secretBase64().isBlank()) {
            if (!environment.acceptsProfiles(Profiles.of("dev")))
                throw new IllegalStateException("AUTH_JWT_SECRET_BASE64 is required outside dev");
            key = new byte[32]; new SecureRandom().nextBytes(key);
        } else {
            try { key = Base64.getDecoder().decode(config.secretBase64()); }
            catch (IllegalArgumentException error) { throw new IllegalStateException("JWT key must be valid Base64"); }
        }
        if (key.length < 32) throw new IllegalStateException("JWT key must contain at least 32 bytes");
        return new SecretKeySpec(key,"HmacSHA256");
    }

    @Bean JwtEncoder jwtEncoder(SecretKey jwtSigningKey) { return new NimbusJwtEncoder(new ImmutableSecret<>(jwtSigningKey)); }

    @Bean
    JwtDecoder jwtDecoder(SecretKey jwtSigningKey, AuthProperties properties, Clock clock) {
        var decoder = NimbusJwtDecoder.withSecretKey(jwtSigningKey).macAlgorithm(MacAlgorithm.HS256).build();
        var timestamps = new JwtTimestampValidator(Duration.ZERO); timestamps.setClock(clock);
        OAuth2TokenValidator<Jwt> required = jwt -> {
            boolean valid = jwt.getExpiresAt() != null && jwt.getIssuedAt() != null && jwt.getNotBefore() != null
                    && jwt.getSubject() != null && jwt.getClaimAsString("principalType") != null
                    && jwt.getExpiresAt().isAfter(jwt.getIssuedAt()) && !jwt.getIssuedAt().isAfter(clock.instant());
            return valid ? OAuth2TokenValidatorResult.success() : OAuth2TokenValidatorResult.failure(new OAuth2Error("invalid_token"));
        };
        decoder.setJwtValidator(new DelegatingOAuth2TokenValidator<>(timestamps,
                new JwtIssuerValidator(properties.jwt().issuer()),
                new JwtClaimValidator<List<String>>("aud", value -> value != null && value.contains(properties.jwt().audience())), required));
        return decoder;
    }

    @Bean
    Converter<Jwt, AbstractAuthenticationToken> principalConverter(AuthStore store, ObjectProvider<DevProctorAuth> devAuth,ExamProctorService examAuth) {
        return new Converter<Jwt,AbstractAuthenticationToken>() {
        @Override public AbstractAuthenticationToken convert(Jwt jwt) {
            try {
                String tokenType = jwt.getClaimAsString("principalType");
                boolean devProctor = DevProctorAuth.TOKEN_TYPE.equals(tokenType);
                boolean examProctor = ExamProctorService.TOKEN_TYPE.equals(tokenType);
                var type = devProctor || examProctor ? SignullPrincipal.Type.OPERATOR : SignullPrincipal.Type.valueOf(tokenType);
                var principal = store.resolve(type,Long.parseLong(jwt.getSubject()));
                if (examProctor) {
                    if (!examAuth.validVersion(principal.subjectId(),jwt.getClaimAsString(ExamProctorService.TOKEN_VERSION_CLAIM)))
                        throw new OAuth2AuthenticationException(new OAuth2Error("invalid_token"));
                } else if(type==SignullPrincipal.Type.OPERATOR && store.managedRegistration(principal.subjectId())) {
                    throw new OAuth2AuthenticationException(new OAuth2Error("invalid_token"));
                }
                if (devProctor) {
                    var dev = devAuth.getIfAvailable();
                    if (dev == null || principal.role() != SignullPrincipal.Role.PROCTOR
                            || !dev.validVersion(principal.subjectId(), jwt.getClaimAsString(DevProctorAuth.TOKEN_VERSION_CLAIM))) {
                        throw new OAuth2AuthenticationException(new OAuth2Error("invalid_token"));
                    }
                }
                return UsernamePasswordAuthenticationToken.authenticated(principal,null,
                        List.of(new SimpleGrantedAuthority("ROLE_" + principal.role())));
            } catch (IllegalArgumentException exception) {
                throw new OAuth2AuthenticationException(new OAuth2Error("invalid_token"));
            }
        }};
    }
}
