package com.signull.service.period;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.constraints.NotNull;

/** 제어 명령의 입력만 정의합니다. ACK/접수 영수증과 상태 전이는 계약 확정 후 별도로 제공합니다. */
final class PeriodControlModels {
    private PeriodControlModels() { }
    record Start(@NotNull JsonNode commandId) { }
    record Stop(@NotNull JsonNode commandId,JsonNode reason) { }
    enum Operation { START, STOP }
}
