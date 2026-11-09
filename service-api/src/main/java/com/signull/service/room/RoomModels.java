package com.signull.service.room;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.constraints.*;
import java.time.Instant;
import java.util.List;

/** 현재 편집용 고사실 계약입니다. 운영 중 화면은 이 배치가 아닌 세션 snapshot을 사용해야 합니다. */
final class RoomModels {
    private RoomModels() { }
    record Create(@NotBlank @Size(max=100) String name,@NotNull JsonNode layout) { }
    record Save(@NotNull @Min(0) Integer expectedVersion,@NotNull JsonNode layout,@NotNull Boolean confirmed) { }
    record Saved(String roomId,int layoutVersion,boolean confirmed) { }
    record Summary(String roomId,String name,int layoutVersion,boolean confirmed) { }
    record Sensor(String nodeId,String nodeUid,String label,String status,Instant heartbeatAt,Instant observedAt) { }
    record Detail(String roomId,String name,int layoutVersion,boolean confirmed,JsonNode layout,String scanStatus,List<Sensor> sensors) { }
    /**
     * 영상 등록 점군입니다. 분석 서버(ai/layout-api video.room_cloud) 출력과 같은 모양이며 positions·colors는 JSON에서 base64입니다.
     * 화면 배경용이라 세션 snapshot·분석 입력에 쓰지 않습니다.
     */
    record Cloud(@NotNull @Min(1) @Max(MAX_CLOUD_POINTS) Integer count,@NotNull byte[] positions,@NotNull byte[] colors,@Size(min=2,max=2) List<Double> board) { }
    /** 점 하나 9바이트라 약 4.5MB입니다. 분석 서버 출력(1MB 남짓)보다 넉넉하게 둔 상한입니다. */
    static final int MAX_CLOUD_POINTS=500_000;
}
