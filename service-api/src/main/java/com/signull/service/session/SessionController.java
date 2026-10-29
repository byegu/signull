package com.signull.service.session;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 기관의 교시별 세션 초안 생성과 역할별 단독 조회 HTTP 경계입니다. 준비 완료·시작은 제공하지 않습니다. */
@RestController @RequestMapping("/api/v1")
public class SessionController {
    private final SessionService service;
    private final PreparationService preparation;
    SessionController(SessionService service,PreparationService preparation) {this.service=service;this.preparation=preparation;}
    @PostMapping("/periods/{periodId}/sessions")
    ResponseEntity<?> create(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String periodId,
            @Valid @RequestBody SessionModels.Create input,HttpServletRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED).body(ApiResponse.of(service.create(principal,ListQuery.id(periodId),input),request));
    }
    @GetMapping("/sessions/{sessionId}")
    ApiResponse<?> detail(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,HttpServletRequest request) {
        return ApiResponse.of(service.detail(principal,ListQuery.id(sessionId)),request);
    }
    @PostMapping("/sessions/{sessionId}/ready")
    void ready(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,@Valid @RequestBody SessionModels.Ready input) {
        preparation.requestReady(principal,ListQuery.id(sessionId),input);
    }
}
