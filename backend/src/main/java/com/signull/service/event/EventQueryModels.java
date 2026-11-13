package com.signull.service.event;

import com.fasterxml.jackson.databind.JsonNode;
import java.time.Instant;
import java.util.List;

/** 사건 조회의 인수용 DTO 초안입니다. 원본 분석 JSON·조치 내부 메타데이터는 공개 DTO에 포함하지 않습니다. */
final class EventQueryModels {
    private EventQueryModels() { }
    record Query(String severity,String status,String cursor,int limit) { }
    /** seatCandidates는 null이면 위치 미산출, 빈 배열이면 후보 없음입니다. message는 감독관에게 보여 줄 문구(선택)입니다. */
    record Summary(String eventId,String sessionId,String roomId,String eventVersion,int revision,String severity,String status,
                   String fieldResult,String dataKind,Instant firstObservedAt,Instant lastObservedAt,JsonNode seatCandidates,String message) { }
    record SeatCandidate(String seatId,Double score) { }
    record Evidence(String code,String description) { }
    record Detail(Summary event,Integer snapshotVersion,List<SeatCandidate> locationCandidates,List<Evidence> evidence) { }
}
