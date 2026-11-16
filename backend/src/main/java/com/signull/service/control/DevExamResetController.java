package com.signull.service.control;

import static com.signull.service.access.Permission.EXAM_READ;

import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.ApiResponse;
import com.signull.service.common.ListQuery;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 개발 서버에서 시험을 "교시 시작 전"으로 되돌리는 시험용 API입니다.
 * <p>시작·진행·종료된 세션을 준비 중으로 돌리고 확정 구성·시작/종료 시각을 지웁니다. 기준선·배치·사건 기록은 그대로 둡니다.
 * 대기 중인 시작·종료 명령은 대체(SUPERSEDED) 처리해 나중에 세션 상태를 다시 바꾸지 않게 합니다.
 * 교시·시험 상태는 교시 제어와 같은 규칙({@code LifecycleStore.aggregate})으로 다시 계산합니다.
 * <p>개발용 감독관 로그인과 같은 {@code signull.dev-proctor.enabled=true}에서만 열립니다(운영 Compose는 false).
 * 같은 시험을 볼 수 있는 기관·감독관 누구나 부를 수 있고, 그 시험의 모든 고사실에 적용됩니다.
 */
@RestController
@ConditionalOnProperty(name = "signull.dev-proctor.enabled", havingValue = "true")
public class DevExamResetController {
    /** 보안 설정이 함께 쓰는 경로입니다. */
    public static final String PATH = "/api/v1/dev/exams/{examId}/reset-start";
    private static final String ACTIVE = "('STARTING','RUNNING','STOPPING','ENDED')";
    private final JdbcClient jdbc;
    private final AccessPolicy access;
    private final LifecycleStore store;

    DevExamResetController(JdbcClient jdbc, AccessPolicy access, LifecycleStore store) {
        this.jdbc = jdbc; this.access = access; this.store = store;
    }

    /** 되돌린 세션 수를 돌려줍니다. 되돌릴 세션이 없어도 교시·시험 상태는 다시 계산합니다. */
    @PostMapping(PATH)
    @Transactional
    ApiResponse<Reset> reset(@AuthenticationPrincipal SignullPrincipal principal, @PathVariable String examId, HttpServletRequest request) {
        long exam = ListQuery.id(examId);
        access.requireExam(principal, exam, EXAM_READ);
        // 교시 제어와 같은 시험→교시→세션 순서로 잠근다
        jdbc.sql("SELECT exam_id FROM exam WHERE exam_id=:id FOR NO KEY UPDATE").param("id", exam).query(Long.class).single();
        var periods = jdbc.sql("SELECT period_id FROM exam_period WHERE exam_id=:id ORDER BY period_id FOR NO KEY UPDATE")
                .param("id", exam).query(Long.class).list();
        var sessions = jdbc.sql("""
                SELECT s.session_id FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id
                WHERE ep.exam_id=:id AND s.state IN %s ORDER BY s.session_id FOR UPDATE OF s
                """.formatted(ACTIVE)).param("id", exam).query(Long.class).list();
        if (!sessions.isEmpty()) {
            jdbc.sql("UPDATE session_control_command SET state='SUPERSEDED' WHERE session_id IN (:ids) AND state IN ('QUEUED','WAITING_ACK')")
                    .param("ids", sessions).update();
            jdbc.sql("""
                    UPDATE exam_room_session SET state='PREPARING',config_snapshot=NULL,started_at=NULL,ended_at=NULL,version=version+1
                    WHERE session_id IN (:ids)
                    """).param("ids", sessions).update();
        }
        for (long period : periods) store.aggregate(period, exam);
        return ApiResponse.of(new Reset(sessions.size()), request);
    }

    /** @param resetSessions 준비 중으로 되돌린 세션 수 */
    record Reset(int resetSessions) { }
}
