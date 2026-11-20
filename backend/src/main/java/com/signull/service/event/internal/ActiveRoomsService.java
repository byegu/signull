package com.signull.service.event.internal;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.signull.service.event.RoomCurrentSession;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.Timestamp;
import java.time.Clock;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HexFormat;
import java.util.List;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 분석기가 관측의 센서 ID(observer_id)를 고사실·진행 중 세션에 붙이도록 활성 고사실 목록(계약 {@code ar-1})을 만듭니다.
 * <p>대상은 {@code exam_room_session.state IN (STARTING, RUNNING, STOPPING)}이며, 사건 콜백({@link AnalysisEventCallbackService})이
 * 받는 세션 집합과 같습니다. 읽기만 하고 상태를 바꾸지 않습니다.
 * <p>시연 모드에서는 고사실마다 세션 하나를 {@link RoomCurrentSession} 규칙으로 고릅니다. 이 규칙은 감독관·본부 화면의 고사실 사건 목록과
 * 같아서, 분석기가 사건을 쓰는 세션과 화면이 읽는 세션이 어긋나지 않습니다(S15P31B104-241).
 * <p>센서는 세션 구성 스냅샷({@code config_snapshot.sensors}, READY 진입 때 {@code PreparationEvidenceService}가 저장)을 우선 쓰고,
 * 스냅샷에 센서 배열이 없을 때만 현재 {@code sensor_node}의 고사실 배치로 대신합니다.
 * <p>배치 버전도 같은 규칙입니다. 스냅샷의 {@code layoutVersion}(READY 시점에 고정된 값)을 우선 쓰고, 스냅샷에 정수 값이 없으면
 * (시연 모드로 고른 PREPARING 세션, 교시 되돌리기 후 세션 등) 현재 {@code exam_room.layout_version}을 돌려줍니다.
 * 분석기는 이 값이 null이면 자리 판정을 하지 않습니다.
 * <p>주의: 서비스 토큰은 기관 구분이 없는 기존 내부 키라 전 기관의 활성 고사실을 돌려줍니다(다른 내부 API와 같은 범위).
 */
@Service
public class ActiveRoomsService {
    private final JdbcClient jdbc;
    private final ObjectMapper json;
    private final Clock clock;
    /** 시연 모드(signull.demo.open, 기본 꺼짐. 서버 .env 의 SIGNULL_DEMO_OPEN=true). 켜면 시험 진행과 상관없이 세션이 있는 고사실마다 세션 하나를 돌려줍니다.
     * 고르는 규칙은 고사실 사건 목록과 같은 {@link RoomCurrentSession}입니다(S15P31B104-241). 운영에서는 켜지 않습니다(S15P31B104-221). */
    @Value("${signull.demo.open:false}") boolean demoOpen;

    /**
     * 시연 모드의 고사실별 세션 하나. {@code DISTINCT ON}이 고사실마다 {@link RoomCurrentSession} 순서의 첫 행을 남기므로
     * 고사실 사건 목록({@code GET /api/v1/rooms/{roomId}/events})이 고르는 세션과 같습니다. 결과는 기본과 같이 sessionId 오름차순.
     * 지금 시각은 서버 Clock 값을 {@code :now}로 넘깁니다.
     */
    private static final String DEMO_SESSIONS = """
            SELECT * FROM (SELECT DISTINCT ON (s.exam_room_id) s.session_id, s.exam_room_id, s.state, s.data_kind,
                   s.config_snapshot::text AS snapshot, s.started_at, r.layout_version AS room_layout_version
            FROM exam_room_session s JOIN exam_room r ON r.exam_room_id=s.exam_room_id
            ORDER BY s.exam_room_id, %s) picked ORDER BY session_id""".formatted(RoomCurrentSession.ORDER_KEYS);

    ActiveRoomsService(JdbcClient jdbc, ObjectMapper json, Clock clock) { this.jdbc = jdbc; this.json = json; this.clock = clock; }

    /**
     * 활성 고사실 목록 응답입니다.
     * @param version 정렬된 {@code rooms}를 JSON으로 직렬화한 sha256(16진수). 내용이 같으면 같은 값이며 {@code generatedAt}은 포함하지 않습니다
     * @param generatedAt 목록을 만든 서버 시각(ISO-8601)
     * @param rooms sessionId 오름차순 활성 고사실
     */
    public record ActiveRooms(String version, String generatedAt, List<Room> rooms) { }

    /**
     * 활성 세션이 있는 고사실 하나입니다.
     * @param sessionId 세션 ID
     * @param roomId 고사실 ID
     * @param state STARTING / RUNNING / STOPPING
     * @param dataKind LIVE / REPLAY / SYNTHETIC
     * @param layoutVersion 스냅샷의 배치 버전. 스냅샷에 없으면 현재 고사실 배치 버전({@code exam_room.layout_version})
     * @param sensors nodeUid 오름차순 센서
     * @param startedAt 시작 시각(ISO-8601). 아직 없으면 null
     */
    public record Room(String sessionId, String roomId, String state, String dataKind, Integer layoutVersion, List<Sensor> sensors, String startedAt) { }

    /**
     * 고사실 센서입니다.
     * @param nodeUid 관측의 observer_id와 같은 센서 고유 ID
     * @param enabled 배치에서 사용하는 센서인지
     */
    public record Sensor(String nodeUid, boolean enabled) { }

    /**
     * 현재 활성 고사실 목록을 만듭니다. 여러 조회가 같은 시점을 보도록 읽기 전용 트랜잭션에서 읽습니다.
     * @return 버전·생성 시각·고사실 목록
     */
    @Transactional(readOnly = true)
    public ActiveRooms list() {
        var query = demoOpen ? jdbc.sql(DEMO_SESSIONS).param("now", Timestamp.from(clock.instant())) : jdbc.sql("""
                SELECT s.session_id, s.exam_room_id, s.state, s.data_kind, s.config_snapshot::text AS snapshot, s.started_at,
                       r.layout_version AS room_layout_version
                FROM exam_room_session s JOIN exam_room r ON r.exam_room_id=s.exam_room_id
                WHERE s.state IN ('STARTING','RUNNING','STOPPING') ORDER BY s.session_id""");
        var rows = query
                .query((r, n) -> new Row(r.getLong("session_id"), r.getLong("exam_room_id"), r.getString("state"), r.getString("data_kind"),
                        r.getString("snapshot"), r.getObject("started_at", OffsetDateTime.class), r.getInt("room_layout_version")))
                .list();
        var rooms = new ArrayList<Room>();
        for (Row row : rows) {
            JsonNode snapshot = read(row.snapshot());
            JsonNode layout = snapshot.path("layoutVersion");
            // 스냅샷 값(READY 시점 고정)이 우선, 없으면 현재 고사실 배치 버전(센서와 같은 규칙)
            int layoutVersion = layout.isIntegralNumber() && layout.canConvertToInt() ? layout.intValue() : row.roomLayoutVersion();
            JsonNode snapshotSensors = snapshot.path("sensors");
            List<Sensor> sensors = snapshotSensors.isArray() ? fromSnapshot(snapshotSensors) : fromRoom(row.roomId());
            rooms.add(new Room(Long.toString(row.sessionId()), Long.toString(row.roomId()), row.state(), row.dataKind(), layoutVersion, sensors,
                    row.startedAt() == null ? null : row.startedAt().toInstant().toString()));
        }
        return new ActiveRooms(version(rooms), clock.instant().toString(), List.copyOf(rooms));
    }

    /** 스냅샷 센서는 READY 때 고른(배치에서 켠) 센서입니다. enabled가 따로 없으면 placement.enabled, 그것도 없으면 선택된 것으로 봅니다. */
    private static List<Sensor> fromSnapshot(JsonNode nodes) {
        var sensors = new ArrayList<Sensor>();
        for (JsonNode node : nodes) {
            JsonNode uid = node.path("nodeUid");
            if (!uid.isTextual() || uid.textValue().isBlank()) continue;
            JsonNode enabled = node.path("enabled").isBoolean() ? node.path("enabled") : node.path("placement").path("enabled");
            sensors.add(new Sensor(uid.textValue(), !enabled.isBoolean() || enabled.booleanValue()));
        }
        sensors.sort(Comparator.comparing(Sensor::nodeUid));
        return List.copyOf(sensors);
    }

    /** 스냅샷이 센서를 담지 않은 세션(개발용 등)은 현재 고사실 배치를 씁니다. placement_json.enabled가 true인 것만 사용 중입니다. */
    private List<Sensor> fromRoom(long roomId) {
        return jdbc.sql("""
                SELECT node_uid, COALESCE(placement_json->'enabled' = 'true'::jsonb, false) AS enabled
                FROM sensor_node WHERE exam_room_id=:room ORDER BY node_uid""").param("room", roomId)
                .query((r, n) -> new Sensor(r.getString("node_uid"), r.getBoolean("enabled"))).list();
    }

    private String version(List<Room> rooms) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(json.writeValueAsBytes(rooms)));
        } catch (JsonProcessingException | NoSuchAlgorithmException e) {
            throw new IllegalStateException("Cannot hash active rooms", e);
        }
    }
    private JsonNode read(String value) {
        if (value == null) return json.createObjectNode();
        try { return json.readTree(value); } catch (JsonProcessingException e) { throw new IllegalStateException("Invalid stored config_snapshot", e); }
    }
    private record Row(long sessionId, long roomId, String state, String dataKind, String snapshot, OffsetDateTime startedAt, int roomLayoutVersion) { }
}
