package com.signull.service.event.internal;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.ApiResponse;
import com.signull.service.common.ListQuery;
import com.signull.service.event.EventStreamHub;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 현장 노트북 프로그램의 감독관 확인 단축키 경로입니다(S15P31B104-229). 감독관이 실물을 보고 숫자 키를 누를 때마다 부릅니다.
 * <p>누를 때마다 상태가 바뀌는 토글이라 POST입니다: 확정이 없으면 확정(화면에 떠 있는 사건이 있으면 그 사건의 자리를 바꿈), 같은 자리면
 * 취소(측정 모드로 복귀), 다른 자리면 확정 중인 사건의 자리를 옮깁니다. 상태는 서버에만 두어 노트북 프로그램을 다시 켜도 어긋나지 않습니다.
 * 결과는 커밋 뒤 분석 사건과 같은 SSE 경로({@link EventStreamHub})로 보냅니다(새 사건 {@code EVENT_CREATED}, 자리 변경 {@code EVENT_UPDATED}).
 */
@RestController
class ManualDetectionController {
    /** 보안 설정이 함께 쓰는 경로 패턴입니다. */
    static final String PATH = "/api/v1/rooms/{roomId}/manual-detections/{seatLabel}";
    /** 확정 상태 조회 경로입니다. */
    static final String STATE_PATH = "/api/v1/rooms/{roomId}/manual-detections";
    private final ManualDetectionService service;
    private final EventStreamHub hub;

    ManualDetectionController(ManualDetectionService service, EventStreamHub hub) { this.service = service; this.hub = hub; }

    @PostMapping(PATH)
    ResponseEntity<ApiResponse<Toggled>> post(@AuthenticationPrincipal SignullPrincipal principal, @PathVariable String roomId,
                                              @PathVariable String seatLabel, HttpServletRequest request) {
        var toggled = service.toggle(principal, ListQuery.id(roomId), seatLabel);
        var manual = toggled.manual();
        int delivered = manual.message().map(hub::publish).orElse(0);
        boolean active = manual.outcome() != AnalysisEventCallbackService.ManualOutcome.CANCELLED;
        var data = new Toggled(manual.outcome().name(), Long.toString(manual.eventId()), Long.toString(toggled.sessionId()), roomId,
                manual.seatId(), manual.seatLabel(), manual.previousSeatLabel(), active ? manual.seatLabel() : null, delivered);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.of(data, request));
    }

    /** 진행 중 세션의 확정 상태를 돌려줍니다. 진행 중 세션이 없으면 409입니다. */
    @GetMapping(STATE_PATH)
    ResponseEntity<ApiResponse<State>> state(@AuthenticationPrincipal SignullPrincipal principal, @PathVariable String roomId, HttpServletRequest request) {
        var state = service.state(principal, ListQuery.id(roomId));
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ApiResponse.of(new State(Long.toString(state.sessionId()), roomId, state.activeSeatLabel()), request));
    }

    /**
     * 확정 상태 응답입니다.
     * @param sessionId 대상 세션 ID
     * @param roomId 고사실 ID
     * @param activeSeatLabel 확정 중인 좌석 번호. 측정 모드면 null
     */
    record State(String sessionId, String roomId, String activeSeatLabel) { }

    /**
     * 처리 응답입니다.
     * @param outcome CONFIRMED / SWITCHED / CANCELLED
     * @param eventId 확정한 사건 ID(새 사건 또는 자리를 바꾼 사건), 취소면 확정을 푼 사건 ID
     * @param sessionId 대상 세션 ID
     * @param roomId 고사실 ID
     * @param seatId 누른 자리의 배치 좌석 ID
     * @param seatLabel 누른 자리의 배치 좌석 번호
     * @param previousSeatLabel 이번에 확정이 풀린 자리. 없었으면 null
     * @param activeSeatLabel 처리 후 확정 중인 자리. 측정 모드면 null
     * @param delivered 실시간 메시지를 받은 연결 수. 취소면 0
     */
    record Toggled(String outcome, String eventId, String sessionId, String roomId, String seatId, String seatLabel,
                   String previousSeatLabel, String activeSeatLabel, int delivered) { }
}
