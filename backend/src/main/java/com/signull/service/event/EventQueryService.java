package com.signull.service.event;

import static com.signull.service.access.Permission.EVENT_READ;
import static com.signull.service.common.BoundaryInput.*;
import static com.signull.service.event.EventQueryModels.*;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.*;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.Set;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 사건 목록·상세의 실제 DB 권한과 쿼리를 검사합니다. 목록(EVENT-01)은 사건 ID 오름차순이고, 상세(EVENT-02)와 분석 정보 공개 범위는 후속 구현입니다. */
@Service
public class EventQueryService {
    private final AccessPolicy access;
    private final AuthStore auth;
    private final JdbcClient jdbc;
    private final ObjectMapper json;
    private final java.time.Clock clock;
    EventQueryService(AccessPolicy access,AuthStore auth,JdbcClient jdbc,ObjectMapper json,java.time.Clock clock) {this.access=access;this.auth=auth;this.jdbc=jdbc;this.json=json;this.clock=clock;}
    @Transactional(readOnly=true)
    CursorPage<Summary> list(SignullPrincipal subject,long sessionId,String severity,String status,String cursor,Integer limit) {
        var principal=current(subject);access.requireSession(principal,sessionId,EVENT_READ);
        int size=limit==null?20:limit;
        if(size<1 || size>100) throw ApiProblem.invalid();
        // severity는 DB에도 enum 제약이 없으며 HIGH/SUSPICIOUS 사례가 혼재합니다. 형식만 제한합니다.
        if(severity!=null) text(severity,20);
        if(status!=null && !Set.of("OPEN","REVIEWING","RELAYED","CLOSED").contains(status)) throw ApiProblem.invalid();
        return fetchList(principal,sessionId,new Query(severity,status,cursor,size));
    }
    /** 고사실의 현재 세션({@link RoomCurrentSession}: 진행 중 → 지금 교시 → 6시간 안에 끝난 교시 → 가장 최근) 사건입니다. 시험·교시를 고르지 않은 화면이 고사실 하나를 바로 읽을 때 씁니다.
     * 시연 모드 분석기 문맥(active-rooms)도 같은 규칙으로 세션을 고르므로 분석기가 쓴 사건이 여기 보입니다.
     * 지난 시험·테스트 세션의 끝나지 않은 사건은 여기 나오지 않습니다. 지난 세션은 세션 목록(EVENT-01)으로 읽습니다. */
    @Transactional(readOnly=true)
    CursorPage<Summary> listRoom(SignullPrincipal subject,long roomId,String cursor,Integer limit) {
        var principal=current(subject);access.requireRoom(principal,roomId,EVENT_READ);
        return page("d.session_id=(SELECT s.session_id FROM exam_room_session s WHERE s.exam_room_id=:scope "+RoomCurrentSession.ORDER_BY+" LIMIT 1)",roomId,ListQuery.parse(cursor,limit,"event"),null,null);
    }
    @Transactional(readOnly=true)
    Detail detail(SignullPrincipal subject,long eventId) {
        var principal=current(subject);access.requireEvent(principal,eventId,EVENT_READ);return fetchDetail(principal,eventId);
    }
    /** 세션 권한은 {@link #list}가 확인했습니다. 사건 ID 오름차순으로 limit+1개를 읽어 다음 커서를 만듭니다. */
    CursorPage<Summary> fetchList(SignullPrincipal principal,long sessionId,Query query) {
        return page("d.session_id=:scope",sessionId,ListQuery.parse(query.cursor(),query.limit(),"event"),query.severity(),query.status());
    }
    /** 권한 확인이 끝난 범위(세션 또는 고사실)의 사건을 ID 오름차순으로 limit+1개 읽습니다. 분석 JSON은 좌석 후보와 문구만 꺼냅니다. */
    private CursorPage<Summary> page(String scope,long id,ListQuery page,String severity,String status) {
        var rows=jdbc.sql("""
                SELECT d.detection_event_id,d.session_id,s.exam_room_id,d.version,d.revision,d.severity,d.status,d.field_result,s.data_kind,
                d.first_observed_at,d.last_observed_at,d.analysis_json->'seatCandidates' AS seats,d.analysis_json->>'message' AS message
                FROM detection_event d JOIN exam_room_session s ON s.session_id=d.session_id
                WHERE %s AND d.detection_event_id>:after
                AND (CAST(:severity AS text) IS NULL OR d.severity=:severity) AND (CAST(:status AS text) IS NULL OR d.status=:status)
                ORDER BY d.detection_event_id LIMIT :limit
                """.formatted(scope)).param("scope",id).param("now",java.sql.Timestamp.from(clock.instant())).param("after",page.afterId()).param("severity",severity).param("status",status)
                .param("limit",page.limit()+1)
                .query((r,n)->new Summary(r.getString("detection_event_id"),r.getString("session_id"),r.getString("exam_room_id"),r.getString("version"),r.getInt("revision"),
                        r.getString("severity"),r.getString("status"),r.getString("field_result"),r.getString("data_kind"),
                        r.getTimestamp("first_observed_at").toInstant(),r.getTimestamp("last_observed_at").toInstant(),seats(r.getString("seats")),r.getString("message"))).list();
        return CursorPage.of(rows,page,"event",Summary::eventId);
    }
    private com.fasterxml.jackson.databind.JsonNode seats(String raw) {
        try { var node=raw==null?null:json.readTree(raw); return node==null || !node.isArray() ? null : node; }
        catch(JsonProcessingException error) { return null; }
    }
    /** 구현 지점: 현재 센서 배치가 아닌 사건의 세션 스냅샷을 사용하고 분석 원문을 그대로 노출하지 않습니다. */
    Detail fetchDetail(SignullPrincipal principal,long eventId) {throw pending("EVENT-02");}
    private SignullPrincipal current(SignullPrincipal subject) {
        var principal=access.requireCapability(subject,EVENT_READ);auth.scope(principal);return principal;
    }
}
