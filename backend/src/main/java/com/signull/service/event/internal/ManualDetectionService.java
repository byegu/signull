package com.signull.service.event.internal;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.signull.service.access.AccessPolicy;
import com.signull.service.access.Permission;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.ApiProblem;
import java.util.Map;
import java.util.Set;
import org.springframework.http.HttpStatus;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;

/**
 * 감독관 확인 사건(S15P31B104-229)의 권한과 세션 선택을 맡습니다. 현장 노트북 프로그램이 단축키로 자리 확정을 켜고 끄면
 * {@link ManualDetectionController}가 부르고, 저장은 분석 사건과 같은 {@link AnalysisEventCallbackService#toggleManual}이 합니다.
 * <p>대상 세션은 분석기가 받는 활성 고사실 목록({@link ActiveRoomsService})에서 그 고사실 세션을 고릅니다. 그래서 분석 사건과
 * 확인 사건이 언제나 같은 세션에 쌓이고, 시연 모드 규칙도 그대로 따릅니다.
 * <p>배정된 감독관·복도 담당자만 쓸 수 있습니다(노트북 MQTT 계정 발급과 같은 범위). 기관·본부 계정은 403입니다.
 */
@Service
class ManualDetectionService {
    private static final Set<SignullPrincipal.Role> ROLES = Set.of(SignullPrincipal.Role.PROCTOR, SignullPrincipal.Role.HALLWAY);
    private final AccessPolicy access;
    private final ActiveRoomsService activeRooms;
    private final AnalysisEventCallbackService events;
    private final ObjectMapper json;

    ManualDetectionService(AccessPolicy access, ActiveRoomsService activeRooms, AnalysisEventCallbackService events, ObjectMapper json) {
        this.access = access; this.activeRooms = activeRooms; this.events = events; this.json = json;
    }

    /**
     * 고사실의 진행 중 세션에서 감독관이 확인한 자리의 확정을 켜고 끕니다(확정·다른 자리로 바꿈·취소).
     * @param subject 인증 주체
     * @param roomId 대상 고사실
     * @param seatLabel 배치의 좌석 번호(예: A1)
     * @return 처리 결과·세션
     * @throws AccessDeniedException 감독관·복도 담당자가 아니거나 배정 고사실이 아님
     * @throws ApiProblem 진행 중 세션 없음(409), 배치에 없는 좌석(404)
     */
    Toggled toggle(SignullPrincipal subject, long roomId, String seatLabel) {
        var current = authorize(subject, roomId);
        long sessionId = session(roomId);
        var actor = json.createObjectNode().put("operatorId", Long.toString(current.subjectId())).put("role", current.role().name());
        return new Toggled(sessionId, events.toggleManual(sessionId, seatLabel, actor));
    }

    /**
     * 고사실 진행 중 세션의 확정 상태를 읽습니다. 노트북 창이 다시 열려도 서버 상태를 보여 주려고 씁니다.
     * @param subject 인증 주체
     * @param roomId 대상 고사실
     * @return 세션 ID와 확정 중인 자리(측정 모드면 null)
     * @throws AccessDeniedException 감독관·복도 담당자가 아니거나 배정 고사실이 아님
     * @throws ApiProblem 진행 중 세션 없음(409)
     */
    State state(SignullPrincipal subject, long roomId) {
        authorize(subject, roomId);
        long sessionId = session(roomId);
        return new State(sessionId, events.activeManualSeat(sessionId).orElse(null));
    }

    private SignullPrincipal authorize(SignullPrincipal subject, long roomId) {
        var current = access.requireCapability(subject, Permission.ACTION_WRITE);
        if (current.type() != SignullPrincipal.Type.OPERATOR || !ROLES.contains(current.role()))
            throw new AccessDeniedException("Manual detections are recorded by assigned proctors only");
        access.requireRoom(subject, roomId, Permission.ACTION_WRITE);
        return current;
    }

    private long session(long roomId) {
        String room = Long.toString(roomId);
        return activeRooms.list().rooms().stream().filter(r -> r.roomId().equals(room)).findFirst()
                .map(r -> Long.parseLong(r.sessionId()))
                .orElseThrow(() -> new ApiProblem(HttpStatus.CONFLICT, "SESSION_STATE_CONFLICT", "진행 중인 세션에만 사건을 넣을 수 있습니다.",
                        Map.of("reason", "NO_ACTIVE_SESSION", "roomId", room)));
    }

    /**
     * 확정 상태입니다.
     * @param sessionId 대상 세션
     * @param activeSeatLabel 확정 중인 좌석 번호. 측정 모드면 null
     */
    record State(long sessionId, String activeSeatLabel) { }

    /**
     * 처리 결과입니다.
     * @param sessionId 대상 세션
     * @param manual 처리 결과와 좌석
     */
    record Toggled(long sessionId, AnalysisEventCallbackService.ManualResult manual) { }
}
