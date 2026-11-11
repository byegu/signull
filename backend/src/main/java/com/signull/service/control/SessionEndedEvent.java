package com.signull.service.control;

/** 세션이 종료(ENDED)로 확정됐다는 사실입니다. 트랜잭션 커밋 뒤 종료 보고서 생성에 씁니다.
 * @param sessionId 종료된 세션
 */
public record SessionEndedEvent(long sessionId) { }
