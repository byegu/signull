package com.signull.service.config;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.signull.service.common.ApiError;
import org.springframework.boot.actuate.autoconfigure.security.servlet.EndpointRequest;
import org.springframework.boot.actuate.health.HealthEndpoint;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.MediaType;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.savedrequest.NullRequestCache;
import org.springframework.core.convert.converter.Converter;
import org.springframework.security.authentication.AbstractAuthenticationToken;
import org.springframework.security.oauth2.jwt.Jwt;
import com.signull.service.auth.AuthProperties;
import com.signull.service.auth.DevProctorLoginController;
import com.signull.service.auth.LoginRateLimitFilter;
import com.signull.service.control.DevExamResetController;
import com.signull.service.event.DevEventPublishController;
import com.signull.service.event.DevSessionEventsController;
import jakarta.servlet.DispatcherType;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.http.HttpMethod;
import java.time.Clock;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;

/**
 * 기관 로그인·시험·고사실·담당자 API를 연결하고 미구현 업무·내부 경로를 닫는 기본 보안 경계입니다.
 * <p>역할·소속은 서명 검증 후 DB에서 읽으며 업무 API 추가 시 자원 범위 가드도 적용해야 합니다.
 */
@Configuration
public class SecurityConfig {
    @Bean
    SecurityFilterChain securityFilterChain(HttpSecurity http, ObjectMapper objectMapper,
            Converter<Jwt,AbstractAuthenticationToken> principalConverter, AuthProperties properties,Clock clock,
            ObjectProvider<DevProctorLoginController> devProctorLogin,ObjectProvider<DevEventPublishController> devEventPublish) throws Exception {
        boolean devProctorEnabled = devProctorLogin.getIfAvailable() != null;
        return http
                .csrf(AbstractHttpConfigurer::disable)
                .formLogin(AbstractHttpConfigurer::disable)
                .httpBasic(AbstractHttpConfigurer::disable)
                .logout(AbstractHttpConfigurer::disable)
                .sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .requestCache(cache -> cache.requestCache(new NullRequestCache()))
                .addFilterBefore(new LoginRateLimitFilter(properties,clock,objectMapper,devProctorEnabled),UsernamePasswordAuthenticationFilter.class)
                .authorizeHttpRequests(auth -> {
                    // SSE(SseEmitter)가 끝날 때의 비동기 재진입. 처음 요청에서 이미 권한을 검사했다
                    auth.dispatcherTypeMatchers(DispatcherType.ASYNC).permitAll();
                    if (devEventPublish.getIfAvailable() != null) auth.requestMatchers(HttpMethod.POST, DevEventPublishController.PATH).authenticated();
                    if (devProctorEnabled) {
                        auth.requestMatchers(HttpMethod.POST, DevProctorLoginController.LOGIN_PATH, DevProctorLoginController.SIGNUP_PATH).permitAll();
                        // 개발 서버 시험용: 시험을 교시 시작 전으로 되돌린다. 같은 조건에서만 컨트롤러가 뜬다
                        auth.requestMatchers(HttpMethod.POST, DevExamResetController.PATH).authenticated();
                        // 개발 서버 시험용: 한 세션의 탐지 사건을 모두 지운다(원본 신호·보고서는 남는다)
                        auth.requestMatchers(HttpMethod.DELETE, DevSessionEventsController.PATH).authenticated();
                    }
                    auth.requestMatchers(EndpointRequest.to(HealthEndpoint.class)).permitAll()
                        .requestMatchers(HttpMethod.POST,"/api/v1/auth/proctor/register","/api/v1/auth/proctor/login").permitAll()
                        .requestMatchers("/api/v1/exams/{examId}/invitations","/api/v1/exams/{examId}/registrations",
                                "/api/v1/exams/{examId}/registrations/{operatorId}/approve",
                                "/api/v1/exams/{examId}/registrations/{operatorId}/revoke",
                                "/api/v1/exams/{examId}/registrations/{operatorId}/personal-code").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.POST,"/api/v1/auth/organization/login").permitAll()
                        .requestMatchers(org.springframework.http.HttpMethod.GET,"/api/v1/me").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.GET,"/api/v1/exams","/api/v1/exams/{examId}").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.POST,"/api/v1/exams").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.GET,"/api/v1/rooms","/api/v1/rooms/{roomId}").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.POST,"/api/v1/rooms").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.PUT,"/api/v1/rooms/{roomId}/layout").authenticated()
                        // 현장 노트북 센서 연결 프로그램의 상태 보고 (감독관 로그인, S15P31B104-197)
                        .requestMatchers(org.springframework.http.HttpMethod.PUT,"/api/v1/rooms/{roomId}/sensor-heartbeats").authenticated()
                        // 현장 노트북 센서 게이트웨이 MQTT 계정 자동 발급 (감독관 로그인, S15P31B104-207)
                        .requestMatchers(HttpMethod.POST,"/api/v1/rooms/{roomId}/sensor-gateway-credentials").authenticated()
                        // 현장 노트북 단축키로 감독관이 확인한 자리 확정 켜기·끄기 (감독관 로그인, S15P31B104-229)
                        .requestMatchers(HttpMethod.POST,"/api/v1/rooms/{roomId}/manual-detections/{seatLabel}").authenticated()
                        .requestMatchers(HttpMethod.GET,"/api/v1/rooms/{roomId}/manual-detections").authenticated()
                        .requestMatchers("/api/v1/rooms/{roomId}/cloud").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.GET,"/api/v1/exams/{examId}/operators").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.POST,"/api/v1/exams/{examId}/operators").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.PUT,"/api/v1/operators/{operatorId}/rooms").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.GET,"/api/v1/sensors").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.PUT,"/api/v1/sensors/{nodeId}/placement").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.POST,"/api/v1/periods/{periodId}/sessions").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.POST,"/api/v1/periods/{periodId}/start","/api/v1/periods/{periodId}/stop").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.GET,"/api/v1/periods/{periodId}/commands/{commandId}").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.POST,"/api/v1/periods/{periodId}/commands/{commandId}/retry").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.GET,"/api/v1/sessions/{sessionId}").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.POST,
                                "/api/v1/sessions/{sessionId}/ready", "/api/v1/sessions/{sessionId}/reprepare").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.POST,"/api/v1/sessions/{sessionId}/allowed-devices").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.GET,"/api/v1/sessions/{sessionId}/allowed-devices").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.DELETE,"/api/v1/sessions/{sessionId}/allowed-devices/{id}").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.POST,"/api/v1/events/{eventId}/actions").authenticated()
                        .requestMatchers(org.springframework.http.HttpMethod.GET,"/api/v1/events/{eventId}/actions").authenticated()
                        .requestMatchers(HttpMethod.POST,"/api/v1/sensors/{nodeId}/identify",
                                "/api/v1/sessions/{sessionId}/sensor-replacements","/api/v1/sessions/{sessionId}/sensor-exclusions",
                                "/api/v1/sessions/{sessionId}/test/start","/api/v1/sessions/{sessionId}/test/stop").authenticated()
                        .requestMatchers(HttpMethod.GET,"/api/v1/sessions/{sessionId}/events","/api/v1/rooms/{roomId}/events","/api/v1/events/{eventId}").authenticated()
                        .requestMatchers(HttpMethod.POST,"/api/v1/sessions/{sessionId}/reports").authenticated()
                        .requestMatchers(HttpMethod.GET,"/api/v1/reports","/api/v1/reports/{reportId}").authenticated()
                        .requestMatchers(HttpMethod.GET,"/api/v1/events/stream").authenticated()
                        .anyRequest().denyAll();
                })
                .oauth2ResourceServer(oauth -> oauth.jwt(jwt -> jwt.jwtAuthenticationConverter(principalConverter))
                        .authenticationEntryPoint((request,response,exception) -> {
                            response.setHeader("WWW-Authenticate","Bearer");
                            response.setStatus(401); response.setContentType(MediaType.APPLICATION_JSON_VALUE);
                            response.setCharacterEncoding("UTF-8");
                            objectMapper.writeValue(response.getOutputStream(),ApiError.of("AUTH_REQUIRED","인증 정보를 확인해 주세요.",request));
                        }))
                .exceptionHandling(errors -> errors
                        .authenticationEntryPoint((request, response, exception) -> {
                            response.setHeader("WWW-Authenticate","Bearer");
                            response.setStatus(401);
                            response.setContentType(MediaType.APPLICATION_JSON_VALUE);
                            response.setCharacterEncoding("UTF-8");
                            objectMapper.writeValue(response.getOutputStream(), ApiError.of("AUTH_REQUIRED", "인증 정보를 확인해 주세요.", request));
                        })
                        .accessDeniedHandler((request, response, exception) -> {
                            response.setStatus(403);
                            response.setContentType(MediaType.APPLICATION_JSON_VALUE);
                            response.setCharacterEncoding("UTF-8");
                            objectMapper.writeValue(response.getOutputStream(), ApiError.of("ACCESS_DENIED", "접근 권한이 없습니다.", request));
                        }))
                .build();
    }
}
