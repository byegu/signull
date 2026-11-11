package com.signull.service.event;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 의심 탐지 목록과 상세의 HTTP 경계입니다. 기존 사건 조치 API와 독립적으로 구성합니다. */
@RestController @RequestMapping("/api/v1")
public class EventQueryController {
    private final EventQueryService service;
    EventQueryController(EventQueryService service) {this.service=service;}
    @GetMapping("/sessions/{sessionId}/events")
    ApiResponse<CursorPage<EventQueryModels.Summary>> list(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,
            @RequestParam(required=false) String severity,@RequestParam(required=false) String status,
            @RequestParam(required=false) String cursor,@RequestParam(required=false) Integer limit,HttpServletRequest request) {
        return ApiResponse.of(service.list(principal,ListQuery.id(sessionId),severity,status,cursor,limit),request);
    }
    @GetMapping("/rooms/{roomId}/events")
    ApiResponse<CursorPage<EventQueryModels.Summary>> room(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String roomId,
            @RequestParam(required=false) String cursor,@RequestParam(required=false) Integer limit,HttpServletRequest request) {
        return ApiResponse.of(service.listRoom(principal,ListQuery.id(roomId),cursor,limit),request);
    }
    @GetMapping("/events/{eventId}")
    ApiResponse<EventQueryModels.Detail> detail(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String eventId,HttpServletRequest request) {
        return ApiResponse.of(service.detail(principal,ListQuery.id(eventId)),request);
    }
}
