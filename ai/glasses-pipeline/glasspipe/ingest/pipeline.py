"""MQTT 메시지 1개 → 검증·정규화·정렬·중복 제거·라우팅 → 관측 버퍼. MQTT 클라이언트와 분리해 재생·시험에 그대로 쓴다.

처리 순서(줄 단위): 줄 키 겹침 → 정규화·검사(개인정보·수신기·토큰·시각) → 정확한 반복 → 고사실 라우팅 →
시계 정렬 → backlog(t_server − t_host) 판정 → 버퍼(늦음 판정 포함).
잘못된 입력은 이유별로 세고 버린다. 처리 중 예외는 메시지 단위로 잡아 `internal_error` 로 센다(프로세스 유지).
로그에는 토큰·관측 값을 남기지 않는다.
"""
from __future__ import annotations

import json
import logging
import threading
from collections import Counter

from ..contract.errors import InputRejected, RejectReason
from ..contract.interfaces import ContextProvider
from ..contract.types import Observation
from .buffer import ObservationStore
from .clock import ClockAligner
from .config import IngestConfig
from .dedup import BatchDedup, ExactDup, LineDedup
from .parse import LineNormalizer, SyncSample, decode_json, parse_topic, parse_up

log = logging.getLogger("glasspipe.ingest")

PARSE_ERROR_REASONS = frozenset({RejectReason.BAD_JSON, RejectReason.BAD_VERSION, RejectReason.BAD_ENVELOPE,
                                 RejectReason.BAD_DATA_KIND, RejectReason.TOPIC_PAYLOAD_MISMATCH,
                                 RejectReason.UNKNOWN_TOPIC, RejectReason.BAD_ITEM, RejectReason.BAD_TIME,
                                 RejectReason.BAD_TOKEN, RejectReason.BAD_RECEIVER, RejectReason.FORBIDDEN_KEY})


class IngestCounters:
    """스레드 안전 계수. 키는 RejectReason 값 또는 아래 이름."""

    def __init__(self):
        self._c: Counter = Counter()
        self._lock = threading.Lock()
        self.last_obs_ms: int | None = None
        self.last_message_server_ms: int | None = None

    def inc(self, key, n: int = 1) -> None:
        if n:
            k = key.value if isinstance(key, RejectReason) else key
            with self._lock:
                self._c[k] += n

    def get(self, key) -> int:
        k = key.value if isinstance(key, RejectReason) else key
        with self._lock:
            return self._c.get(k, 0)

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._c)


class GatewayLog:
    """게이트웨이별 수신 현황(운영 로그용). 실측 때 노트북 운영 로그의 gateway_id·gw_boot_id·seq 와 맞춰 본다.

    - 바뀐 것만 즉시 남긴다: 새 (게이트웨이, gw_boot_id) 첫 묶음, status online/offline 변화, seq 빈칸(누락).
    - `report()` 는 직전 호출 이후의 묶음·줄·받은 관측·거부 사유와 수신기별 받은 관측 수를 돌려주고 구간 값을 비운다.
      offline 이 된 뒤 IDLE_MS 동안 아무것도 오지 않은 게이트웨이는 빼서, 끝난 실측의 노트북 줄이 요약을 채우지 않게 한다.
      다시 묶음·상태가 오면 다시 나온다.
    수집 작업 스레드가 쓰고 엔진 스레드가 `report()` 로 읽으므로 잠금으로 보호한다. 관측 값·토큰은 담지 않는다.
    """

    MAX_GATEWAYS = 256
    IDLE_MS = 10 * 60 * 1000

    def __init__(self):
        self._lock = threading.Lock()
        self._gw: dict[str, dict] = {}

    def _get(self, gateway: str) -> dict:
        g = self._gw.get(gateway)
        if g is None:
            if len(self._gw) >= self.MAX_GATEWAYS:   # 흉내 낸 게이트웨이 ID 로 무한히 늘지 않게
                self._gw.pop(next(iter(self._gw)))
            g = self._gw[gateway] = {"state": None, "boot": None, "seq": None, "data_kind": None, "record_file": None,
                                     "last_ms": None, "seen_ms": None, "total_batches": 0, "total_obs": 0, "missing_total": 0,
                                     "batches": 0, "items": 0, "obs": 0, "missing": 0, "rejected": Counter(),
                                     "receivers": Counter(), "lags": []}
        return g

    def status(self, gateway: str, state: str, t_server_ms: int) -> None:
        with self._lock:
            g = self._get(gateway)
            old, g["state"], g["seen_ms"] = g["state"], state, t_server_ms
        if old != state:
            _event(logging.INFO if state == "online" else logging.WARNING, "gateway_status",
                   gateway_id=gateway, state=state, previous=old)

    def batch(self, b, missing: int, t_server_ms: int) -> None:
        with self._lock:
            g = self._get(b.gateway_id)
            new_boot = g["boot"] != b.gw_boot_id
            g.update(boot=b.gw_boot_id, seq=b.seq, data_kind=b.data_kind.value, record_file=b.record_file,
                     last_ms=t_server_ms, seen_ms=t_server_ms)
            g["batches"] += 1
            g["total_batches"] += 1
            g["items"] += len(b.items)
            g["missing"] += missing
            g["missing_total"] += missing
        if new_boot:
            _event(logging.INFO, "gateway_session", gateway_id=b.gateway_id, gw_boot_id=b.gw_boot_id, seq=b.seq,
                   data_kind=b.data_kind.value, record_file=b.record_file, record_from=b.record_from)
        if missing:
            _event(logging.WARNING, "gateway_seq_gap", gateway_id=b.gateway_id, gw_boot_id=b.gw_boot_id, seq=b.seq,
                   missing=missing)

    MAX_LAGS = 5000

    def accepted(self, gateway: str, receiver: str, lag_ms: int | None = None) -> None:
        with self._lock:
            g = self._get(gateway)
            g["obs"] += 1
            g["total_obs"] += 1
            g["receivers"][receiver] += 1
            if lag_ms is not None:
                lags = g["lags"]
                if len(lags) < self.MAX_LAGS:
                    lags.append(lag_ms)
                else:   # 구간 안에서 고르게 남도록 덮어쓴다(근사)
                    lags[g["obs"] % self.MAX_LAGS] = lag_ms

    def rejected(self, gateway: str, reason: str) -> None:
        with self._lock:
            self._get(gateway)["rejected"][reason] += 1

    def report(self, now_ms: int) -> list[dict]:
        out = []
        with self._lock:
            for gid, g in self._gw.items():
                idle = (g["state"] == "offline" and not (g["batches"] or g["rejected"])
                        and g["seen_ms"] is not None and now_ms - g["seen_ms"] > self.IDLE_MS)
                if idle:
                    continue
                out.append({"gateway_id": gid, "state": g["state"], "gw_boot_id": g["boot"], "last_seq": g["seq"],
                            "data_kind": g["data_kind"], "record_file": g["record_file"],
                            "last_batch_age_s": None if g["last_ms"] is None else round((now_ms - g["last_ms"]) / 1000, 1),
                            "batches": g["batches"], "items": g["items"], "obs_accepted": g["obs"],
                            "missing_batches": g["missing"], "rejected": dict(g["rejected"]),
                            "receivers": dict(g["receivers"]), "total_batches": g["total_batches"],
                            "total_obs": g["total_obs"], "total_missing": g["missing_total"],
                            "ingest_lag_ms": _pct(g["lags"])})
                g.update(batches=0, items=0, obs=0, missing=0, rejected=Counter(), receivers=Counter(), lags=[])
        return out


def _pct(values: list) -> dict:
    """수집 지연(t_server − t_host, ms) 분포. 노트북·서버 시계 차이가 그대로 들어간다(시계 보정 전 값)."""
    if not values:
        return {"p50": None, "p95": None, "max": None, "n": 0}
    s = sorted(values)
    return {"p50": s[len(s) // 2], "p95": s[min(len(s) - 1, int(len(s) * 0.95))], "max": s[-1], "n": len(s)}


def _event(level: int, event: str, **fields) -> None:
    log.log(level, json.dumps({"event": event, **fields}, ensure_ascii=False, default=str))


class Ingestor:
    """수집 핵심 처리기. `handle_message` 는 한 스레드(수집 작업 스레드)에서만 부른다. 읽기 API 는 버퍼가 잠금으로 보호."""

    def __init__(self, cfg: IngestConfig, context: ContextProvider, counters: IngestCounters | None = None):
        self.cfg = cfg
        self.context = context
        self.counters = counters or IngestCounters()
        self.store = ObservationStore(cfg.buffer_ms, cfg.lateness_ms, cfg.max_sources_per_room,
                                      cfg.max_obs_per_source, cfg.max_total_obs)
        self.clock = ClockAligner()
        self.batches = BatchDedup(cfg.dedup_boot_keys)
        self.lines = LineDedup(cfg.dedup_files)
        self.exact = ExactDup()
        self.norm = LineNormalizer()
        self.gateway_state: dict[str, str] = {}
        self.gateways = GatewayLog()
        self._last_obs_per_rx: dict = {}

    def _reject(self, reason: RejectReason) -> None:
        self.counters.inc(reason)
        if reason in PARSE_ERROR_REASONS:
            self.counters.inc("parse_errors")

    def handle_message(self, topic: str, payload, t_server_ms: int) -> int:
        """MQTT 메시지 1개 처리 → 버퍼에 넣은 관측 수. 예외를 밖으로 내지 않는다."""
        self.counters.inc("messages_in")
        self.counters.last_message_server_ms = t_server_ms
        try:
            return self._handle(topic, payload, t_server_ms)
        except InputRejected as e:
            self._reject(e.reason)
            log.debug("묶음 버림 reason=%s", e.reason.value)
            return 0
        except Exception:  # 한 메시지 오류로 수집이 멈추지 않게 한다
            self.counters.inc(RejectReason.INTERNAL_ERROR)
            log.exception("수집 처리 오류(메시지 버림)")
            return 0

    def _handle(self, topic: str, payload, t_server_ms: int) -> int:
        parsed = parse_topic(topic)
        if parsed is None or parsed[0] != self.cfg.env:
            raise InputRejected(RejectReason.UNKNOWN_TOPIC)
        _, gateway, kind = parsed
        data = decode_json(payload)
        if kind == "status":
            if data.get("gateway_id") != gateway:
                raise InputRejected(RejectReason.TOPIC_PAYLOAD_MISMATCH)
            state = data.get("state") if data.get("state") in ("online", "offline") else "unknown"
            self.gateway_state[gateway] = state
            self.counters.inc(f"status_{state}")
            self.gateways.status(gateway, state, t_server_ms)
            return 0
        try:
            b = parse_up(gateway, data)
        except InputRejected as e:
            self.gateways.rejected(gateway, e.reason.value)
            raise
        new, missing = self.batches.check(b.gateway_id, b.gw_boot_id, b.seq)
        if not new:
            self.gateways.rejected(gateway, RejectReason.DUPLICATE_BATCH.value)
            raise InputRejected(RejectReason.DUPLICATE_BATCH)
        self.counters.inc("batches_in")
        self.counters.inc("missing_batches", missing)
        self.gateways.batch(b, missing, t_server_ms)
        accepted = 0
        for i, item in enumerate(b.items):
            self.counters.inc("items_in")
            line_no = b.record_from + i
            if self.lines.seen(b.gateway_id, b.record_file, line_no):
                self._reject(RejectReason.DUPLICATE_LINE)
                self.gateways.rejected(b.gateway_id, RejectReason.DUPLICATE_LINE.value)
                continue
            try:
                accepted += self._line(b, item, t_server_ms)
            except InputRejected as e:
                self._reject(e.reason)
                self.gateways.rejected(b.gateway_id, e.reason.value)
        self.lines.mark(b.gateway_id, b.record_file, b.record_from, b.record_from + len(b.items))
        self.counters.inc("prune_dropped", self.store.prune())
        return accepted

    def _line(self, b, item, t_server_ms: int) -> int:
        r = self.norm.normalize(item)
        if r is None:
            return 0
        if isinstance(r, SyncSample):
            self.clock.add_sync(r.receiver_id, r.boot_id, r.t_dev_ms, r.t_ref_ms)
            self.counters.inc("sync_samples")
            return 0
        if self.exact.is_dup(r):
            raise InputRejected(RejectReason.EXACT_DUP)
        room = self.context.resolve(r["receiver_id"], b.gateway_id)
        if room is None:
            raise InputRejected(RejectReason.UNKNOWN_RECEIVER)
        t_obs, src = self.clock.align(r["receiver_id"], r["boot_id"], r["t_rx_dev_ms"], r["t_host_ms"])
        lag = self.cfg.max_lag_ms
        if lag is not None and t_server_ms - r["t_host_ms"] > lag:
            raise InputRejected(RejectReason.STALE_BACKLOG)
        o = Observation(
            receiver_id=r["receiver_id"], src_key=r["src_key"], t_host_ms=r["t_host_ms"], t_obs_ms=t_obs,
            t_server_ms=t_server_ms, clock_source=src, gateway_id=b.gateway_id, data_kind=b.data_kind,
            boot_id=r["boot_id"], t_rx_dev_ms=r["t_rx_dev_ms"], rssi_dbm=r["rssi_dbm"], pdu_type=r["pdu_type"],
            company_id=r["company_id"], service_uuids=r["service_uuids"], tx_power_dbm=r["tx_power_dbm"],
            addr_kind=r["addr_kind"], adv_props=r["adv_props"], adv_len=r["adv_len"], ad_types=r["ad_types"],
            flags=r["flags"], mfg_len=r["mfg_len"], primary_phy=r["primary_phy"],
            secondary_phy=r["secondary_phy"], channel=r["channel"], name_pattern_id=r["name_pattern_id"],
            session_id=room.session_id, room_id=room.room_id)
        key = (o.receiver_id, o.boot_id)
        prev = self._last_obs_per_rx.get(key)
        if prev is not None and t_obs < prev:
            self.counters.inc("out_of_order")
        else:
            self._last_obs_per_rx[key] = t_obs
            if len(self._last_obs_per_rx) > 4096:
                self._last_obs_per_rx.pop(next(iter(self._last_obs_per_rx)))
        late, evicted = self.store.add(o)
        if late:
            self.counters.inc("late_obs")
        if evicted:
            self.counters.inc(RejectReason.SOURCE_LIMIT, evicted)
        self.counters.inc("obs_accepted")
        self.gateways.accepted(b.gateway_id, o.receiver_id, t_server_ms - r["t_host_ms"])
        last = self.counters.last_obs_ms
        self.counters.last_obs_ms = t_obs if last is None else max(last, t_obs)
        return 1
