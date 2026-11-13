package com.signull.service.session;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.constraints.NotNull;
import java.util.List;

/** 세션 초안 생성 입력입니다. 출처 미지정을 기본 종류로 치환하지 않습니다. */
final class SessionModels {
    private SessionModels() { }
    record Create(@NotNull JsonNode roomIds,JsonNode dataKind) { }
    record Created(List<SessionView> sessions) { }
    record Ready(@NotNull JsonNode expectedVersion) { }
    record Reprepare(@NotNull JsonNode expectedVersion, @NotNull JsonNode reason) { }
}
