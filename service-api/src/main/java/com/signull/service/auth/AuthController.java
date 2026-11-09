package com.signull.service.auth;

import com.signull.service.access.AccessPolicy;
import com.signull.service.common.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.util.List;
import java.time.Instant;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 기관 로그인과 DB에서 다시 확인한 현재 인증·등록 정보를 제공합니다. */
@RestController
@RequestMapping("/api/v1")
public class AuthController {
    private final OrganizationAuthService service;
    private final AuthStore store;
    private final AccessPolicy policy;
    AuthController(OrganizationAuthService service, AuthStore store,AccessPolicy policy) { this.service=service; this.store=store; this.policy=policy; }

    record LoginInput(@NotBlank @Size(max=100) String loginId, @NotBlank @Size(max=72) String password) {
        @Override public String toString() { return "LoginInput[REDACTED]"; }
    }
    record Me(String name, SignullPrincipal.Role role, String organizationId, String organizationName, String examId,
              List<String> roomIds, List<String> periodIds, List<String> permissions,
              String subjectId,String examName,String enrollmentStatus,Instant credentialExpiresAt) { }

    @PostMapping("/auth/organization/login")
    ResponseEntity<ApiResponse<OrganizationAuthService.LoginResult>> login(@Valid @RequestBody LoginInput input, HttpServletRequest request) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.of(service.login(input.loginId(),input.password()),request));
    }

    @GetMapping("/me")
    ResponseEntity<ApiResponse<Me>> me(@AuthenticationPrincipal SignullPrincipal principal, HttpServletRequest request) {
        var current = store.resolve(principal.type(),principal.subjectId());
        var scope = store.scope(current);
        var enrollment=store.enrollment(current);
        var data = new Me(current.displayName(),current.role(),Long.toString(current.organizationId()),
                store.organizationName(current.organizationId()), current.examId()==null ? null : current.examId().toString(),
                scope.roomIds(),scope.periodIds(),policy.permissionsFor(current),Long.toString(current.subjectId()),
                enrollment.examName(),enrollment.status(),enrollment.expiresAt());
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.of(data,request));
    }
}
