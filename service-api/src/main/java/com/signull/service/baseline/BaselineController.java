package com.signull.service.baseline;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 기준선 요청 접수202와 조회200의 HTTP 경계입니다. 실제 장비 측정 시작이나 결과 통과를 응답하지 않습니다. */
@RestController @RequestMapping("/api/v1/sessions/{sessionId}")
public class BaselineController {
    private final BaselineService service;
    BaselineController(BaselineService service) {this.service=service;}
    @PostMapping("/baseline-measurements")
    ResponseEntity<?> request(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,
            @Valid @RequestBody BaselineModels.Measure input,HttpServletRequest request) {
        return ResponseEntity.status(HttpStatus.ACCEPTED).cacheControl(CacheControl.noStore())
                .body(ApiResponse.of(service.request(principal,ListQuery.id(sessionId),input),request));
    }
    @GetMapping("/baseline")
    ResponseEntity<?> detail(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,HttpServletRequest request) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.of(service.detail(principal,ListQuery.id(sessionId)),request));
    }
}
