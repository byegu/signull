package com.signull.service.control;

import com.fasterxml.jackson.databind.JsonNode;
import com.signull.service.access.AccessPolicy;
import com.signull.service.access.Permission;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.ApiResponse;
import com.signull.service.common.ListQuery;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/**
 * 현장 노트북 프로그램이 감독관 로그인(이름·개인 접속 코드)으로 센서 연결 상태를 올리는 경로입니다 (S15P31B104-197).
 * <p>서버 전용 키를 현장 노트북에 두지 않기 위한 것으로, 로그인한 사람이 볼 수 있는 고사실({@link Permission#ROOM_READ})의
 * 등록 센서만 갱신합니다. 상태 보고는 배치·설정을 바꾸지 않는 연결 관측 전달이라 시험 중에도 받습니다.
 * 보고 형식과 저장 규칙은 전용 키 경로({@link InternalSensorController})와 같습니다.
 */
@RestController
class RoomSensorHeartbeatController {
    static final String PATH="/api/v1/rooms/{roomId}/sensor-heartbeats";
    private final SensorHeartbeatService service;
    private final AccessPolicy access;
    RoomSensorHeartbeatController(SensorHeartbeatService service,AccessPolicy access){this.service=service;this.access=access;}

    @PutMapping(PATH)
    ResponseEntity<?> heartbeats(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String roomId,
                                 @RequestBody JsonNode body,HttpServletRequest request){
        long room=ListQuery.id(roomId);
        access.requireRoom(principal,room,Permission.ROOM_READ);
        var current=access.requireCapability(principal,Permission.ROOM_READ);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ApiResponse.of(service.reportForRoom(body,current.organizationId(),room),request));
    }
}
