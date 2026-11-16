"""분석기를 같은 프로세스에서 조립해 돌리는 도우미.

공개 진입점만 쓴다:
- `glasspipe.config.GlasspipeConfig`(설정), `glasspipe.app.Engine`·`Components`(조립, "시험은 가짜로 바꿔 넣는다"),
  `Engine.tick()`(메인 루프 1회, app 문서상 시험용 진입점), `Engine.readiness()/health()/status()`(= /readyz /healthz /status 본문).
- 수집부는 실제 I1 `MqttObservationSource` 를 쓰되 `client_factory` 공개 인자로 루프백 클라이언트를 넣는다(브로커 없이 MQTT 메시지 전달).
- 탐지기는 기본(번들) 또는 계약 Protocol 만 따르는 `fixtures.fakes.ScriptedDetector`.
- 트랙·위치·sink·문맥은 각 세션의 기본 구현(`app.default_components()`)을 그대로 쓴다.

알려진 결합(최소): 한 틱의 탐지 작업이 끝났는지 알기 위해 `Engine._jobs`(큐 길이)와 `Engine._job_started` 를 읽는다.
공개 상태(`status().processing.detect_queue_depth`)만으로는 "처리 중" 여부를 알 수 없어서다.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from fixtures import synth

SESSION, ROOM = "101", "27"
SENSORS = ["OBS-S1", "OBS-S2", "OBS-S3", "OBS-S4"]
# 2×2 교실(합성). 자리 P1..P4, 수신기는 네 모서리.
SENSOR_XY = {"OBS-S1": (0.0, 0.0), "OBS-S2": (4.0, 0.0), "OBS-S3": (0.0, 4.0), "OBS-S4": (4.0, 4.0)}
SEATS = [{"fp_seat_id": "P1", "layout_seat_id": "seat-p1", "label": "1", "xy": (1.0, 1.0)},
         {"fp_seat_id": "P2", "layout_seat_id": "seat-p2", "label": "2", "xy": (3.0, 1.0)},
         {"fp_seat_id": "P3", "layout_seat_id": "seat-p3", "label": "3", "xy": (1.0, 3.0)},
         {"fp_seat_id": "P4", "layout_seat_id": "seat-p4", "label": "4", "xy": (3.0, 3.0)}]
FPMAP_ID = "v1-synth-grid4"
LAYOUT_VERSION = 1


def seat_xy(fp_seat_id: str):
    return next(s["xy"] for s in SEATS if s["fp_seat_id"] == fp_seat_id)


def rssi_at(fp_seat_id: str, sensors=SENSOR_XY):
    return synth.seat_rssi(seat_xy(fp_seat_id), sensors)


class LoopbackClient:
    """paho 2.x 콜백 이름·인자를 흉내 내는 클라이언트. connect 즉시 성공, 구독 즉시 승인."""

    def __init__(self):
        self.on_connect = self.on_disconnect = self.on_message = self.on_subscribe = None
        self.subscribed = []
        self._loop = False

    def connect_async(self, host, port, keepalive=60, **kw):
        self.args = (host, port, keepalive)

    def loop_start(self):
        self._loop = True
        self.on_connect(self, None, SimpleNamespace(session_present=False), SimpleNamespace(is_failure=False), None)

    def loop_stop(self):
        self._loop = False

    def disconnect(self):
        if self.on_disconnect:
            self.on_disconnect(self, None, None, "client_disconnect", None)

    def subscribe(self, topics):
        self.subscribed.extend(t for t, _ in topics)
        if self.on_subscribe:
            self.on_subscribe(self, None, 1, [SimpleNamespace(is_failure=False) for _ in topics], None)

    def deliver(self, topic: str, payload: bytes):
        self.on_message(self, None, SimpleNamespace(topic=topic, payload=payload, qos=1, mid=1))


def write_context(tmp: Path, rooms: list[dict]) -> Path:
    p = tmp / "context.json"
    p.write_text(json.dumps({"version": 1, "rooms": rooms}), encoding="utf-8")
    return p


def room(session=SESSION, room_id=ROOM, sensors=SENSORS, gateways=("GW-V1",), fpmap_id=FPMAP_ID,
         layout_version=LAYOUT_VERSION, data_kind=None):
    r = {"session_id": session, "room_id": room_id, "sensor_uids": list(sensors), "gateway_ids": list(gateways)}
    if fpmap_id is not None:
        r["fpmap_id"] = fpmap_id
    if layout_version is not None:
        r["layout_version"] = layout_version
    if data_kind:
        r["data_kind"] = data_kind
    return r


class Rig:
    """조립된 엔진 + 루프백 MQTT. `feed(batches_by_gateway)` 로 1 s 씩 밀어 넣고 틱."""

    def __init__(self, tmp: Path, api_url: str | None, rooms: list[dict], *, detector=None, fpmaps=None,
                 bundle_root: Path | None = None, bundle_id: str | None = None, sha: str | None = None,
                 cfg_over: dict | None = None, ingest_over: dict | None = None, state_dir: Path | None = None,
                 env: str = "dev", topic_env: str = "local", context_api: bool = False):
        from glasspipe.app import Engine, default_components
        from glasspipe.config import GlasspipeConfig
        from glasspipe.ingest import MqttObservationSource

        root = bundle_root or (tmp / "bundles")
        (root / "fpmap").mkdir(parents=True, exist_ok=True)
        (root / "detect").mkdir(parents=True, exist_ok=True)
        for fid, doc in (fpmaps or {}).items():
            (root / "fpmap" / f"{fid}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        ctx = None if context_api else write_context(tmp, rooms)
        kw = dict(env=env, mqtt_topic=f"signull/{topic_env}/v1/gw/+/up", api_base_url=api_url,
                  api_token="test-token", bundle_root=root, context_file=ctx,
                  state_dir=state_dir or (tmp / "state"), detect_bundle_id=bundle_id, detect_bundle_sha256=sha,
                  sink_update_interval_s=0.0, sink_backoff_initial_s=0.05, sink_backoff_max_s=0.2,
                  context_reload_s=3600.0)
        if context_api:  # 계약 ar-1: 문맥 파일 없이 api 의 active-rooms 폴링
            kw.update(context_source="api", context_poll_s=0.2)
        kw.update(cfg_over or {})
        self.cfg = GlasspipeConfig(**kw)
        self.client = LoopbackClient()
        comp = default_components()
        ingest_over = dict(ingest_over or {})
        ingest_over.setdefault("max_lag_s", 0.0)  # REPLAY·고정 시각 합성은 원래 t_host 를 유지하므로 backlog 판정을 끈다

        def source(cfg, context):
            icfg = replace(cfg.ingest_config(), **ingest_over)
            return MqttObservationSource(icfg, context, client_factory=lambda c: (self.client, {}))

        comp.source = source
        if detector is not None:
            comp.detector = lambda cfg: detector
        self.detector = detector
        self.engine = Engine(self.cfg, comp, exit_fn=lambda code: None)
        self.engine.start()
        self.published = 0

    # ---------------------------------------------------------------- 입력
    def publish(self, topic: str, payload: dict | bytes):
        raw = payload if isinstance(payload, (bytes, bytearray)) else synth.encode(payload)
        self.client.deliver(topic, bytes(raw))
        self.published += 1

    def wait_ingested(self, timeout: float = 10.0) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            st = self.engine.source.stats()
            if st.messages_in >= self.published and st.queue_depth == 0:
                return
            time.sleep(0.002)
        raise AssertionError(f"수집이 {timeout}s 안에 끝나지 않음: {self.engine.source.stats()}")

    def wait_idle(self, timeout: float = 30.0) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if len(self.engine._jobs) == 0 and self.engine._job_started is None:
                time.sleep(0.002)
                if len(self.engine._jobs) == 0 and self.engine._job_started is None:
                    return
            time.sleep(0.002)
        raise AssertionError("탐지 작업이 끝나지 않음")

    def step(self, topic_payloads: list[tuple[str, dict]]):
        for t, p in topic_payloads:
            self.publish(t, p)
        self.wait_ingested()
        self.engine.tick()
        self.wait_idle()

    def run_timeline(self, gateways_batches: dict[str, list[dict]], topic_env: str = "local", tail_ticks: int = 0):
        """여러 게이트웨이 묶음을 t_publish_ms 순서로 1 s 단위로 넣고 매번 틱."""
        items = []
        for gw, bs in gateways_batches.items():
            for p in bs:
                items.append((p["t_publish_ms"], f"signull/{topic_env}/v1/gw/{gw}/up", p))
        items.sort(key=lambda x: x[0])
        by_sec: dict[int, list] = {}
        for t, topic, p in items:
            by_sec.setdefault(t // 1000, []).append((topic, p))
        for sec in sorted(by_sec):
            self.step(by_sec[sec])
        for _ in range(tail_ticks):
            self.engine.tick()
            self.wait_idle()

    def close(self, flush_wait: float = 5.0):
        try:
            self.engine.shutdown()
        except Exception:
            pass


def wait_sink_drained(rig: Rig, svc, timeout: float = 15.0) -> None:
    """sink 미전송분이 없고 전송 중도 아닌 상태가 0.3 s 이어질 때까지(공개 /status 의 sink 절)."""
    end = time.monotonic() + timeout
    calm = None
    while time.monotonic() < end:
        s = rig.engine.status().get("sink", {})
        idle = s.get("pending") == 0 and not s.get("in_flight") and not s.get("consecutive_failures")
        if idle:
            calm = calm or time.monotonic()
            if time.monotonic() - calm >= 0.3:
                return
        else:
            calm = None
        time.sleep(0.05)


def scenario_batches(devices, start_ms, seconds, gw="GW-V1", sensors=SENSORS, seed=3, data_kind="SYNTHETIC",
                     rx_seed=1):
    rxs = synth.receivers(sensors, seed=rx_seed)
    lines = synth.obs_lines(devices, rxs, start_ms, seconds, seed=seed)
    g = synth.Gateway(gw, data_kind=data_kind)
    return g, g.batches(lines)
