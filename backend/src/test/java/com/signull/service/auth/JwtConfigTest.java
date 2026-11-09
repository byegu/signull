package com.signull.service.auth;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import javax.crypto.SecretKey;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

class JwtConfigTest {
    private final ApplicationContextRunner runner=new ApplicationContextRunner().withUserConfiguration(JwtConfig.class)
            .withBean(AuthStore.class,()->mock(AuthStore.class))
            .withBean(ExamProctorService.class,()->mock(ExamProctorService.class))
            .withPropertyValues("auth.jwt.issuer=signull-service-api","auth.jwt.audience=signull-web",
                    "auth.jwt.access-token-ttl=PT5M","auth.login.max-attempts=20","auth.login.window=PT1M",
                    "signull.proctor.invitation-ttl=PT24H","signull.proctor.credential-ttl=P7D","signull.proctor.max-registrations=200");
    @Test void productionRequiresExplicitSigningSecret() {
        runner.run(context->{assertThat(context).hasFailed(); assertThat(context.getStartupFailure()).hasStackTraceContaining("AUTH_JWT_SECRET_BASE64 is required");});
    }
    @Test void refusesShortSecretInsteadOfPaddingIt() {
        runner.withPropertyValues("auth.jwt.secret-base64=c2hvcnQ=").run(context->{assertThat(context).hasFailed(); assertThat(context.getStartupFailure()).hasStackTraceContaining("at least 32 bytes");});
    }
    @Test void developmentCanGenerateAnEphemeralKeyWithoutPublishingIt() {
        runner.withPropertyValues("spring.profiles.active=dev").run(context->{assertThat(context).hasNotFailed(); assertThat(context.getBean(SecretKey.class).getEncoded()).hasSize(32);});
    }
}
