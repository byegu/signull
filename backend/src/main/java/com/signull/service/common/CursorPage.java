package com.signull.service.common;

import java.util.List;
import java.util.function.Function;

/** 목록 계약입니다.
 * @param items 현재 페이지
 * @param nextCursor 후속 페이지가 없으면 null
 * @param <T> 목록 항목
 */
public record CursorPage<T>(List<T> items,String nextCursor) {
    /** 한 항목을 더 조회한 결과에서 다음 페이지 존재 여부를 계산합니다.
     * @param fetched 최대 limit+1개 조회 결과
     * @param query 목록 조건
     * @param resource 자원 구분
     * @param id 항목의 실제 DB ID
     * @param <T> 항목 타입
     * @return 응답 페이지
     */
    public static <T> CursorPage<T> of(List<T> fetched,ListQuery query,String resource,Function<T,String> id) {
        boolean more=fetched.size()>query.limit();
        var items=List.copyOf(fetched.subList(0,Math.min(fetched.size(),query.limit())));
        String next=more ? ListQuery.encode(resource,Long.parseLong(id.apply(items.getLast()))) : null;
        return new CursorPage<>(items,next);
    }
}
