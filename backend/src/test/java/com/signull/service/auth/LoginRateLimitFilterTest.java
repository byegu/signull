package com.signull.service.auth;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.Clock;
import java.time.Duration;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

class LoginRateLimitFilterTest {
    @Test
    void publicRegistrationAndLoginShareQuotaWhenDevelopmentLoginIsDisabled() throws Exception {
        var filter = new LoginRateLimitFilter(new AuthProperties(null,new AuthProperties.Login(1,Duration.ofMinutes(1))),
                Clock.systemUTC(),new ObjectMapper().findAndRegisterModules(),false);
        assertThat(post(filter,"/api/v1/auth/proctor/register","192.0.2.1")).isEqualTo(204);
        assertThat(post(filter,"/api/v1/auth/proctor/login","192.0.2.2")).isEqualTo(429);
        assertThat(post(filter,"/api/v1/auth/organization/login","192.0.2.2")).isEqualTo(204);
    }
    @Test
    void proctorAttemptsDoNotConsumeOrganizationQuotaAndForwardedIpCannotBypassLimit() throws Exception {
        var filter = new LoginRateLimitFilter(new AuthProperties(null, new AuthProperties.Login(1, Duration.ofMinutes(1))),
                Clock.systemUTC(), new ObjectMapper().findAndRegisterModules(), true);
        assertThat(post(filter, DevProctorLoginController.LOGIN_PATH, "192.0.2.1")).isEqualTo(204);
        assertThat(post(filter, DevProctorLoginController.LOGIN_PATH, "192.0.2.2")).isEqualTo(429);
        assertThat(post(filter, DevProctorLoginController.SIGNUP_PATH, "192.0.2.3")).isEqualTo(429);
        assertThat(post(filter, "/api/v1/auth/organization/login", "192.0.2.2")).isEqualTo(204);
    }

    private int post(LoginRateLimitFilter filter, String path, String forwardedFor) throws Exception {
        var request = new MockHttpServletRequest("POST", path);
        request.setServletPath(path);
        request.setRemoteAddr("127.0.0.1");
        request.addHeader("X-Forwarded-For", forwardedFor);
        var response = new MockHttpServletResponse();
        filter.doFilter(request, response, (ignored, result) -> response.setStatus(204));
        return response.getStatus();
    }
}
