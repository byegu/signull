package com.signull.service.common;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.util.UUID;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * HTTP 요청마다 서버 UUID를 생성하여 응답 헤더에 기록합니다.
 * <p>요청 속성에 같은 값을 보관하므로 보안 필터와 MVC 오류 응답의 meta.requestId가
 * 일치합니다. 외부 요청이 보낸 식별자 문자열을 신뢰하거나 그대로 재사용하지 않습니다.
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE)
public class RequestIdFilter extends OncePerRequestFilter {
    private static final String ATTRIBUTE = RequestIdFilter.class.getName() + ".requestId";

    static String requestId(HttpServletRequest request) {
        Object existing = request.getAttribute(ATTRIBUTE);
        if (existing instanceof String id) {
            return id;
        }
        String id = UUID.randomUUID().toString();
        request.setAttribute(ATTRIBUTE, id);
        return id;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        // 외부가 보낸 임의 문자열 대신 서버에서 생성한 UUID를 사용합니다.
        response.setHeader("X-Request-ID", requestId(request));
        chain.doFilter(request, response);
    }
}
