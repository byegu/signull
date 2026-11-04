package com.signull.service.session;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.*;
import java.sql.*;

/**
 * 시험 상세와 세션 단독 조회가 공유하는 저장 결과입니다. 미산출 준비·분석 상태는 null로 구별합니다.
 * @param sessionId 세션 BIGINT 문자열
 * @param periodId 교시 BIGINT 문자열
 * @param roomId 고사실 BIGINT 문자열
 * @param state 저장된 세션 상태
 * @param version 저장된 자원 버전
 * @param readiness 저장된 준비 검사 결과. 미산출 시 null
 * @param configSnapshot 저장된 확정 구성 또는 null
 * @param baseline 저장된 기준선 또는 null
 * @param analysisState 인증된 수명주기 상태. 미산출 시 null
 * @param dataKind 저장된 데이터 출처, 기본값으로 추정하지 않음
 */
public record SessionView(String sessionId,String periodId,String roomId,String state,int version,
                          JsonNode readiness,JsonNode configSnapshot,JsonNode baseline,String analysisState,String dataKind) {
    /** 저장 상태를 그대로 읽습니다. 현재 방·센서 배치로 과거 snapshot을 재구성하지 않습니다.
     * @param row exam_room_session 행
     * @param json 애플리케이션 JSON 설정
     * @return 미산출 항목과 저장 항목을 구분한 응답
     * @throws SQLException 조회 컬럼을 읽을 수 없는 경우
     */
    public static SessionView fromRow(ResultSet row,ObjectMapper json) throws SQLException {
        var control=read(row.getString("control_json"),json);var lifecycle=control==null?null:control.get("lifecycle");
        boolean supported=lifecycle!=null&&lifecycle.path("schemaVersion").isIntegralNumber()&&lifecycle.path("schemaVersion").asInt()==1;
        return new SessionView(row.getString("session_id"),row.getString("period_id"),row.getString("exam_room_id"),row.getString("state"),
                row.getInt("version"),supported?lifecycle.get("readiness"):null,read(row.getString("config_snapshot"),json),read(row.getString("baseline_json"),json),supported&&lifecycle.hasNonNull("analysisState")?lifecycle.path("analysisState").asText():null,row.getString("data_kind"));
    }
    private static JsonNode read(String value,ObjectMapper json) {
        try {return value==null?null:json.readTree(value);}
        catch(JsonProcessingException error) {throw new IllegalStateException("Invalid stored session JSON",error);}
    }
}
