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
}
