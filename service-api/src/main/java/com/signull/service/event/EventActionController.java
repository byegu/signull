package com.signull.service.event;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 명시적 사건 확인 기록과 이력 조회의 HTTP 경계입니다. 조회만으로 확인을 기록하지 않습니다. */
@RestController @RequestMapping("/api/v1/events/{eventId}/actions")
public class EventActionController {
    private final EventActionService service;
    EventActionController(EventActionService service) {this.service=service;}
    @PostMapping
    ResponseEntity<?> create(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String eventId,
            @Valid @RequestBody EventActionModels.Create input,HttpServletRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED).cacheControl(CacheControl.noStore())
                .body(ApiResponse.of(service.create(principal,ListQuery.id(eventId),input),request));
    }
    @GetMapping
    ResponseEntity<?> list(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String eventId,
            @RequestParam(required=false) String cursor,@RequestParam(required=false) Integer limit,HttpServletRequest request) {
        long event=ListQuery.id(eventId);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.of(
                service.list(principal,event,ListQuery.parse(cursor,limit,EventActionService.resource(event))),request));
    }
}
