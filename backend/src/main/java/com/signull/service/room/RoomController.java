package com.signull.service.room;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import java.net.URI;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 수동 고사실 생성·조회·배치 저장 HTTP 경계입니다. 기관과 역할은 인증 주체에서만 가져옵니다. */
@RestController @RequestMapping("/api/v1/rooms")
public class RoomController {
    private final RoomService service;
    RoomController(RoomService service) { this.service=service; }
    @PostMapping
    ResponseEntity<?> create(@AuthenticationPrincipal SignullPrincipal principal,@Valid @RequestBody RoomModels.Create input,HttpServletRequest request) {
        var result=service.create(principal,input);
        return ResponseEntity.created(URI.create("/api/v1/rooms/"+result.roomId())).body(ApiResponse.of(result,request));
    }
    @GetMapping
    ApiResponse<?> list(@AuthenticationPrincipal SignullPrincipal principal,@RequestParam(name="query",required=false) String search,
            @RequestParam(required=false) String cursor,@RequestParam(required=false) Integer limit,HttpServletRequest request) {
        return ApiResponse.of(service.list(principal,search,ListQuery.parse(cursor,limit,"rooms")),request);
    }
    @GetMapping("/{roomId}")
    ApiResponse<?> detail(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String roomId,HttpServletRequest request) {
        return ApiResponse.of(service.detail(principal,ListQuery.id(roomId)),request);
    }
    @PutMapping("/{roomId}/layout")
    ApiResponse<?> save(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String roomId,@Valid @RequestBody RoomModels.Save input,HttpServletRequest request) {
        return ApiResponse.of(service.save(principal,ListQuery.id(roomId),input),request);
    }
    @GetMapping("/{roomId}/cloud")
    ApiResponse<?> cloud(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String roomId,HttpServletRequest request) {
        return ApiResponse.of(service.cloud(principal,ListQuery.id(roomId)),request);
    }
    @PutMapping("/{roomId}/cloud")
    ResponseEntity<Void> saveCloud(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String roomId,@Valid @RequestBody RoomModels.Cloud input) {
        service.saveCloud(principal,ListQuery.id(roomId),input);
        return ResponseEntity.noContent().build();
    }
    @DeleteMapping("/{roomId}/cloud")
    ResponseEntity<Void> deleteCloud(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String roomId) {
        service.deleteCloud(principal,ListQuery.id(roomId));
        return ResponseEntity.noContent().build();
    }
}
