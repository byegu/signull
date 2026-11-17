package com.signull.service.control;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.signull.service.common.ApiError;
import jakarta.servlet.*;
import jakarta.servlet.http.*;
import java.io.IOException;
import java.net.http.HttpClient;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.*;
import org.springframework.core.annotation.Order;
import org.springframework.http.HttpMethod;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;
import org.springframework.web.filter.OncePerRequestFilter;

/** 내부 분석 서비스·현장 수집기의 좁은 경로·전용 키를 사용자 JWT와 분리하고 영속 전송 작업을 구성합니다. */
@Configuration @EnableScheduling @EnableConfigurationProperties(ControlProperties.class)
class ControlConfiguration {
    @Bean(destroyMethod="close") HttpClient controlHttpClient(ControlProperties p){return HttpClient.newBuilder().connectTimeout(p.httpTimeout()).followRedirects(HttpClient.Redirect.NEVER).build();}
    @Bean @Order(1) SecurityFilterChain internalControlChain(HttpSecurity http,ControlProperties p,ObjectMapper mapper)throws Exception {
        return http.securityMatcher("/internal/v1/**",InternalSensorController.HEARTBEATS).csrf(AbstractHttpConfigurer::disable)
            .sessionManagement(s->s.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
            .addFilterBefore(new ServiceFilter(p,mapper),UsernamePasswordAuthenticationFilter.class)
            .authorizeHttpRequests(a->a.requestMatchers(HttpMethod.GET,"/internal/v1/sessions/{id}/preparation-context","/internal/v1/analysis/active-rooms").hasRole("ANALYSIS_SERVICE")
                .requestMatchers(HttpMethod.PUT,"/internal/v1/sessions/{id}/preparation-evidence","/internal/v1/sessions/{id}/commands/{command}/result","/internal/v1/sessions/{id}/events/{sourceEventId}",InternalSensorController.HEARTBEATS,InternalSensorController.BATCHES).hasRole("ANALYSIS_SERVICE").anyRequest().denyAll())
            .build();
    }
    private static final class ServiceFilter extends OncePerRequestFilter {
        private final ControlProperties properties;private final ObjectMapper mapper;
        ServiceFilter(ControlProperties properties,ObjectMapper mapper){this.properties=properties;this.mapper=mapper;}
        @Override protected void doFilterInternal(HttpServletRequest request,HttpServletResponse response,FilterChain chain)throws ServletException,IOException {
            String path=request.getServletPath();boolean known=path.matches("/internal/v1/sessions/[^/]+/(preparation-context|preparation-evidence|commands/[^/]+/result|events/[^/]+)")||path.equals(InternalSensorController.HEARTBEATS)||path.equals(InternalSensorController.BATCHES)||path.equals("/internal/v1/analysis/active-rooms");
            if(!known){boolean anonymous=request.getHeader("Authorization")==null;error(response,request,anonymous?401:403,anonymous?"AUTH_REQUIRED":"ACCESS_DENIED");return;}
            String header=request.getHeader("Authorization"),expected=properties.serviceToken();
            if(expected.isBlank()||header==null||!header.startsWith("Bearer ")||!MessageDigest.isEqual(expected.getBytes(StandardCharsets.UTF_8),header.substring(7).getBytes(StandardCharsets.UTF_8))){error(response,request,401,"AUTH_REQUIRED");return;}
            var context=SecurityContextHolder.createEmptyContext();context.setAuthentication(new UsernamePasswordAuthenticationToken("analysis-service",null,List.of(new SimpleGrantedAuthority("ROLE_ANALYSIS_SERVICE"))));SecurityContextHolder.setContext(context);
            chain.doFilter(request,response);
        }
        private void error(HttpServletResponse response,HttpServletRequest request,int status,String code)throws IOException {response.setStatus(status);response.setContentType("application/json;charset=UTF-8");response.setHeader("Cache-Control","no-store");mapper.writeValue(response.getOutputStream(),ApiError.of(code,"내부 서비스 인증과 경로를 확인해 주세요.",request));}
    }
}
