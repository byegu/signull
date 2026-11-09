package com.signull.service.session;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 탐지 테스트 전용 라우팅입니다. 명령을 영속 접수하는 내부 기능이 연결될 때까지 202를 반환하지 않습니다. */
@RestController @RequestMapping("/api/v1/sessions/{sessionId}/test")
public class DetectionTestController {
    private final DetectionTestService service;
    DetectionTestController(DetectionTestService service) {this.service=service;}
    @PostMapping("/start")
    ResponseEntity<ApiResponse<DetectionTestModels.Accepted>> start(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,
            @Valid @RequestBody DetectionTestModels.Command input,HttpServletRequest request) {
        return ResponseEntity.accepted().cacheControl(CacheControl.noStore()).body(ApiResponse.of(service.start(principal,ListQuery.id(sessionId),input),request));
    }
    @PostMapping("/stop")
    ResponseEntity<ApiResponse<DetectionTestModels.Accepted>> stop(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,
            @Valid @RequestBody DetectionTestModels.Command input,HttpServletRequest request) {
        return ResponseEntity.accepted().cacheControl(CacheControl.noStore()).body(ApiResponse.of(service.stop(principal,ListQuery.id(sessionId),input),request));
    }
}
