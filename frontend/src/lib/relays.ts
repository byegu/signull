import { eventActions, isRelay, relayText, roomEvents, type FieldResult } from '../api/hq';

/** 본부가 감독관에게 보낸 현장 전달 한 건(사건마다 마지막 전달). 전달 뒤 감독관의 확인·현장 결과를 붙인다 */
export interface Relay {
  eventId: string;
  roomId: string;
  text: string;
  relayedAt: string;
  /** 전달 뒤 보낸 현장 결과. 없으면 응답 전 */
  result: FieldResult | null;
  respondedAt: string | null;
  ackedAt: string | null;
}

/**
 * 배정 고사실 사건의 조치 이력에서 본부 전달을 모은다. 최근 전달이 위.
 * ponytail: 사건 수만큼 이력을 읽는다. 사건이 많아지면 서버가 전달 목록을 한 번에 주게 바꾼다
 */
export async function loadRelays(roomIds: string[], signal: AbortSignal): Promise<Relay[]> {
  const events = (await Promise.all(roomIds.map((roomId) => roomEvents(roomId, signal)))).flat();
  const relays = await Promise.all(events.map(async (event): Promise<Relay | null> => {
    const actions = await eventActions(event.eventId, signal);
    const relay = actions.filter(isRelay).at(-1);
    if (!relay) return null;
    // 서버는 조치를 기록 순서(actionId 오름차순)로 준다. 기기마다 다른 actedAt 시계로 순서를 정하지 않는다
    const after = actions.slice(actions.lastIndexOf(relay));
    const field = after.filter((a) => a.actionType === 'FIELD_RESULT').at(-1);
    const ack = after.filter((a) => a.actionType === 'PROCTOR_ACK').at(-1);
    return {
      eventId: event.eventId, roomId: event.roomId, text: relayText(relay.note), relayedAt: relay.actedAt,
      result: (field?.result as FieldResult | undefined) ?? null, respondedAt: field?.actedAt ?? null, ackedAt: ack?.actedAt ?? null,
    };
  }));
  return relays.filter((r): r is Relay => r !== null).sort((a, b) => b.relayedAt.localeCompare(a.relayedAt));
}
