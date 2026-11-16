package com.signull.service.event.internal;

import com.signull.service.common.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 분석기가 몇 초마다 폴링하는 활성 고사실 조회 경로(계약 {@code ar-1})입니다.
 * <p>사건 콜백과 같은 내부 서비스 체인({@code ControlConfiguration})의 {@code CONTROL_SERVICE_TOKEN}·{@code ANALYSIS_SERVICE} 역할로만 들어옵니다.
 */
@RestController
class ActiveRoomsController {
    /** 보안 설정이 함께 쓰는 경로입니다. */
    static final String PATH = "/internal/v1/analysis/active-rooms";
    private final ActiveRoomsService service;

    ActiveRoomsController(ActiveRoomsService service) { this.service = service; }

    /** 현재 활성 고사실 목록을 공통 envelope으로 돌려줍니다. 캐시하지 않습니다. */
    @GetMapping(PATH)
    ResponseEntity<ApiResponse<ActiveRoomsService.ActiveRooms>> list(HttpServletRequest request) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.of(service.list(), request));
    }
}
