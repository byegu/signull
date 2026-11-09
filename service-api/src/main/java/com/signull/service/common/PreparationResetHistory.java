package com.signull.service.common;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.util.Map;
import org.springframework.http.HttpStatus;

/** 재준비 이력을 보존하고 기준선 접수와 분석 증거가 공유하는 버전 경계를 제공합니다. */
public final class PreparationResetHistory {
    private static final String KEY = "preparationResets";

    private PreparationResetHistory() { }

    /** 재준비 이후에 접수한 자료를 판별하는 기준 버전입니다.
     * @param control 세션의 저장된 제어 JSON
     * @return 마지막 재준비 버전. 이전 형식의 세션은 0
     */
    public static int lastVersion(JsonNode control) {
        var resets = control.get(KEY);
        if (resets == null) return 0;
        var history = resets.path("history");
        if (!resets.isObject() || !resets.path("schemaVersion").isInt()
                || resets.path("schemaVersion").intValue() != 1 || !history.isArray() || history.isEmpty()) {
            throw unsupported();
        }
        var version = history.get(history.size() - 1).path("version");
        if (!version.isInt() || version.intValue() <= 0) throw unsupported();
        return version.intValue();
    }

    /** 새 재준비의 직전 상태를 기존 이력 뒤에 추가합니다.
     * @param control 잠근 세션의 제어 JSON 사본
     * @param entry 새 버전과 감사 이력을 포함한 항목
     */
    public static void append(ObjectNode control, ObjectNode entry) {
        if (entry.path("version").asInt() <= lastVersion(control)) throw unsupported();
        if (!control.has(KEY)) control.putObject(KEY).put("schemaVersion", 1).putArray("history");
        ((ObjectNode) control.get(KEY)).withArray("history").add(entry);
    }

    private static ApiProblem unsupported() {
        return new ApiProblem(HttpStatus.CONFLICT, "SESSION_STATE_CONFLICT",
                "저장된 재준비 이력의 형식을 확인해 주세요.", Map.of("reason", "PREPARATION_HISTORY_UNSUPPORTED"));
    }
}
