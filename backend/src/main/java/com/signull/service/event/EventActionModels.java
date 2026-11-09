package com.signull.service.event;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.constraints.NotNull;
import java.time.Instant;

/** 사건 확인 입력과 공개 이력을 분리합니다. 저장용 멱등성 metadata는 응답에 포함하지 않습니다. */
final class EventActionModels {
    private EventActionModels() { }
    record Create(@NotNull JsonNode requestId,@NotNull JsonNode actionType,@NotNull JsonNode actedAt,
                  @NotNull JsonNode actor,JsonNode recipient,JsonNode channel,JsonNode result,JsonNode note,JsonNode correctsActionId) { }
    record Actor(String operatorId,String organizationId,String name,String role) { }
    record Receipt(String actionId,Instant recordedAt,String eventStatus) { }
    record Action(String actionId,String eventId,String requestId,String actionType,String recorderOperatorId,String recorderOrganizationId,
                  Actor actor,String result,String note,String correctsActionId,Instant actedAt,Instant recordedAt) { }
}
