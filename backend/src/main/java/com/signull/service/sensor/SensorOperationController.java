package com.signull.service.sensor;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** LED 식별·세션 센서 교체/제외의 HTTP 틀입니다. 내부 구현 전에는 공통 501 오류를 반환합니다. */
@RestController @RequestMapping("/api/v1")
public class SensorOperationController {
    private final SensorOperationService service;
    SensorOperationController(SensorOperationService service) {this.service=service;}
    @PostMapping("/sensors/{nodeId}/identify")
    ResponseEntity<ApiResponse<SensorOperationModels.Identification>> identify(@AuthenticationPrincipal SignullPrincipal principal,
            @PathVariable String nodeId,@Valid @RequestBody SensorOperationModels.Identify input,HttpServletRequest request) {
        return ResponseEntity.accepted().cacheControl(CacheControl.noStore()).body(ApiResponse.of(service.identify(principal,ListQuery.id(nodeId),input),request));
    }
    @PostMapping("/sessions/{sessionId}/sensor-replacements")
    ApiResponse<SensorOperationModels.Changed> replace(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,
            @Valid @RequestBody SensorOperationModels.Replace input,HttpServletRequest request) {
        return ApiResponse.of(service.replace(principal,ListQuery.id(sessionId),input),request);
    }
    @PostMapping("/sessions/{sessionId}/sensor-exclusions")
    ApiResponse<SensorOperationModels.Changed> exclude(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,
            @Valid @RequestBody SensorOperationModels.Exclude input,HttpServletRequest request) {
        return ApiResponse.of(service.exclude(principal,ListQuery.id(sessionId),input),request);
    }
}
