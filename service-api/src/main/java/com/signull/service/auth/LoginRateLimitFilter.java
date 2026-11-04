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
    private final LoginRateLimiter limiter;
    private final ObjectMapper mapper;
    /** 보안 필터 체인 안에서만 사용할 제한기를 만듭니다.
     * @param properties 환경별 제한값
     * @param clock 서버 시계
     * @param mapper 공통 JSON 직렬화기
     */
    public LoginRateLimitFilter(AuthProperties properties,Clock clock,ObjectMapper mapper) {
        this.limiter=new LoginRateLimiter(properties.login().maxAttempts(),properties.login().window(),clock);
        this.mapper=mapper;
    }
    @Override protected boolean shouldNotFilter(HttpServletRequest request) {
        return !request.getMethod().equals("POST") || !request.getServletPath().equals("/api/v1/auth/organization/login");
    }
    @Override protected void doFilterInternal(HttpServletRequest request,HttpServletResponse response,FilterChain chain)
            throws ServletException,IOException {
        var decision=limiter.acquire(request.getRemoteAddr());
        if(decision.allowed()) { chain.doFilter(request,response); return; }
        response.setStatus(429); response.setHeader("Retry-After",Long.toString(decision.retryAfterSeconds()));
        response.setHeader("Cache-Control","no-store"); response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        response.setCharacterEncoding("UTF-8");
        mapper.writeValue(response.getOutputStream(),ApiError.of("RATE_LIMITED","잠시 후 다시 시도해 주세요.",request));
    }
}
