package com.signull.service.event;

import static com.signull.service.access.Permission.EVENT_READ;
import static com.signull.service.common.BoundaryInput.*;
import static com.signull.service.event.EventQueryModels.*;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.*;
import java.util.Set;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 사건 목록·상세의 실제 DB 권한과 쿼리를 검사합니다. 저장/조회 매핑과 분석 정보 공개 범위는 후속 구현입니다. */
@Service
public class EventQueryService {
    private final AccessPolicy access;
    private final AuthStore auth;
    EventQueryService(AccessPolicy access,AuthStore auth) {this.access=access;this.auth=auth;}
    @Transactional(readOnly=true)
    CursorPage<Summary> list(SignullPrincipal subject,long sessionId,String severity,String status,String cursor,Integer limit) {
        var principal=current(subject);access.requireSession(principal,sessionId,EVENT_READ);
        int size=limit==null?20:limit;
        if(size<1 || size>100) throw ApiProblem.invalid();
        // severity는 DB에도 enum 제약이 없으며 HIGH/SUSPICIOUS 사례가 혼재합니다. 형식만 제한합니다.
        if(severity!=null) text(severity,20);
        if(status!=null && !Set.of("OPEN","REVIEWING","RELAYED","CLOSED").contains(status)) throw ApiProblem.invalid();
        // 정렬·커서 인코딩은 후속 조회 구현에서 결정합니다. 현재는 불투명한 입력의 크기만 제한합니다.
        if(cursor!=null) text(cursor,1024);
        return fetchList(principal,sessionId,new Query(severity,status,cursor,size));
    }
    @Transactional(readOnly=true)
    Detail detail(SignullPrincipal subject,long eventId) {
        var principal=current(subject);access.requireEvent(principal,eventId,EVENT_READ);return fetchDetail(principal,eventId);
    }
    /** 구현 지점: 권한 범위 SQL·안정적 페이지 정렬·필터 귀속 커서를 적용하고 조회 후 권한을 재검사합니다. */
    CursorPage<Summary> fetchList(SignullPrincipal principal,long sessionId,Query query) {throw pending("EVENT-01");}
    /** 구현 지점: 현재 센서 배치가 아닌 사건의 세션 스냅샷을 사용하고 분석 원문을 그대로 노출하지 않습니다. */
    Detail fetchDetail(SignullPrincipal principal,long eventId) {throw pending("EVENT-02");}
    private SignullPrincipal current(SignullPrincipal subject) {
        var principal=access.requireCapability(subject,EVENT_READ);auth.scope(principal);return principal;
    }
}
