package com.signull.service.event;

/**
 * 고사실 하나의 "현재 세션"을 고르는 단일 SQL 정렬 규칙입니다(S15P31B104-241).
 * <p>감독관·본부 실시간 탐지 화면이 읽는 고사실 사건 목록({@code GET /api/v1/rooms/{roomId}/events}, {@link EventQueryService})과
 * 시연 모드에서 분석기가 받는 활성 고사실 목록({@code ActiveRoomsService})이 이 규칙 하나를 함께 씁니다.
 * 그래서 분석기가 사건을 쓰는 세션과 화면이 읽는 세션이 언제나 같습니다. 두 곳이 서로 다른 정렬을 쓰면
 * 진행 중 세션이 없는 고사실에서 사건이 화면에 보이지 않습니다(docs/problem/LR-13-session-pick.md).
 * <p>순서(docs/event-stream-sse.md, S15P31B104-217): 진행 중(STARTING·RUNNING·STOPPING) 세션 → 끝나지 않았고 지금이 교시 예정 시간 안인 세션
 * → 6시간 안에 끝난 세션 → 끝난 시각이 최근인 세션 → session_id 큰 세션.
 * 마지막 두 단계(대체 순서)는 문서의 "가장 최근 세션"을 구현한 것으로, 끝난 세션이 하나라도 있으면 끝나지 않은 세션보다 앞섭니다.
 * <p>사용 조건: 세션 테이블 별칭은 {@code s}, 지금 시각은 서버 {@code Clock} 값을 {@code :now} 파라미터(timestamp)로 넘깁니다.
 * DB의 {@code now()}·{@code CURRENT_DATE}를 쓰지 않아 두 경로가 같은 시각 기준으로 판단합니다.
 * <p>{@code EventStore.CURRENT_SESSION_ORDER}(세션을 지정하지 않은 개발용 사건 발행의 저장 순서)는 문서상 다른 규칙이라 여기에 포함하지 않습니다.
 */
public final class RoomCurrentSession {
    /** {@code ORDER BY} 없이 정렬 키만 담은 조각입니다. {@code DISTINCT ON (s.exam_room_id)}처럼 앞에 키를 더 붙일 때 씁니다. */
    public static final String ORDER_KEYS = "s.state IN ('STARTING','RUNNING','STOPPING') DESC, "
            + "(s.state <> 'ENDED' AND EXISTS(SELECT 1 FROM exam_period cp WHERE cp.period_id=s.period_id AND CAST(:now AS timestamptz) >= cp.scheduled_start AND CAST(:now AS timestamptz) < cp.scheduled_end)) DESC, "
            + "(s.ended_at > CAST(:now AS timestamptz) - interval '6 hours') DESC NULLS LAST, s.ended_at DESC NULLS LAST, s.session_id DESC";
    /** 고사실 하나로 좁힌 쿼리 끝에 붙이는 {@code ORDER BY} 절입니다. 첫 행이 현재 세션입니다. */
    public static final String ORDER_BY = "ORDER BY " + ORDER_KEYS;

    private RoomCurrentSession() { }
}
