package com.signull.service.common;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.Map;
import java.util.UUID;
import org.springframework.http.HttpStatus;

/** 미구현 업무 경계의 입력 형식을 검증합니다. 장비 정책·명령 접수·업무 상태를 결정하지 않습니다. */
public final class BoundaryInput {
    private BoundaryInput() { }
    /** JSON 문자열만 수락합니다.
     * @param value 입력 노드
     * @param max 최대 문자 수
     * @return 원문 문자열
     */
    public static String text(JsonNode value,int max) {
        if(value==null || !value.isTextual()) throw ApiProblem.invalid();
        return text(value.textValue(),max);
    }
    /** 쿼리 문자열의 공백·길이·NUL을 검사합니다.
     * @param value 입력 문자열
     * @param max 최대 문자 수
     * @return 원문 문자열
     */
    public static String text(String value,int max) {
        if(value==null || value.isBlank() || value.length()>max || value.indexOf(0)>=0) throw ApiProblem.invalid();
        return value;
    }
    /** JSON 문자열인 양의 BIGINT ID를 검증합니다.
     * @param value 입력 노드
     * @return DB ID
     */
    public static long id(JsonNode value) {return ListQuery.id(text(value,19));}
    /** 축약되지 않은 UUID 문자열을 검증합니다. 멱등 접수는 후속 구현입니다.
     * @param value 입력 노드
     * @return 명령 식별자
     */
    public static UUID command(JsonNode value) {
        String raw=text(value,36);
        try {var id=UUID.fromString(raw);if(!id.toString().equalsIgnoreCase(raw)) throw ApiProblem.invalid();return id;}
        catch(IllegalArgumentException error) {throw ApiProblem.invalid();}
    }
    /** 세션의 INTEGER 버전 형식을 검증합니다. DB 버전 비교는 변경 트랜잭션의 책임입니다.
     * @param value 입력 노드
     * @return 0 이상의 버전
     */
    public static int version(JsonNode value) {
        if(value==null || !value.isIntegralNumber() || !value.canConvertToInt() || value.intValue()<0) throw ApiProblem.invalid();
        return value.intValue();
    }
    /** 작업을 접수한 것처럼 응답하지 않고 안전하게 실패합니다.
     * @param feature 명세 기능 ID
     * @return 공통 501 오류
     */
    public static ApiProblem pending(String feature) {
        return new ApiProblem(HttpStatus.NOT_IMPLEMENTED,"FEATURE_NOT_IMPLEMENTED","API 입력·권한 경계만 준비되어 있으며 실제 기능은 아직 연결되지 않았습니다.",Map.of("feature",feature));
    }
}
