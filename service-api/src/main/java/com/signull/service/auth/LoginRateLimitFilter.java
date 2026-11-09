package com.signull.service.auth;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.signull.service.common.ApiError;
import jakarta.servlet.*;
import jakarta.servlet.http.*;
import java.io.IOException;
import java.time.Clock;
import org.springframework.http.MediaType;
import org.springframework.web.filter.OncePerRequestFilter;

/** 로그인 POST만 제한하며 임의의 X-Forwarded-For를 신뢰하지 않습니다. */
public class LoginRateLimitFilter extends OncePerRequestFilter {
    private final LoginRateLimiter organizationLimiter;
    private final LoginRateLimiter proctorLimiter;
    private final ObjectMapper mapper;
    private final boolean devProctorEnabled;
    /** 보안 필터 체인 안에서만 사용할 제한기를 만듭니다.
     * @param properties 환경별 제한값
     * @param clock 서버 시계
     * @param mapper 공통 JSON 직렬화기
     * @param devProctorEnabled 개발 전용 감독관 로그인 경로 활성 여부
     */
    public LoginRateLimitFilter(AuthProperties properties,Clock clock,ObjectMapper mapper,boolean devProctorEnabled) {
        var login = properties.login();
        this.organizationLimiter = new LoginRateLimiter(login.maxAttempts(), login.window(), clock);
        this.proctorLimiter = new LoginRateLimiter(login.maxAttempts(), login.window(), clock);
        this.mapper=mapper;
        this.devProctorEnabled=devProctorEnabled;
    }
    @Override protected boolean shouldNotFilter(HttpServletRequest request) {
        String path = request.getServletPath();
        return !request.getMethod().equals("POST") || (!path.equals("/api/v1/auth/organization/login") && !devProctorPath(path) && !examProctorPath(path));
    }
    @Override protected void doFilterInternal(HttpServletRequest request,HttpServletResponse response,FilterChain chain)
            throws ServletException,IOException {
        response.setHeader("Cache-Control","no-store");
        var limiter = devProctorPath(request.getServletPath()) || examProctorPath(request.getServletPath()) ? proctorLimiter : organizationLimiter;
        var decision=limiter.acquire(request.getRemoteAddr());
        if(decision.allowed()) { chain.doFilter(request,response); return; }
        response.setStatus(429); response.setHeader("Retry-After",Long.toString(decision.retryAfterSeconds()));
        response.setHeader("Cache-Control","no-store"); response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        response.setCharacterEncoding("UTF-8");
        mapper.writeValue(response.getOutputStream(),ApiError.of("RATE_LIMITED","잠시 후 다시 시도해 주세요.",request));
    }
    /** 개발 감독관 로그인과 임시 가입은 같은 한도를 나눠 씁니다. */
    private boolean devProctorPath(String path) {
        return devProctorEnabled && (path.equals(DevProctorLoginController.LOGIN_PATH) || path.equals(DevProctorLoginController.SIGNUP_PATH));
    }
    private boolean examProctorPath(String path) {
        return path.equals("/api/v1/auth/proctor/register") || path.equals("/api/v1/auth/proctor/login");
    }
}
