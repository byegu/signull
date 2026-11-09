package com.signull.service.session;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.constraints.NotNull;
import java.util.UUID;

/** 사전 탐지 테스트 명령의 입력·반환 틀입니다. TEST는 시험 데이터 출처(dataKind)와 다른 실행 모드입니다. */
final class DetectionTestModels {
    private DetectionTestModels() { }
    record Command(@NotNull JsonNode commandId) { }
    record Accepted(String sessionId,UUID commandId,String mode,String state) { }
}
