package com.signull.service.baseline;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import java.net.URI;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 허용 신호 등록·해제·조회와 미정인 기준선 검토의 HTTP 경계입니다. 분석 서버를 호출하지 않습니다. */
@RestController @RequestMapping("/api/v1/sessions/{sessionId}")
public class SignalManagementController {
    private final SignalManagementService service;
    SignalManagementController(SignalManagementService service) {this.service=service;}
    @PostMapping("/allowed-devices")
    ResponseEntity<?> register(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,
            @Valid @RequestBody SignalManagementModels.Register input,HttpServletRequest request) {
        var result=service.register(principal,ListQuery.id(sessionId),input);
        return ResponseEntity.created(URI.create("/api/v1/sessions/"+result.sessionId()+"/allowed-devices/"+result.allowedDeviceId())).cacheControl(CacheControl.noStore()).body(ApiResponse.of(result,request));
    }
    @DeleteMapping("/allowed-devices/{id}")
    ResponseEntity<?> revoke(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,@PathVariable String id,HttpServletRequest request) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.of(service.revoke(principal,ListQuery.id(sessionId),ListQuery.id(id)),request));
    }
    @GetMapping("/allowed-devices")
    ResponseEntity<?> list(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,
            @RequestParam(required=false) String cursor,@RequestParam(required=false) Integer limit,HttpServletRequest request) {
        long session=ListQuery.id(sessionId);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.of(service.list(principal,session,ListQuery.parse(cursor,limit,SignalManagementService.resource(session))),request));
    }
    @PostMapping("/baseline/reviews")
    ResponseEntity<?> review(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,
            @Valid @RequestBody SignalManagementModels.Review input,HttpServletRequest request) {
        service.review(principal,ListQuery.id(sessionId),input);
        throw new IllegalStateException("Review policy has not been resolved");
    }
}
