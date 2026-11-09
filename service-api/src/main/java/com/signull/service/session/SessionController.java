package com.signull.service.session;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 교시별 세션 생성·조회와 증거에 근거한 준비 완료의 HTTP 경계입니다. */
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
    ApiResponse<?> ready(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,@Valid @RequestBody SessionModels.Ready input,HttpServletRequest request) {
        return ApiResponse.of(preparation.requestReady(principal,ListQuery.id(sessionId),input),request);
    }

    @PostMapping("/sessions/{sessionId}/reprepare")
    ApiResponse<SessionView> reprepare(@AuthenticationPrincipal SignullPrincipal principal, @PathVariable String sessionId,
            @Valid @RequestBody SessionModels.Reprepare input, HttpServletRequest request) {
        return ApiResponse.of(preparation.requestReprepare(principal, ListQuery.id(sessionId), input), request);
    }
}
