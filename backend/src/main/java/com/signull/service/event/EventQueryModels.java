package com.signull.service.event;

import java.time.Instant;
import java.util.List;

/** 사건 조회의 인수용 DTO 초안입니다. 원본 분석 JSON·조치 내부 메타데이터는 공개 DTO에 포함하지 않습니다. */
final class EventQueryModels {
    private EventQueryModels() { }
    record Query(String severity,String status,String cursor,int limit) { }
    record Summary(String eventId,String sessionId,String eventVersion,int revision,String severity,String status,
                   String fieldResult,String dataKind,Instant firstObservedAt,Instant lastObservedAt) { }
    record SeatCandidate(String seatId,Double score) { }
    record Evidence(String code,String description) { }
    record Detail(Summary event,Integer snapshotVersion,List<SeatCandidate> locationCandidates,List<Evidence> evidence) { }
}
