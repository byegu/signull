package com.signull.service.report;

import com.fasterxml.jackson.databind.JsonNode;
import java.time.Instant;
import java.time.LocalDate;

/** 종료 보고서 API의 응답 DTO입니다. 사건 분석 원문(analysis_json)은 공개 계약이 정해질 때까지 포함하지 않습니다. */
final class ReportModels {
    private ReportModels() { }

    /** REPORT-03 응답. created=false이면 같은 원천 데이터의 기존 개정판입니다. */
    record Generated(String reportId,String sessionId,int revisionNo,String status,Instant generatedAt,boolean created) { }

    /** REPORT-01 항목. 세션의 최신 개정판 한 건과 저장 당시 요약 건수입니다. */
    record Row(String reportId,String sessionId,int revisionNo,String status,Instant generatedAt,Instant closedAt,
               String examId,String examName,LocalDate examDate,String periodId,int periodNo,String periodName,
               String roomId,String roomName,JsonNode summary) { }

    /** REPORT-02 응답. laterRecordsExist는 생성 뒤 사건·조치·센서 장애 기록이 바뀌었는지 나타냅니다. 시험·교시·고사실은 화면 제목용입니다. */
    record Detail(String reportId,String sessionId,int revisionNo,String status,Instant generatedAt,Instant closedAt,
                  String examId,String examName,LocalDate examDate,String periodId,int periodNo,String periodName,String roomId,String roomName,
                  boolean laterRecordsExist,JsonNode summary,JsonNode conditions,JsonNode events,JsonNode actions,JsonNode sensorFaults) { }
}
