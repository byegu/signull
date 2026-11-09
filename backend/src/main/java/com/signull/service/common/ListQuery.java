package com.signull.service.common;

import java.nio.charset.StandardCharsets;
import java.util.Base64;

/** 안정적인 ID 오름차순 목록의 커서입니다. 커서는 권한이 아니며 SQL 범위를 별도로 제한합니다.
 * @param afterId 마지막으로 본 ID, 최초 요청은 0
 * @param limit 페이지 크기
 */
public record ListQuery(long afterId,int limit) {
    /** 경로 ID를 정밀도 손실 없이 파싱합니다.
     * @param value 양의 BIGINT 문자열
     * @return 양의 ID
     */
    public static long id(String value) {
        try {
            if(value==null || !value.matches("[1-9][0-9]{0,18}")) throw ApiProblem.invalid();
            return Long.parseLong(value);
        } catch(NumberFormatException error) { throw ApiProblem.invalid(); }
    }
    /** 버전·자원 종류·ID 커서를 확인합니다.
     * @param cursor URL-safe 커서, 생략 가능
     * @param limit 요청 크기, 생략 시20/최대100
     * @param resource 커서 자원 구분
     * @return 검증된 목록 조건
     */
    public static ListQuery parse(String cursor,Integer limit,String resource) {
        int size=limit==null ? 20 : limit;
        if(size<1 || size>100) throw ApiProblem.invalid();
        if(cursor==null) return new ListQuery(0,size);
        try {
            if(cursor.length()>128) throw ApiProblem.invalid();
            var value=new String(Base64.getUrlDecoder().decode(cursor),StandardCharsets.UTF_8);
            var prefix="v1:"+resource+":";
            if(!value.startsWith(prefix)) throw ApiProblem.invalid();
            long after=id(value.substring(prefix.length()));
            if(!encode(resource,after).equals(cursor)) throw ApiProblem.invalid();
            return new ListQuery(after,size);
        } catch(IllegalArgumentException error) { throw ApiProblem.invalid(); }
    }
    /** 다음 페이지 커서를 만듭니다.
     * @param resource 자원 종류
     * @param id 마지막 ID
     * @return URL-safe 커서
     */
    public static String encode(String resource,long id) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(("v1:"+resource+":"+id).getBytes(StandardCharsets.UTF_8));
    }
}
