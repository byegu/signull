package com.signull.service.event;

import com.fasterxml.jackson.databind.JsonNode;
import com.signull.service.auth.AuthStore;
import com.signull.service.auth.SignullPrincipal;
import java.io.IOException;
import java.util.Set;
import java.util.concurrent.CopyOnWriteArrayList;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Component;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

/**
 * 사건 실시간 전달(SSE) 연결을 들고 있다가 고사실이 맞는 연결에만 메시지를 보냅니다(docs/event-stream-sse.md).
 * <p>고사실 범위는 연결할 때 DB에서 한 번 계산합니다. 연결은 30분 뒤 닫히고 FE가 다시 연결하므로,
 * 배정이 바뀌거나 권한이 회수되면 그때 반영됩니다. 놓친 메시지는 다시 보내지 않습니다.
 * <p>ponytail: 연결을 이 서버 메모리에만 둡니다. BE를 여러 대로 늘리면 Redis pub/sub 같은 공유 채널이 필요합니다.
 */
@Component
public class EventStreamHub {
    static final long TIMEOUT_MS = 30 * 60_000L;
    private final AuthStore auth;
    private final JdbcClient jdbc;
    private final CopyOnWriteArrayList<Subscriber> subscribers = new CopyOnWriteArrayList<>();

    EventStreamHub(AuthStore auth, JdbcClient jdbc) { this.auth = auth; this.jdbc = jdbc; }

    /** 현재 DB 주체의 고사실 범위로 연결을 엽니다. 기관은 기관 전체, 담당자는 배정 고사실(본부는 담당 시험 고사실)입니다. */
    SseEmitter subscribe(SignullPrincipal subject) throws IOException {
        if (subject == null) throw new AccessDeniedException("anonymous");
        var p = auth.resolve(subject.type(), subject.subjectId());
        if (p.role() == SignullPrincipal.Role.PENDING_PROCTOR) throw new AccessDeniedException("pending proctor");
        Set<String> rooms = Set.copyOf(p.type() == SignullPrincipal.Type.ORG
                ? jdbc.sql("SELECT exam_room_id::text FROM exam_room WHERE organization_id=:org").param("org", p.organizationId()).query(String.class).list()
                : auth.scope(p).roomIds());
        var emitter = new SseEmitter(TIMEOUT_MS);
        var subscriber = new Subscriber(emitter, rooms);
        subscribers.add(subscriber);
        emitter.onCompletion(() -> subscribers.remove(subscriber));
        emitter.onTimeout(emitter::complete);
        emitter.onError(error -> subscribers.remove(subscriber));
        // 헤더와 재연결 간격을 바로 보내 프록시·브라우저가 연결을 열린 것으로 보게 한다
        emitter.send(SseEmitter.event().reconnectTime(3_000).comment("connected"));
        return emitter;
    }

    /**
     * 메시지의 event.roomId 고사실을 받는 연결에 보냅니다. 사건 저장 트랜잭션이 커밋된 뒤에 불러야 합니다.
     * @param message docs/event-stream-sse.md의 메시지 (messageId·type·event.roomId 필수)
     * @return 보낸 연결 수
     */
    public int publish(JsonNode message) {
        String room = message.path("event").path("roomId").asText();
        var event = SseEmitter.event().name(message.path("type").asText()).id(message.path("messageId").asText()).data(message.toString());
        int sent = 0;
        for (var s : subscribers) if (s.rooms().contains(room) && send(s, event)) sent++;
        return sent;
    }

    /** 프록시가 조용한 연결을 끊지 않게 20초마다 주석을 보냅니다. FE는 60초 동안 아무것도 오지 않으면 다시 연결합니다. */
    @Scheduled(fixedRate = 20_000)
    void ping() {
        var ping = SseEmitter.event().comment("ping");
        subscribers.forEach(s -> send(s, ping));
    }

    private boolean send(Subscriber s, SseEmitter.SseEventBuilder event) {
        try {
            s.emitter().send(event);
            return true;
        } catch (IOException | IllegalStateException closed) {
            subscribers.remove(s);
            return false;
        }
    }

    private record Subscriber(SseEmitter emitter, Set<String> rooms) { }
}
