package com.signull.service.event;

import static com.signull.service.access.Permission.EVENT_READ;

import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.ApiResponse;
import com.signull.service.common.ListQuery;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;

/**
 * 개발 서버에서 한 세션(교시 × 고사실)의 탐지 사건을 모두 지우는 시험용 API입니다.
 * <p>같은 신호가 몇 분마다 다시 쌓이는 실측 중에 화면을 비우고 다시 보기 위한 기능입니다.
 * 지우는 것은 그 세션의 {@code detection_event}와 거기에 달린 {@code event_action}(확인·전달·현장 결과·정정)뿐입니다.
 * <p>지우지 않는 것: 게이트웨이가 올린 원본 신호({@code sensor_ingest_batch}·{@code sensor_ingest_message} — 분석 학습에 씁니다),
 * 센서 장애 기록, 종료 보고서, 세션·교시 상태, 좌석 배치. 세션을 "시작 전"으로 되돌리는 것은
 * {@link com.signull.service.control.DevExamResetController}이며 이 API는 상태를 건드리지 않습니다.
 * <p>지운 사건은 되살릴 수 없습니다. 개발용 감독관 로그인과 같은 {@code signull.dev-proctor.enabled=true}에서만
 * 열립니다(운영 Compose는 false). 그 세션을 볼 수 있는 기관·담당자만 부를 수 있습니다.
 */
@RestController
@ConditionalOnProperty(name = "signull.dev-proctor.enabled", havingValue = "true")
public class DevSessionEventsController {
    /** 보안 설정이 함께 쓰는 경로입니다. */
    public static final String PATH = "/api/v1/dev/sessions/{sessionId}/events";
    private final JdbcClient jdbc;
    private final AccessPolicy access;

    DevSessionEventsController(JdbcClient jdbc, AccessPolicy access) {
        this.jdbc = jdbc; this.access = access;
    }

    /** 지운 사건 수와 조치 수를 돌려줍니다. 지울 사건이 없으면 0을 돌려주고 아무것도 바꾸지 않습니다. */
    @DeleteMapping(PATH)
    @Transactional
    ApiResponse<Cleared> clear(@AuthenticationPrincipal SignullPrincipal principal, @PathVariable String sessionId, HttpServletRequest request) {
        long session = ListQuery.id(sessionId);
        access.requireSession(principal, session, EVENT_READ);
        // 지울 사건을 먼저 잠근다. 분석기가 같은 세션에 사건을 갱신하는 중이면 그 갱신을 기다린다
        var events = jdbc.sql("SELECT detection_event_id FROM detection_event WHERE session_id=:id ORDER BY detection_event_id FOR UPDATE")
                .param("id", session).query(Long.class).list();
        if (events.isEmpty()) return ApiResponse.of(new Cleared(0, 0), request);
        // 조치를 한 문장으로 지운다. 정정(corrects_action_id)이 같은 사건의 다른 조치를 가리켜도 함께 지워진다
        int actions = jdbc.sql("DELETE FROM event_action WHERE detection_event_id IN (:ids)").param("ids", events).update();
        int deleted = jdbc.sql("DELETE FROM detection_event WHERE detection_event_id IN (:ids)").param("ids", events).update();
        return ApiResponse.of(new Cleared(deleted, actions), request);
    }

    /**
     * @param deletedEvents 지운 탐지 사건 수
     * @param deletedActions 지운 조치 기록 수
     */
    record Cleared(int deletedEvents, int deletedActions) { }
}
