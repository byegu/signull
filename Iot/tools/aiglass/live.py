"""실시간 관측 뷰어: 수집 노드(USB 시리얼) → 세션 기록(JSONL) → 브라우저(SSE) 파형·패킷 화면.

- 원천: serial(노드 펌웨어 JSON Lines) / replay(기록 재생) / demo(합성, 기록하지 않음).
- 기록: 화면의 녹화 시작/중지 버튼(POST /record)으로 켜고 끈다. 녹화마다 새 파일 data/raw/<EXP>/live/<run_id>.jsonl
  에 노드 JSON 줄과 상태 표시(marker)를 수신 시각과 함께 그대로 남긴다. KEY 명령과 JSON 이 아닌 로그 줄은 남기지 않는다.
  실측 녹화는 serial 원천이고 설정 검증을 통과했을 때만 가능하다(승인은 외부 승인 사이트에서 관리).
- 화면: http://127.0.0.1:<port>/ (기본 로컬 전용). 외부 패키지 없음.
요약(상태 구간별 통계)은 live_summary.py.
"""

from __future__ import annotations

import json
import os
import queue
import random
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import anonymize, live_health
from .common import ROOT, SYNTHETIC_BANNER, ConfigError, rel, run_id, utc_now
from .schema import Report, validate_config

UI_FILE = Path(__file__).with_name("live_ui.html")
DEFAULT_STATES = ["off", "boot", "pairing", "connected_idle", "recording", "media_transfer",
                  "wearing", "not_wearing"]
BATCH_S = 0.25
REBOOT_JUMP_MS = 10_000
HISTORY_EVENTS = 20_000  # 늦게 연 브라우저에 먼저 보내는 최근 이벤트 수
WIFI_CH_24 = list(range(1, 14))
WIFI_CH_5 = [36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140, 144,
             149, 153, 157, 161, 165]
SCAN_STRONG_DBM = -50  # 채널 탐색에서 "강신호" 송신원 기준(미보정 RSSI). 60 cm–1 m 안경은 -45 dBm 이상 [기능 점검]
SCAN_DWELL_S = (0.3, 10.0)
HUNT_TIMEOUT_S = 180
FOLLOW_LOST_S = 10.0  # 따라가기: 고정한 송신원이 이 시간 동안 안 보이면 다시 찾는다
# probe_req 는 단말이 모든 채널에 돌아가며 보내므로 채널 단서가 아니다 → 탐색 집계에서 뺀다
# (2026-11-03 실험실: 가까운 단말의 probe_req -19 dBm 때문에 ch2 가 1등으로 뽑힌 일이 있었음)
SCAN_SKIP_SUBTYPES = {"probe_req"}
# 찾기에서 "강신호면 잡는다" 규칙은 비컨·데이터를 낸 송신원에만 쓴다. probe_resp·action 만 내는 송신원은
# Wi-Fi Direct 대기(listen) 기기처럼 전송과 무관하게 계속 응답하므로 채널 단서가 약하다
# (2026-11-03 실험실: probe_resp 만 내는 -19 dBm 송신원에 ch6 이 39 s 잘못 고정됨, 기록 20261103T040826Z)
HUNT_CUE_SUBTYPES = {"beacon", "data"}
# 2.4 GHz 표준 비중첩 채널. 예비 시행 5회의 안경 채널이 모두 이 안(ch11, 1, 1, 6, 1)이었다 → 한 바퀴 약 1.2 s
WIFI_CH_1611 = [1, 6, 11]


def live_settings(cfg: dict) -> dict:
    """config.json 의 선택 키 `live` (watch 규칙, 상태 버튼, onset 후보 기준, dsum 창). 없으면 기본값.

    watch.wifi_tokens: 안경으로 확인된 Wi-Fi 송신원 토큰(같은 실험 키, 16 hex). 거르지 않고 화면·분석에서 구분 표시만 한다.
    """
    live = cfg.get("live", {})
    watch = live.get("watch", {})
    onset = live.get("onset", {})
    dsum = live.get("dsum", {})
    slot = live.get("slot")  # node_combo 시분할: {"ble_ms": 200, "wifi_ms": 300, "jitter_ms": 100}. 없으면 펌웨어 기본값
    return {
        "dsum": {"window_ms": int(dsum.get("window_ms", 500))},
        # 공통 시간 기준: 연결된 보드마다 sync_s 초마다 `SYNC <노트북 ms> host` (timesync.py). 0 이면 끔
        "sync_s": float(live.get("sync_s", 5)),
        "slot": {"ble_ms": int(slot["ble_ms"]), "wifi_ms": int(slot["wifi_ms"]),
                 **({"jitter_ms": int(slot["jitter_ms"])} if "jitter_ms" in slot else {})} if slot else None,
        "onset": {"state": onset.get("state", "media_transfer"), "window_s": float(onset.get("window_s", 20)),
                  "min_obs": int(onset.get("min_obs", 3))},
        "states": live.get("states", DEFAULT_STATES),
        # 다중 센서 상태 판정·pin 요약 (live_health.py). live.health 가 없으면 None = 상태 판정 끔(기존 설정 호환)
        "health": live_health.health_settings(live),
        "pins": live_health.default_pins(live),
        "watch": {
            "company_ids": [c.upper().replace("0X", "0x") for c in watch.get("company_ids", [])],
            "service_uuids": [u.upper() for u in watch.get("service_uuids", [])],
            "name_patterns": [p.lower() for p in watch.get("name_patterns", [])],
            "wifi_tokens": [t.lower() for t in watch.get("wifi_tokens", [])],
        },
    }


def watch_match(obs: dict, watch: dict) -> str:
    """관측이 watch 규칙에 맞으면 맞은 규칙 이름(token/cid/uuid/name), 아니면 빈 문자열."""
    if obs.get("modality") == "wifi" and (obs.get("device_token") or "").lower() in watch.get("wifi_tokens", []):
        return "token"
    if obs.get("ble_company_id") and obs["ble_company_id"].upper().replace("0X", "0x") in watch["company_ids"]:
        return "cid"
    uuids = {u.upper() for u in (obs.get("ble_service_uuids") or "").split(";") if u}
    if uuids & set(watch["service_uuids"]):
        return "uuid"
    if obs.get("ble_name_pattern"):
        return "name"
    return ""


class ClockAligner:
    """노드 시각(t_dev_ms) → 호스트 시각. 오프셋 = 관측된 (수신 시각 - 노드 시각)의 최솟값(지연 최소 표본)."""

    def __init__(self):
        self.offset: dict[str, int] = {}

    def host_ms(self, observer: str, t_dev_ms: int, t_rx_ms: int) -> int:
        d = t_rx_ms - t_dev_ms
        cur = self.offset.get(observer)
        if cur is None or d < cur or d - cur > REBOOT_JUMP_MS:  # 재부팅이면 노드 시각이 되감긴다
            self.offset[observer] = cur = d
        return t_dev_ms + cur


class Hub:
    """원천 스레드 → 기록·SSE 구독자 분배. 브라우저에는 BATCH_S 단위로 묶어 보낸다."""

    def __init__(self, settings: dict, recorder=None, synthetic: bool = False):
        self.settings = settings
        self.recorder = recorder
        self.synthetic = synthetic
        self.rec_lock = threading.Lock()
        self.rec_dir: Path | None = None    # None = 녹화 불가
        self.rec_reason = "이 원천은 녹화하지 않습니다"
        self.rec_header: dict = {}
        self.rec_files: list[str] = []       # 이번 실행에서 만든 기록
        self.cur_state: str | None = None
        self.clock = ClockAligner()
        self.lock = threading.Lock()
        self.clients: list[queue.Queue] = []
        self.pending: list[dict] = []
        self.history: deque = deque(maxlen=HISTORY_EVENTS)
        self.status: dict = {"source": "", "connected": False, "hello": None}
        self.write_cmd = None  # serial 원천이 설정 (보드가 여러 개면 모두에게 보냄)
        self.nodes: dict[str, dict] = {}  # 포트별 보드: send, observer_id, modality(hb), fw(hello), slot(slot 줄 받음)
        self.channel: int | None = None  # node_wifi 관측 채널(시작 CH 또는 화면에서 바꾼 값)
        self.scan: dict | None = None    # 채널 탐색 중 현재 채널의 송신원별 [프레임 수, 최대 RSSI, 종류]
        self.scan_stop = threading.Event()
        self.scan_hit = threading.Event()  # 찾기(hunt) 중 현재 채널에 강신호 송신원이 나타남
        self.slot_seen = False              # node_combo slot 줄을 받은 적 있음
        self.slot_done = threading.Event()  # 찾기 중 현재 채널의 Wi-Fi 슬롯 하나가 끝남(node_combo)
        self.gw_sensor_cmds: list[str] = ["START"]  # node_gw 뒤 센서에 보낼 설정 명령(run 이 채움)
        self.health = live_health.SensorHealth(settings.get("health"), settings.get("pins", []), clock=self.clock,
                                               recorder_get=lambda: self.recorder)

    # --- 입력 ---
    def node_line(self, line: str, t_rx_ms: int | None = None, port: str | None = None) -> None:
        t_rx_ms = t_rx_ms if t_rx_ms is not None else int(time.time() * 1000)
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            return  # 펌웨어 로그 줄: 버림(기록하지 않음)
        if not isinstance(msg, dict) or "type" not in msg:
            return
        if msg["type"] == "dg":  # node_gw: 센서 데이터그램(base64) → 센서별 가상 노드로 풀어 넣는다
            self.gw_datagram(msg, port, t_rx_ms)
            return
        node = self.nodes.get(port) if port else None
        if node is not None:  # 어느 보드가 무엇인지(채널 명령을 누구에게 어떻게 보낼지)
            if msg.get("observer_id"):
                node["observer_id"] = msg["observer_id"]
            if msg["type"] == "hb" and msg.get("modality"):
                node["modality"] = msg["modality"]
            elif msg["type"] == "hello":
                node["fw"] = msg.get("fw")
            elif msg["type"] == "slot":
                node["slot"] = True
            elif msg["type"] == "err" and msg.get("cmd") == "SYNC":  # SYNC 를 모르는 옛 펌웨어: 더 보내지 않는다
                node["sync"] = False
        rec = self.recorder
        if rec:
            line = {"t_host_ms": t_rx_ms, "src": "node", "msg": msg}
            if port:  # 연결 방식(USB·TCP·UDP)과 UDP boot_id 를 재생·make net-check 가 알 수 있게(추가 필드)
                line["port"] = port
                if node is not None and node.get("boot_id") is not None:
                    line["boot_id"] = node["boot_id"]
            rec.write(line)
        self.publish_msg(msg, t_rx_ms, port)

    def publish_msg(self, msg: dict, t_rx_ms: int, port: str | None = None) -> None:
        kind = msg.get("type")
        sc = self.scan
        if kind == "slot":
            self.slot_seen = True
            if sc is not None and msg.get("modality") == "wifi" and msg.get("channel") == sc["ch"] \
                    and int(msg.get("listen_ms", 0)) > 0:
                self.slot_done.set()
        if sc is not None and kind in ("obs", "dsum") and msg.get("modality") == "wifi" \
                and msg.get("channel") == sc["ch"] and msg.get("wifi_frame_subtype") not in SCAN_SKIP_SUBTYPES:
            r = msg.get("rssi_max") if kind == "dsum" else msg.get("rssi_dbm")
            if r is not None:
                tok = msg.get("device_token", "")
                d = sc["tx"].setdefault(tok, [0, -127, set(), set()])
                d[0] += int(msg.get("n", 0)) if kind == "dsum" else 1
                d[1] = max(d[1], int(r))
                d[2].add("data" if kind == "dsum" else "mgmt")
                d[3].add("data" if kind == "dsum" else str(msg.get("wifi_frame_subtype", "")).split(":")[0])
                if sc.get("hunt") and (tok in self.settings["watch"]["wifi_tokens"]  # 등록 안경 토큰: 세기와 무관하게 바로
                                       or (d[1] >= SCAN_STRONG_DBM and d[0] >= sc.get("min_frames", 2)
                                           and d[3] & HUNT_CUE_SUBTYPES)):
                    self.scan_hit.set()
                if tok in sc.get("lock", ()):
                    sc["last"] = time.time()
        ev = {"k": kind, "t_rx": t_rx_ms}
        if kind == "dsum":  # 화면에서는 창 하나를 관측 1건처럼 보여 준다 (RSSI = 창 평균, 기록은 원래 줄 그대로)
            ev = {"k": "obs", "t_rx": t_rx_ms, **msg, "rssi_dbm": msg.get("rssi_mean"),
                  "wifi_frame_subtype": f"data_sum:n{msg.get('n', 0)}"}
            ev["t"] = self.clock.host_ms(msg.get("observer_id", ""), int(msg.get("t_dev_ms", 0)), t_rx_ms)
            ev["watch"] = watch_match(msg, self.settings["watch"])
        elif kind == "obs":
            ev.update(msg)
            ev["t"] = self.clock.host_ms(msg.get("observer_id", ""), int(msg.get("t_dev_ms", 0)), t_rx_ms)
            ev["watch"] = watch_match(msg, self.settings["watch"])
        else:
            ev.update(msg)
            if kind == "hello":
                self.status["hello"] = msg
        self.health.on_msg(msg, t_rx_ms, port, t_aligned=ev.get("t"), watch=ev.get("watch", ""))
        self.push(ev)

    # --- 다중 센서 상태 (live_health) ---
    def gw_datagram(self, msg: dict, port: str | None, t_rx_ms: int) -> None:
        """BLE 게이트웨이(node_gw, G-29)가 넘긴 {"type":"dg","oid","b64"} 한 줄.
        데이터그램을 net_udp 로 풀고, 센서마다 가상 노드 "<게이트웨이 포트>/<observer_id>" 로 기록·화면에 넣는다.
        가상 노드에 보내는 명령은 게이트웨이에 "SEND <observer_id> <명령>" 으로 보낸다. 처음 보이거나 boot_id 가 바뀌면
        설정 명령과 START 를 보낸다(센서는 키를 원격으로 받지 않으므로 USB 로 KEY + KEYSAVE 해 둬야 한다)."""
        import base64
        from . import net_udp
        try:
            dg = net_udp.parse(base64.b64decode(msg.get("b64", "")))
        except (ValueError, net_udp.DatagramError):
            self.status["gw_bad"] = self.status.get("gw_bad", 0) + 1
            return
        vport = f"{port}/{dg.observer_id}"
        node = self.nodes.get(vport)
        new = node is None or node.get("boot_id") != dg.boot_id
        if new:
            gw = self.nodes.get(port) if port else None
            oid = dg.observer_id

            def send(cmd: str, log: bool = True, gw=gw, oid=oid) -> None:
                if gw is not None:
                    gw["send"](f"SEND {oid} {cmd}", log)

            self.nodes[vport] = node = {"port": vport, "send": send, "kill": lambda: None, "observer_id": oid,
                                        "modality": None, "fw": None, "slot": False, "boot_id": dg.boot_id, "via": port}
            self.status.setdefault("ports", {})[vport] = True
            for c in self.gw_sensor_cmds:
                send(c)
        self.on_dgram(vport, dg, t_rx_ms)
        for m in dg.messages:
            self.node_line(json.dumps(m, ensure_ascii=False), t_rx_ms, port=vport)

    def on_dgram(self, port: str, dg, t_rx_ms: int) -> None:
        """UDP 데이터그램 머리말 1개: 기록(src "dgram", 내용 없음) + 상태(유실·재부팅)."""
        rec = self.recorder
        if rec:
            rec.write({"t_host_ms": t_rx_ms, "src": "dgram", "port": port, "observer_id": dg.observer_id,
                       "boot_id": dg.boot_id, "seq": dg.seq, "n_msgs": len(dg.messages), "wire_len": dg.wire_len,
                       "raw_len": dg.raw_len, "bad_lines": dg.bad_lines})
        self.health.on_dgram(dg.observer_id, dg.boot_id, dg.seq, t_rx_ms, port)

    def health_tick(self, now_ms: int | None = None) -> dict:
        """상태 판정(바뀌면 기록 src "health") + 화면에 요약을 보낸다."""
        now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
        changes = self.health.tick(now_ms)
        snap = self.health.snapshot(now_ms)
        self.push({"k": "health", "t": now_ms, **snap, "changes": changes})
        return snap

    def set_pins(self, pins: list, t_ms: int | None = None, record: bool = True) -> list[str]:
        """토큰 고정 목록 변경(표시만, 거르지 않음). 녹화 중이면 src "pin" 줄로 남긴다."""
        t_ms = t_ms if t_ms is not None else int(time.time() * 1000)
        clean = self.health.set_pins(pins)
        rec = self.recorder
        if record and rec:
            rec.write({"t_host_ms": t_ms, "src": "pin", "pins": clean})
        self.push({"k": "pins", "pins": clean, "t": t_ms})
        return clean

    def marker(self, state: str, t_ms: int | None = None, record: bool = True) -> dict:
        t_ms = t_ms if t_ms is not None else int(time.time() * 1000)
        self.cur_state = state
        rec = self.recorder
        if record and rec:
            rec.write({"t_host_ms": t_ms, "src": "marker", "state": state})
        ev = {"k": "marker", "state": state, "t": t_ms, "recorded": bool(record and rec)}
        self.push(ev)
        return ev

    def push(self, ev: dict) -> None:
        with self.lock:
            self.pending.append(ev)

    # --- 출력 ---
    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=200)
        with self.lock:
            if self.history:
                q.put_nowait(json.dumps(list(self.history), ensure_ascii=False))
            self.clients.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)

    def flush_loop(self, stop: threading.Event) -> None:
        while not stop.wait(BATCH_S):
            with self.lock:
                batch, self.pending = self.pending, []
                self.history.extend(e for e in batch if e.get("k") != "health")  # 상태 요약은 최신 것만 의미 있음
                clients = list(self.clients)
            if not batch:
                continue
            data = json.dumps(batch, ensure_ascii=False)
            for q in clients:
                try:
                    q.put_nowait(data)
                except queue.Full:  # 느린 브라우저: 오래된 묶음을 버린다
                    try:
                        q.get_nowait()
                        q.put_nowait(data)
                    except queue.Empty:
                        pass

    # --- 녹화 ---
    def rec_status(self) -> dict:
        rec = self.recorder
        return {"allowed": self.rec_dir is not None, "reason": "" if self.rec_dir else self.rec_reason,
                "active": rel(rec.path) if rec else None, "since": rec.t0 if rec else None,
                "lines": rec.n if rec else 0, "files": list(self.rec_files)}

    def start_recording(self) -> dict:
        with self.rec_lock:
            if self.rec_dir is None:
                raise ConfigError(self.rec_reason)
            if not self.recorder:
                now = utc_now()
                path = self.rec_dir / f"{run_id(now)}.jsonl"
                n = 1
                while path.exists():  # 같은 초에 다시 시작한 경우
                    path = self.rec_dir / f"{run_id(now)}-{n}.jsonl"
                    n += 1
                rec = Recorder(path, {**self.rec_header, "node_hello": self.status.get("hello"),
                                      "started_at_utc": now.isoformat()})
                if self.cur_state:  # 녹화 전에 고른 상태를 시작 시각에 이어 붙인다
                    rec.write({"t_host_ms": rec.t0, "src": "marker", "state": self.cur_state, "carried": True})
                self.recorder = rec
                self.rec_files.append(rel(path))
        self.push({"k": "rec", **self.rec_status()})
        return self.rec_status()

    def stop_recording(self) -> dict:
        with self.rec_lock:
            rec, self.recorder = self.recorder, None
            if rec:
                rec.close()
                print(f"녹화 저장 {rec.n}줄: {rel(rec.path)}  → 요약: make live-summary "
                      f"EXP={self.rec_header.get('experiment_id')} FILE={rel(rec.path)}")
        self.push({"k": "rec", **self.rec_status()})
        return self.rec_status()

    def info(self) -> dict:
        return {"settings": self.settings, "status": self.status, "synthetic": self.synthetic,
                "pins": list(self.health.pins),
                "banner": SYNTHETIC_BANNER if self.synthetic else "", "rec": self.rec_status(),
                "channel": self.channel, "scanning": self.scan is not None,
                "channels": {"2.4": WIFI_CH_24, "5": WIFI_CH_5, "1611": WIFI_CH_1611}, "scan_strong_dbm": SCAN_STRONG_DBM}

    # --- 채널 (node_wifi) ---
    @staticmethod
    def node_kind(node: dict) -> str:
        """보드 종류: combo | wifi | ble | unknown (hb modality, hello fw, slot 줄로 판단)."""
        fw = str(node.get("fw") or "")
        if node.get("slot") or node.get("modality") == "combo" or fw.startswith("node_combo"):
            return "combo"
        if node.get("modality") == "wifi" or fw.startswith("node_wifi"):
            return "wifi"
        if node.get("modality") == "ble" or fw.startswith("node_ble"):
            return "ble"
        return "unknown"

    def wifi_nodes(self) -> list[dict]:
        """채널 명령을 받을 보드(Wi-Fi 를 듣는 보드). 종류를 아직 모르면 포함한다(hb 는 5 s 마다 옴)."""
        return [n for n in self.nodes.values() if self.node_kind(n) in ("combo", "wifi", "unknown")]

    def is_combo(self) -> bool:
        """node_combo(BLE·Wi-Fi 시분할) 인가: hello 의 fw 이름 또는 slot 줄을 받은 적이 있는가."""
        if self.nodes:
            return any(self.node_kind(n) == "combo" for n in self.wifi_nodes())
        hello = self.status.get("hello") or {}
        return str(hello.get("fw", "")).startswith("node_combo") or self.slot_seen

    def broadcast(self, cmd: str, log: bool = True) -> None:
        for n in list(self.nodes.values()):
            n["send"](cmd, log)

    def set_channel(self, ch: int) -> None:
        """node_wifi: STOP → CH → START (시작 중에는 CH 를 받지 않음).
        node_combo: CH 만 보낸다 — 다음 Wi-Fi 슬롯 시작 때 적용되고 BLE 슬롯은 끊기지 않는다.
        명령은 녹화 중이면 host_cmd 로 남는다."""
        if not self.write_cmd:
            raise ConfigError("채널 변경은 serial 원천(node_wifi·node_combo)에서만 됩니다")
        if ch not in WIFI_CH_24 + WIFI_CH_5:
            raise ConfigError(f"지원하지 않는 채널입니다: {ch}")
        if self.nodes:  # 보드별: BLE 전용 보드는 건드리지 않고, node_combo 는 CH 만, node_wifi 는 STOP/CH/START
            targets = self.wifi_nodes()
            if not targets:
                raise ConfigError("Wi-Fi 를 듣는 보드가 없습니다")
            for n in targets:
                cmds = (f"CH {ch}",) if self.node_kind(n) == "combo" else ("STOP", f"CH {ch}", "START")
                for c in cmds:
                    n["send"](c)
                    time.sleep(0.05 if len(cmds) > 1 else 0)
        else:
            for c in ((f"CH {ch}",) if self.is_combo() else ("STOP", f"CH {ch}", "START")):
                self.write_cmd(c)
                time.sleep(0.05)
        self.channel = ch
        self.status["channel"] = ch
        self.push({"k": "channel", "ch": ch})

    def start_scan(self, chs: list[int], dwell_s: float, hunt: bool = False, follow: bool = False) -> None:
        """채널마다 dwell_s 동안 관리 프레임(obs, probe_req 제외)·데이터 송신원 창(dsum)을 세어 강신호 송신원 요약을 화면에 보낸다.
        훑기(hunt=False): 한 바퀴 돈 뒤 강신호 프레임이 가장 많은 채널로 간다. 녹화 중에는 하지 않는다.
        찾기(hunt=True): 강신호(≥ SCAN_STRONG_DBM, 2프레임 이상) 송신원이 나타날 때까지 채널을 계속 돌다가 그 채널에 고정한다.
        config live.watch.wifi_tokens 의 토큰은 세기와 상관없이 한 프레임만 보여도 잡는다.
        따라가기(follow=True): 찾기 → 고정 → 고정한 송신원(등록 토큰이 있으면 그것, 없으면 강신호 송신원)이
        FOLLOW_LOST_S 동안 안 보이면 다시 찾기를 [중지]할 때까지 반복한다. 전송마다 채널이 바뀌는 경우용.
        안경처럼 전송할 때만 잠깐 Wi-Fi 를 켜는 기기용이라 녹화 중에도 된다(채널 명령은 host_cmd 로 기록에 남음)."""
        hunt = hunt or follow
        if self.recorder and not hunt:
            raise ConfigError("녹화 중에는 채널 훑기를 할 수 없습니다. 녹화를 멈추거나 [안경 찾기]를 쓰세요")
        if self.scan is not None:
            raise ConfigError("이미 채널 탐색 중입니다")
        if not self.write_cmd:
            raise ConfigError("채널 탐색은 serial 원천(node_wifi)에서만 됩니다")
        bad = [c for c in chs if c not in WIFI_CH_24 + WIFI_CH_5]
        if bad or not chs:
            raise ConfigError(f"지원하지 않는 채널: {bad or '(없음)'}")
        dwell_s = min(max(float(dwell_s), SCAN_DWELL_S[0]), SCAN_DWELL_S[1])
        self.scan_stop.clear()
        self.scan_hit.clear()
        self.scan = {"ch": None, "tx": {}, "hunt": hunt}
        target = self._hunt_loop if hunt else self._scan_loop
        args = (list(chs), dwell_s) + ((None, True) if follow else ())
        threading.Thread(target=target, args=args, daemon=True).start()

    def _hunt_loop(self, chs: list[int], dwell_s: float, timeout_s: float | None = HUNT_TIMEOUT_S,
                   follow: bool = False, lost_s: float = FOLLOW_LOST_S) -> None:
        self.push({"k": "scan_start", "hunt": True, "follow": follow, "channels": chs, "dwell_s": dwell_s,
                   "strong_dbm": SCAN_STRONG_DBM, "timeout_s": timeout_s, "lost_s": lost_s if follow else None})
        try:
            while True:
                found, laps = self._hunt_once(chs, dwell_s, timeout_s)
                if not follow or not found:
                    break
                tx, watch = self.scan["tx"], self.settings["watch"]["wifi_tokens"]
                lock = {t for t in tx if t in watch} or \
                       {t for t, v in tx.items() if v[1] >= SCAN_STRONG_DBM and v[0] >= 2 and v[3] & HUNT_CUE_SUBTYPES} or set(tx)
                self.scan = {"ch": found["ch"], "tx": tx, "hunt": False, "lock": lock, "last": time.time()}
                self.push({"k": "follow_lock", "ch": found["ch"], "laps": laps,
                           "tokens": sorted(t[:8] for t in lock), "watch": bool(lock & set(watch))})
                while not self.scan_stop.is_set() and time.time() - self.scan["last"] < lost_s:
                    self.scan_stop.wait(0.2)
                if self.scan_stop.is_set():
                    break
                self.push({"k": "follow_lost", "ch": found["ch"], "after_s": lost_s})
        except (OSError, ConfigError) as e:
            self.scan = None
            self.push({"k": "scan_done", "hunt": True, "follow": follow, "error": str(e), "channel": self.channel})
            return
        self.scan = None
        self.push({"k": "scan_done", "hunt": True, "follow": follow, "channel": self.channel,
                   "best": found["ch"] if found else None, "laps": laps, "stopped": self.scan_stop.is_set(),
                   "timeout": not found and not self.scan_stop.is_set()})

    def _hunt_once(self, chs: list[int], dwell_s: float, timeout_s: float | None) -> tuple[dict | None, int]:
        """잡힐 때까지(또는 시간 초과·중지) 채널을 돈다. (잡힌 채널 요약 | None, 바퀴 수)"""
        t_end = time.time() + timeout_s if timeout_s else float("inf")
        laps, found = 0, None
        while not found and not self.scan_stop.is_set() and time.time() < t_end:
            for ch in chs:
                if self.scan_stop.is_set() or time.time() >= t_end:
                    break
                self.scan = {"ch": ch, "tx": {}, "hunt": True}
                self.scan_hit.clear()
                self.slot_done.clear()
                combo = self.is_combo()
                self.set_channel(ch)
                if combo:  # 시분할: 이 채널의 Wi-Fi 슬롯 하나가 끝날 때까지(최대 5 s) 기다린다
                    self._wait_hit(5.0, until=self.slot_done)
                else:
                    self._wait_hit(dwell_s)
                if self.scan_hit.is_set():
                    self._wait_hit(0.5, stop_on_hit=False)  # 잡힌 뒤 조금 더 모아 표에 보여 준다
                    found = scan_row(ch, self.scan["tx"], self.settings["watch"], dwell_s)
                    self.push({"k": "scan", **found})
                    break
            laps += 1
        return found, laps

    def _wait_hit(self, sec: float, stop_on_hit: bool = True, until: threading.Event | None = None) -> None:
        end = time.time() + sec
        while time.time() < end and not self.scan_stop.is_set() and not (stop_on_hit and self.scan_hit.is_set()) \
                and not (until is not None and until.is_set()):
            self.scan_stop.wait(0.02)

    def _scan_loop(self, chs: list[int], dwell_s: float) -> None:
        orig, rows = self.channel, []
        self.push({"k": "scan_start", "channels": chs, "dwell_s": dwell_s, "strong_dbm": SCAN_STRONG_DBM})
        try:
            for ch in chs:
                if self.scan_stop.is_set():
                    break
                self.scan = {"ch": ch, "tx": {}}
                self.set_channel(ch)
                self.scan_stop.wait(dwell_s)
                rows.append(scan_row(ch, self.scan["tx"], self.settings["watch"], dwell_s))
                self.push({"k": "scan", **rows[-1]})
        except (OSError, ConfigError) as e:
            self.push({"k": "scan_done", "error": str(e), "channel": self.channel})
            self.scan = None
            return
        best = max(rows, key=lambda r: r["strong_frames"], default=None)
        self.scan = None
        target = best["ch"] if best and best["strong_frames"] > 0 else orig
        if target is not None and target != self.channel:
            self.set_channel(target)
        self.push({"k": "scan_done", "channel": self.channel, "best": best["ch"] if best and best["strong_frames"] else None,
                   "stopped": self.scan_stop.is_set()})


def scan_row(ch: int, tx: dict, watch: dict, dwell_s: float) -> dict:
    """채널 하나의 탐색 요약. 토큰은 앞 8자만 화면에 보낸다(화면 표의 송신원 열과 같은 길이)."""
    strong = {t: v for t, v in tx.items() if v[1] >= SCAN_STRONG_DBM}
    top = sorted(strong.items(), key=lambda kv: (-kv[1][0], -kv[1][1]))[:3]
    return {"ch": ch, "dwell_s": dwell_s, "n_tx": len(tx), "strong_tx": len(strong),
            "strong_frames": sum(v[0] for v in strong.values()),
            "max_rssi": max((v[1] for v in tx.values()), default=None),
            "top": [{"tok": t[:8], "frames": v[0], "rssi_max": v[1], "kinds": "+".join(sorted(v[2])),
                     "watch": watch_match({"modality": "wifi", "device_token": t}, watch)} for t, v in top]}


class Recorder:
    """세션 기록 JSONL. 새 파일만 만든다(덮어쓰지 않음)."""

    def __init__(self, path: Path, header: dict):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.f = path.open("x", encoding="utf-8")
        self.lock = threading.Lock()
        self.n = 0
        self.t0 = int(time.time() * 1000)
        self.write({"t_host_ms": self.t0, "src": "session", **header})

    def write(self, rec: dict) -> None:
        with self.lock:
            if self.f.closed:  # 중지 직후 늦게 도착한 줄
                return
            self.f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self.f.flush()
            self.n += 1

    def close(self) -> None:
        with self.lock:
            self.f.close()


# ---------------- 원천 ----------------

def open_serial(port: str):
    """(read_bytes, write_bytes, close). POSIX 는 표준 라이브러리, 그 외는 설치된 pyserial 이 있으면 사용."""
    if os.name == "posix":
        import termios
        import tty
        fd = os.open(port, os.O_RDWR | os.O_NOCTTY)
        tty.setraw(fd)
        attrs = termios.tcgetattr(fd)
        attrs[4] = attrs[5] = termios.B115200  # USB Serial/JTAG 은 속도 무관, CDC 브리지 대비
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        return (lambda: os.read(fd, 4096)), (lambda b: os.write(fd, b)), (lambda: os.close(fd))
    try:
        import serial  # 선택: Windows 에서만 필요
    except ImportError as e:
        raise ConfigError("이 OS 에서는 pyserial 이 필요합니다(선택 패키지). "
                          "WSL2 라면 usbipd 로 보드를 연결해 /dev/ttyACM* 를 쓰세요.") from e
    s = serial.Serial(port, 115200, timeout=0.5)
    return (lambda: s.read(4096)), s.write, s.close


def setup_commands(observer_id: str | None, detail: bool, name_patterns: list[str],
                   channel: int | None = None, traffic: bool = False, dsum_ms: int | None = None,
                   slot: dict | None = None) -> list[str]:
    cmds = ["STOP"]
    if observer_id:
        cmds.append(f"ID {observer_id}")
    if channel is not None:
        cmds.append(f"CH {channel}")  # node_wifi 전용, STOP 뒤에만 받는다. node_ble 은 err 로 무시
    cmds.append("FILTER ALL")
    # node_wifi 0.2.0+: 데이터·제어 프레임 수만 집계(주소·내용 없음). 0.1.0·node_ble 은 err 로 무시
    cmds.append(f"TRAFFIC {'ON' if traffic else 'OFF'}")
    # node_wifi 0.3.0+: 데이터 프레임 송신원별 창 집계(dsum 줄). 0.2.0 이하·node_ble 은 err 로 무시
    if dsum_ms:
        cmds.append(f"DWIN {dsum_ms}")
    cmds.append(f"DSUM {'ON' if dsum_ms else 'OFF'}")
    cmds.append(f"DETAIL {'ON' if detail else 'OFF'}")
    if slot:  # node_combo 전용(BLE·Wi-Fi 시분할). node_wifi·node_ble 은 err 로 무시
        cmds.append(f"SLOT {slot['ble_ms']} {slot['wifi_ms']}" + (f" {slot['jitter_ms']}" if "jitter_ms" in slot else ""))
    if name_patterns:
        cmds.append("NAMEPAT " + ",".join(name_patterns))
    return cmds


def run_serial(hub: Hub, port: str, key: bytes, cmds: list[str], stop: threading.Event) -> None:
    if port.startswith("tcp:"):
        return run_tcp(hub, port, cmds, stop)
    if port.startswith("udp:"):
        return run_udp(hub, port, cmds, stop)
    read, write, close = open_serial(port)
    run_stream(hub, port, read, write, close, cmds, stop, key=key)


def run_tcp(hub: Hub, name: str, cmds: list[str], stop: threading.Event) -> None:
    """PORT=tcp:<포트>: node_ble NET_UPLINK 보드들이 Wi-Fi 로 붙어 오는 TCP 서버(모든 인터페이스).
    포트 하나로 여러 보드를 받는다. 보드는 연결 직후 hello 를 보내고, 그 observer_id(보드에 IDSAVE 로 저장)로 구분한다.
    같은 ID 가 다시 붙으면 이전 연결을 끊고 새 연결을 쓴다. 키는 네트워크로 보내지 않는다(보드에 KEYSAVE 한 키 사용)."""
    import socket
    port = int(name.split(":", 1)[1])
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", port))
    srv.listen(16)
    srv.settimeout(0.5)
    hub.status.setdefault("ports", {})[name] = False
    print(f"{name}: 보드 접속 대기 (0.0.0.0:{port}, 여러 보드 가능)")

    def serve(conn, addr):
        conn.settimeout(0.5)
        first, oid, end = b"", None, time.time() + 5
        while oid is None and time.time() < end and not stop.is_set():  # hello 로 보드 ID 확인
            try:
                d = conn.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            if not d:
                break
            first += d
            for ln in first.split(b"\n")[:-1]:
                try:
                    m = json.loads(ln)
                except ValueError:
                    continue
                if m.get("type") == "hello" and m.get("observer_id"):
                    oid = str(m["observer_id"])
                    break
        if oid is None:
            print(f"{name}: {addr[0]} 가 hello 를 보내지 않아 끊음")
            conn.close()
            return
        node = f"{name}/{oid}"
        old = hub.nodes.get(node)
        if old:  # 같은 보드가 다시 붙음(재부팅·재접속) → 이전 연결 정리
            old["kill"]()
        print(f"{name}: 보드 {oid} 접속 ({addr[0]})")

        def read(c=conn):
            try:
                d = c.recv(4096)
            except socket.timeout:
                return b""
            if not d:
                raise OSError("연결 끊김")
            return d
        run_stream(hub, node, read, conn.sendall, conn.close, cmds, stop, key=None, initial=first)
        print(f"{name}: 보드 {oid} 연결 끊김")

    try:
        while not stop.is_set():
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            threading.Thread(target=serve, args=(conn, addr), daemon=True).start()
    finally:
        srv.close()


def run_udp(hub: Hub, name: str, cmds: list[str], stop: threading.Event, stats_s: float = 5.0) -> None:
    """PORT=udp:<포트>: node_ble 0.4.0-net 이상이 UDP 로 보내는 데이터그램(머리말 + 줄 또는 이진 고정 형식)을 받는다.
    해석은 net_udp.parse (짧은 형식·이진 형식은 전체 키로 복원). 보드는 데이터그램 머리말의 observer_id 로 구분하고,
    boot_id 가 바뀌면(재부팅) 새 보드로 보고 설정 명령·START 를 다시 보낸다. 명령은 그 보드의 주소로 UDP 로 보낸다.
    데이터그램 유실은 (observer_id, boot_id, seq) 로 세어 화면 상태와 기록(src "udp_stats")에 남긴다.
    Windows 모바일 핫스팟 + WSL2 면 make net-relay UDP=1 이 핫스팟 주소에서 받아 이 포트(127.0.0.1)로 넘긴다."""
    import socket
    from . import net_udp
    port = int(name.split(":", 1)[1])
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", port))
    sock.settimeout(0.5)
    hub.status.setdefault("ports", {})[name] = False
    print(f"{name}: 보드 데이터그램 대기 (0.0.0.0:{port}, 여러 보드 가능)")
    boards: dict[str, dict] = {}   # observer_id → {"boot", "addr", "q", "kill", "tracker"}
    bad = 0
    last_stats = time.time()

    def start_board(oid: str, boot: int, addr) -> dict:
        b = {"boot": boot, "addr": addr, "q": queue.Queue(), "tracker": net_udp.SeqTracker(), "dead": threading.Event(),
             "qd": []}  # 수신기 큐 지연(ms): 데이터그램을 받은 뒤 해석 스레드가 꺼내기까지
        node = f"{name}/{oid}"

        def read(b=b):
            if b["dead"].is_set():
                raise OSError("새 부팅으로 교체됨")
            try:
                t_put, lines = b["q"].get(timeout=0.3)
            except queue.Empty:
                return b""
            b["qd"].append(time.time() * 1000 - t_put)
            return lines

        def write(data: bytes, b=b):
            sock.sendto(data, b["addr"])  # 보드 주소가 바뀌면(재접속) 최신 주소로

        def close(b=b):
            b["dead"].set()

        old = hub.nodes.get(node)
        if old:
            old["kill"]()
        threading.Thread(target=run_stream, args=(hub, node, read, write, close, cmds, stop),
                         kwargs={"key": None, "meta": {"boot_id": boot}}, daemon=True).start()
        print(f"{name}: 보드 {oid} (boot {boot}) 데이터그램 수신 ({addr[0]})")
        return b

    try:
        while not stop.is_set():
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                data = None
            if data:
                try:
                    dg = net_udp.parse(data)
                except net_udp.DatagramError as e:
                    bad += 1
                    if bad <= 3:
                        print(f"{name}: 해석 못 한 데이터그램 ({addr[0]}): {e}")
                    continue
                b = boards.get(dg.observer_id)
                if b is None or b["boot"] != dg.boot_id:
                    if b is not None:
                        b["dead"].set()
                    b = boards[dg.observer_id] = start_board(dg.observer_id, dg.boot_id, addr)
                b["addr"] = addr
                b["tracker"].add(dg)
                hub.on_dgram(f"{name}/{dg.observer_id}", dg, int(time.time() * 1000))
                lines = b"".join(json.dumps(m, ensure_ascii=False).encode() + b"\n" for m in dg.messages)
                if lines:
                    b["q"].put((time.time() * 1000, lines))
            if time.time() - last_stats >= stats_s and boards:
                last_stats = time.time()
                udp = {}
                for oid, b in boards.items():
                    qd, b["qd"] = sorted(b["qd"]), []
                    udp[oid] = {**b["tracker"].summary(), "boot_id": b["boot"], "q_depth": b["q"].qsize(),
                                "q_delay_ms_med": round(qd[len(qd) // 2], 1) if qd else None,
                                "q_delay_ms_max": round(qd[-1], 1) if qd else None}
                udp["_bad"] = bad
                hub.status["udp"] = udp
                hub.health.on_udp_stats(udp)
                rec = hub.recorder
                if rec:
                    rec.write({"t_host_ms": int(time.time() * 1000), "src": "udp_stats", "port": name, "udp": udp})
    finally:
        for b in boards.values():
            b["dead"].set()
        sock.close()


def run_stream(hub: Hub, name: str, read, write, close, cmds: list[str], stop: threading.Event,
               key: bytes | None, initial: bytes = b"", meta: dict | None = None) -> None:
    """보드 하나와 줄 단위로 주고받는다(USB 시리얼 또는 TCP). 연결이 끊기거나 stop 이면 돌아온다.
    key=None 이면 KEY 를 보내지 않는다(네트워크 연결: 보드에 저장된 키 사용)."""
    hub.status["connected"] = True
    hub.status.setdefault("ports", {})[name] = True
    lock = threading.Lock()
    dead = threading.Event()

    def send(cmd: str, log: bool = True) -> None:
        try:
            with lock:
                write((cmd + "\n").encode())
        except OSError:
            dead.set()
            return
        rec = hub.recorder
        if log and rec:
            rec.write({"t_host_ms": int(time.time() * 1000), "src": "host_cmd", "cmd": cmd, "port": name})

    me = {"port": name, "send": send, "kill": dead.set, "observer_id": None, "modality": None, "fw": None,
          "slot": False, **(meta or {})}  # meta: UDP 는 boot_id (기록 줄에 붙임)
    hub.nodes[name] = me
    hub.write_cmd = hub.broadcast
    buf = initial  # TCP: hello 를 읽느라 먼저 받은 바이트

    def reader():
        nonlocal buf
        while not stop.is_set() and not dead.is_set():
            try:
                chunk = read()
            except OSError as e:
                hub.status["ports"][name] = False
                hub.status.update(connected=any(hub.status["ports"].values()), error=f"{name}: {e}")
                hub.push({"k": "status", **hub.status})
                dead.set()
                return
            if not chunk:
                time.sleep(0.01)
                continue
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for ln in lines:
                hub.node_line(ln.decode("utf-8", "replace").strip(), port=name)

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    if buf:  # 먼저 받은 줄(hello 등)도 기록·화면에 넣는다
        *first_lines, rest = buf.split(b"\n")
        buf = rest
        for ln in first_lines:
            hub.node_line(ln.decode("utf-8", "replace").strip(), port=name)
    for c in cmds:
        send(c)
        time.sleep(0.1)
    if key is not None:
        send("KEY " + key.hex(), log=False)  # 키는 기록·출력하지 않는다
        time.sleep(0.1)
    send("SELFTEST")
    send("START")
    sync_s = float(hub.settings.get("sync_s", 0)) if isinstance(getattr(hub, "settings", None), dict) else 0.0
    next_sync = time.time() + 1.0
    while not stop.wait(0.3) and not dead.is_set():
        if sync_s > 0 and me.get("sync", True) and time.time() >= next_sync:
            # 보드는 받은 순간의 자기 시각을 붙여 sync 줄로 답한다(그 줄이 기록됨). 보낸 명령 자체는 기록하지 않는다
            send(f"SYNC {int(time.time() * 1000)} host", log=False)
            next_sync = time.time() + sync_s
    try:
        if not dead.is_set():
            send("STOP")
    finally:
        if hub.nodes.get(name) is me:  # 같은 ID 로 새 연결이 이미 자리를 차지했으면 지우지 않는다
            hub.nodes.pop(name)
        hub.status["ports"][name] = False
        hub.status["connected"] = any(hub.status["ports"].values())
        try:
            close()
        except OSError:
            pass


def run_replay(hub: Hub, path: Path, speed: float, stop: threading.Event) -> None:
    hub.status.update(source=f"replay:{rel(path)}", connected=True)
    t0_file = t0_wall = None
    with path.open(encoding="utf-8") as f:
        for ln in f:
            if stop.is_set():
                return
            rec = json.loads(ln)
            if rec.get("src") not in ("node", "marker", "dgram", "udp_stats", "pin"):
                continue  # health 줄은 재생 중 같은 규칙으로 다시 판정하므로 쓰지 않는다
            t = rec["t_host_ms"]
            if t0_file is None:
                t0_file, t0_wall = t, time.time() * 1000
            delay = (t0_wall + (t - t0_file) / speed) - time.time() * 1000
            if delay > 0 and stop.wait(delay / 1000):
                return
            now = int(time.time() * 1000)
            if rec["src"] == "node":
                hub.publish_msg(rec["msg"], now, rec.get("port"))
            elif rec["src"] == "dgram":
                hub.health.on_dgram(rec["observer_id"], rec["boot_id"], rec["seq"], now, rec.get("port"))
            elif rec["src"] == "udp_stats":
                hub.health.on_udp_stats(rec.get("udp", {}))
            elif rec["src"] == "pin":
                hub.set_pins(rec.get("pins", []), now, record=False)
            else:
                hub.marker(rec["state"], now, record=False)
    hub.status.update(connected=False, done=True)
    hub.push({"k": "status", **hub.status})


def run_demo(hub: Hub, stop: threading.Event, seed: int = 7) -> None:
    """합성 신호 (화면 점검용). 실제 기기 특징을 흉내 내지 않는다: Company ID 0xFFFF(테스트용 예약값)."""
    rng = random.Random(seed)
    hub.status.update(source="demo (synthetic)", connected=True)
    t0 = time.time()
    tokens = [("demo00target0001", 0.1, -55, "0xFFFF", "ADV_IND"),
              ("demo00other00002", 0.35, -78, "", "ADV_NONCONN_IND"),
              ("demo00other00003", 1.0, -85, "", "ADV_IND")]
    nxt = {tok: t0 for tok, *_ in tokens}
    last_hb = t0
    while not stop.wait(0.01):
        now = time.time()
        for tok, itvl, rssi, cid, pdu in tokens:
            if now >= nxt[tok]:
                nxt[tok] = now + itvl + rng.uniform(0, 0.01)  # 광고 간격 + advDelay
                if rng.random() < 0.15:  # 스캐너 채널 불일치 등으로 놓침
                    continue
                hub.publish_msg({"type": "obs", "observer_id": "DEMO", "t_dev_ms": int((now - t0) * 1000),
                                 "modality": "ble", "device_token": tok, "rssi_dbm": int(rng.gauss(rssi, 3)),
                                 "ble_pdu_type": pdu, "ble_company_id": cid, "ble_service_uuids": "",
                                 "ble_addr_kind": "random_static", "ble_ad_types": "01;FF" if cid else "01"},
                                int(now * 1000))
        if now - last_hb >= 5:
            last_hb = now
            hub.publish_msg({"type": "hb", "observer_id": "DEMO", "started": True}, int(now * 1000))


# ---------------- HTTP ----------------

def make_handler(hub: Hub):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # 접속 로그 생략
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/":
                self._send(200, UI_FILE.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/health":
                self._send(200, json.dumps(hub.health.snapshot(int(time.time() * 1000)), ensure_ascii=False).encode(),
                           "application/json")
            elif self.path.startswith("/health/"):
                from urllib.parse import unquote
                d = hub.health.detail(unquote(self.path[len("/health/"):]), int(time.time() * 1000))
                if d is None:
                    return self._send(404, b"unknown sensor", "text/plain")
                self._send(200, json.dumps(d, ensure_ascii=False).encode(), "application/json")
            elif self.path == "/info":
                self._send(200, json.dumps(hub.info(), ensure_ascii=False).encode(), "application/json")
            elif self.path == "/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                q = hub.subscribe()
                try:
                    while True:
                        try:
                            data = q.get(timeout=10)
                            self.wfile.write(f"data: {data}\n\n".encode())
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    hub.unsubscribe(q)
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return self._send(400, b"bad json", "text/plain")
            if self.path == "/marker":
                state = str(body.get("state", ""))
                if state not in hub.settings["states"]:  # 자유 입력 금지(개인정보 기재 방지)
                    return self._send(400, b"unknown state", "text/plain")
                ev = hub.marker(state)
                return self._send(200, json.dumps(ev).encode(), "application/json")
            if self.path == "/record":
                try:
                    st = hub.start_recording() if body.get("on") else hub.stop_recording()
                except ConfigError as e:
                    return self._send(409, json.dumps({"error": str(e)}, ensure_ascii=False).encode(),
                                      "application/json")
                return self._send(200, json.dumps(st, ensure_ascii=False).encode(), "application/json")
            if self.path in ("/channel", "/scan"):
                try:
                    if self.path == "/channel":
                        hub.set_channel(int(body.get("ch", 0)))
                    elif body.get("stop"):
                        hub.scan_stop.set()
                    else:
                        band = str(body.get("band", "2.4"))
                        chs = {"2.4": WIFI_CH_24, "5": WIFI_CH_5, "all": WIFI_CH_24 + WIFI_CH_5,
                               "1611": WIFI_CH_1611}.get(band)
                        if chs is None:
                            raise ConfigError(f"band 는 1611 | 2.4 | 5 | all 중 하나입니다 (입력: {band})")
                        hub.start_scan(chs, float(body.get("dwell_s", 3)), hunt=bool(body.get("hunt")),
                                       follow=bool(body.get("follow")))
                except (ConfigError, ValueError, TypeError) as e:
                    return self._send(409, json.dumps({"error": str(e)}, ensure_ascii=False).encode(),
                                      "application/json")
                return self._send(200, json.dumps({"channel": hub.channel, "scanning": hub.scan is not None}).encode(),
                                  "application/json")
            if self.path == "/pin":
                try:
                    pins = hub.set_pins(list(body.get("pins", [])))
                except (ConfigError, TypeError) as e:
                    return self._send(409, json.dumps({"error": str(e)}, ensure_ascii=False).encode(),
                                      "application/json")
                return self._send(200, json.dumps({"pins": pins}).encode(), "application/json")
            if self.path == "/ping" and hub.write_cmd:
                hub.write_cmd("PING")
                return self._send(200, b"{}", "application/json")
            self._send(404, b"not found", "text/plain")

    return Handler


def run(cfg: dict, source: str, port: str | None, replay: str | None, http_port: int,
        observer_id: str | None, detail: bool, speed: float, host: str = "127.0.0.1",
        record: bool = True, ready: threading.Event | None = None,
        stop: threading.Event | None = None, channel: int | None = None, traffic: bool = False,
        dsum: bool = False) -> Hub:
    settings = live_settings(cfg)
    exp = cfg["experiment_id"]
    synthetic = source == "demo"
    hub = Hub(settings, None, synthetic)
    hub.channel = channel
    if source == "serial":
        if not port:
            raise ConfigError("PORT= 가 필요합니다 (예: make live EXP=… PORT=/dev/ttyACM0). "
                              "WSL2 는 Windows 에서 'usbipd attach --wsl --busid <id>' 후 /dev/ttyACM* 확인")
        ports = [x.strip() for x in port.split(",") if x.strip()]
        ids = [x.strip() for x in (observer_id or "").split(",")] if observer_id else [None] * len(ports)
        ids = [None if i in ("", "-") else i for i in ids]
        if len(ids) != len(ports):
            raise ConfigError(f"PORT 와 ID 의 개수가 다릅니다 (PORT {len(ports)}개, ID {len(ids)}개). "
                              "예: PORT=/dev/ttyACM0,/dev/ttyACM1 ID=OBS-C5-COMBO,OBS-C5-BLE")
        named = [i for i in ids if i]
        if len(set(ports)) != len(ports) or len(set(named)) != len(named):
            raise ConfigError("PORT·ID 가 겹칩니다. 보드마다 다른 포트와 ID 를 주세요")
        for p_, i_ in zip(ports, ids):
            if p_.startswith(("tcp:", "udp:")) and i_:
                raise ConfigError(f"{p_} 는 여러 보드를 받으므로 ID 를 주지 않습니다(보드에 저장된 ID 사용: "
                                  "make net-setup … ID=<보드 ID>). 이 자리에는 - 를 쓰세요. 예: PORT=/dev/ttyACM0,tcp:7777 ID=OBS-C5-WIFI,-")
        rep = Report()
        validate_config(cfg, rep)
        if not record:
            hub.rec_reason = "RECORD=0 으로 실행해 녹화가 꺼져 있습니다"
        elif not rep.ok:
            rep.print(f"검증 {exp}")
            hub.rec_reason = "설정 검증 실패 — make validate 로 오류를 고친 뒤 다시 실행하세요"
            print(f"⚠ {hub.rec_reason}. 화면만 표시합니다.", file=sys.stderr)
        else:
            hub.rec_dir = ROOT / "data" / "raw" / exp / "live"
            hub.rec_header = {"experiment_id": exp, "data_status": cfg.get("data_status"), "port": port,
                              "observer_id": observer_id, "detail": detail, "channel": channel, "traffic": traffic,
                              "dsum_window_ms": settings["dsum"]["window_ms"] if dsum else None,
                              "slot": settings["slot"],
                              "watch": settings["watch"],
                              "states": settings["states"],
                              "health": settings["health"], "pins": settings["pins"]}
    elif source == "replay":
        if not replay:
            raise ConfigError("FILE= 로 재생할 기록(data/raw/<EXP>/live/*.jsonl)을 지정하세요")
    elif source != "demo":
        raise ConfigError(f"SOURCE 는 serial | replay | demo 중 하나입니다 (입력: {source})")

    hub.status["source"] = {"serial": f"serial:{port}", "replay": f"replay:{replay}"}.get(source, "demo (synthetic)")
    stop = stop or threading.Event()
    workers = []
    if source == "serial":
        key, _ = anonymize.load_or_create_key(exp)
        for p, oid in zip(ports, ids):  # 보드마다 같은 설정 + 자기 ID. 모르는 명령은 각 펌웨어가 err 로 무시
            workers.append((run_serial, (hub, p, key, setup_commands(oid, detail, settings["watch"]["name_patterns"], channel, traffic,
                                                                 settings["dsum"]["window_ms"] if dsum else None,
                                                                 settings["slot"]), stop)))
        # node_gw 뒤의 센서들: ID·KEY 는 보내지 않는다(센서에 IDSAVE·KEYSAVE 로 저장된 값 사용)
        hub.gw_sensor_cmds = setup_commands(None, detail, settings["watch"]["name_patterns"], channel, traffic,
                                            settings["dsum"]["window_ms"] if dsum else None, None) + ["START"]
        target, args = workers[0]
    elif source == "replay":
        target, args = run_replay, (hub, Path(replay) if Path(replay).is_absolute() else ROOT / replay, speed, stop)
    else:
        target, args = run_demo, (hub, stop)

    server = ThreadingHTTPServer((host, http_port), make_handler(hub))
    server.daemon_threads = True
    def health_loop():  # 1 s 마다 센서 상태 판정·화면 요약 (live.health 가 없으면 센서 목록만)
        while not stop.wait(1.0):
            hub.health_tick()

    threads = [threading.Thread(target=hub.flush_loop, args=(stop,), daemon=True),
               threading.Thread(target=health_loop, daemon=True),
               *(threading.Thread(target=t, args=a, daemon=True) for t, a in (workers or [(target, args)])),
               threading.Thread(target=server.serve_forever, daemon=True)]
    for t in threads:
        t.start()
    if synthetic:
        print(SYNTHETIC_BANNER)
    print(f"실시간 화면: http://{host}:{server.server_address[1]}/   원천: {hub.status['source']}")
    print("녹화: " + ("화면의 ● 녹화 시작 버튼으로 켜고 끕니다 (켜기 전에는 저장 안 함)" if hub.rec_dir
                     else f"불가 — {hub.rec_reason}") + "   종료: Ctrl+C")
    if ready:
        hub.server = server
        ready.set()
        return hub
    try:
        while not stop.wait(0.5):
            pass
    except KeyboardInterrupt:
        print("\n종료 중…")
    finally:
        hub.stop_recording()
        stop.set()
        time.sleep(0.3)
        server.shutdown()
        if hub.rec_files:
            print("이번 실행의 녹화:\n  " + "\n  ".join(hub.rec_files))
    return hub
