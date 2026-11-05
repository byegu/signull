"""다중 센서 상태 판정과 토큰 고정(pin) 요약 — `make live` 화면의 센서 목록·상세·pin 패널용.

입력은 Hub 가 받는 것과 같은 메시지(노드 줄, UDP 데이터그램 머리말, udp_stats)이고, 시각은 호스트 수신 시각(ms)이다.
재생(SOURCE=replay)에서도 같은 입력을 다시 넣으므로 같은 화면이 나온다.

상태 판정 (config `live.health`, 값은 모두 시작값 — docs/decisions.md G-17):
- 경과 = 지금 − 그 센서에서 마지막으로 무엇이든(obs·hb·hello…) 받은 시각
- 경과 ≤ stale_s → online, stale_s < 경과 ≤ offline_s → stale, 경과 > offline_s → offline
pin 요약 (창 = window_s, 시각 = 센서별 정렬 시각 ClockAligner: 기기 시각 + (수신 − 기기)의 최솟값):
- 센서별 수신 수, 수신율(= 수 ÷ window_s, 건/s), RSSI 중앙값·p10·p90·최대, 마지막 수신 경과, 수신 간격 중앙값·최대
- 동시 관측: 창 안에서 그 pin 을 1번 이상 본 센서 수 / 현재 센서 수, 그리고 창을 coobs_window_s 칸으로 나눴을 때
  모든 센서가 본 칸의 비율. 고정은 표시만 한다(데이터를 거르지 않음, G-19).
원본 MAC·페이로드·이름·SSID 는 다루지 않는다. 토큰은 화면에 앞 8자만 보낸다.
"""

from __future__ import annotations

import re
import threading
from collections import deque

from .common import ConfigError

HB_COUNTERS = ("n_drop", "n_net_drop", "n_usb_drop", "n_retry", "n_early")
RECENT_OBS = 60        # 상세 보기에 보내는 최근 관측 수 (화면 표시량, 실험 값 아님)
HISTORY_LEN = 50       # 상태 변화 이력 보관 수
RATE_WINDOW_MS = 5000  # 초당 관측 수 = 최근 5 s 수 ÷ 5 (기존 송신원 표의 rate/s 와 같은 정의)
TOKEN_RE = re.compile(r"^[0-9a-f]{16}$")
CID_RE = re.compile(r"^cid:0x[0-9A-F]{4}$")


def health_settings(live: dict) -> dict | None:
    """config live.health → 설정. 없으면 None(상태 판정 끔 — 기존 실험 설정과의 호환). 값이 잘못되면 ConfigError."""
    h = live.get("health")
    if h is None:
        return None
    try:
        out = {"stale_s": float(h["stale_s"]), "offline_s": float(h["offline_s"]),
               "window_s": float(h["window_s"]), "coobs_window_s": float(h["coobs_window_s"])}
    except (KeyError, TypeError, ValueError) as e:
        raise ConfigError("config live.health 에 stale_s, offline_s, window_s, coobs_window_s (초, 숫자)가 필요합니다 "
                          f"(문제: {e}). 예: {{\"stale_s\": 3, \"offline_s\": 10, \"window_s\": 10, \"coobs_window_s\": 1}}"
                          " — 실측 전 시작값(G-17)") from e
    if not 0 < out["stale_s"] < out["offline_s"]:
        raise ConfigError("config live.health: 0 < stale_s < offline_s 이어야 합니다")
    if not 0 < out["coobs_window_s"] <= out["window_s"]:
        raise ConfigError("config live.health: 0 < coobs_window_s <= window_s 이어야 합니다")
    return out


def default_pins(live: dict) -> list[str]:
    """기본 pin = live.watch.wifi_tokens + live.watch.pin_tokens(선택) + live.watch.company_ids 를 cid:0xXXXX 로."""
    w = live.get("watch", {})
    pins = [t.lower() for t in w.get("wifi_tokens", []) + w.get("pin_tokens", [])]
    pins += ["cid:" + c.upper().replace("0X", "0x") for c in w.get("company_ids", [])]
    return list(dict.fromkeys(pins))


def normalize_pin(p: str) -> str:
    """토큰(16 hex) 또는 cid:0xXXXX. 그 외는 ConfigError (자유 입력으로 다른 정보가 들어가지 않게)."""
    p = str(p).strip()
    if p.lower().startswith("cid:"):
        p = "cid:" + p[4:].upper().replace("0X", "0x")
        if CID_RE.match(p):
            return p
    elif TOKEN_RE.match(p.lower()):
        return p.lower()
    raise ConfigError(f"pin 형식: 토큰 16 hex 또는 cid:0xFFFF (입력: {p[:24]})")


def pin_match(pin: str, token: str, cid: str) -> bool:
    if pin.startswith("cid:"):
        return bool(cid) and cid.upper().replace("0X", "0x") == pin[4:]
    return token == pin


def conn_kind(port: str | None) -> str:
    if not port:
        return ""
    if port.startswith("udp:"):
        return "udp"
    if port.startswith("tcp:"):
        return "tcp"
    return "usb"


def _q(sorted_vals: list[float], q: float):
    """선형 보간 분위수 (metrics.quantile 과 같은 방식)."""
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def state_of(age_s: float | None, cfg: dict) -> str:
    if age_s is None:
        return "offline"
    if age_s <= cfg["stale_s"]:
        return "online"
    if age_s <= cfg["offline_s"]:
        return "stale"
    return "offline"


class SensorHealth:
    """센서(observer_id)별 상태. Hub 가 on_msg/on_dgram/on_udp_stats 로 넣고, tick(now) 으로 상태를 판정한다."""

    def __init__(self, cfg: dict | None, pins: list[str], clock=None, recorder_get=None):
        self.cfg = cfg
        self.clock = clock                      # live.ClockAligner (offset 조회만)
        self.recorder_get = recorder_get or (lambda: None)
        self.lock = threading.Lock()
        self.sensors: dict[str, dict] = {}
        self.pins: list[str] = list(pins)

    # --- 입력 ---
    def _sensor(self, oid: str) -> dict:
        s = self.sensors.get(oid)
        if s is None:
            s = self.sensors[oid] = {
                "id": oid, "conn": "", "port": "", "fw": None, "net_proto": None, "first_rx": None, "last_rx": None,
                "state": None, "state_since": None, "history": [], "boot_id": None, "boots": 0, "reboots": 0,
                "last_tdev": None, "max_tdev": None, "hb": None, "hb_prev": {}, "hb_delta": {k: 0 for k in HB_COUNTERS},
                "rx_times": deque(), "n_obs": 0, "recent": deque(maxlen=RECENT_OBS), "win": deque(),
                "dg": {"received": 0, "lost": 0, "duplicate": 0, "reordered": 0, "next": {}, "seen": {}},
                "udp_stats": None, "net": None, "disconnects": 0,
            }
        return s

    def on_msg(self, msg: dict, t_rx_ms: int, port: str | None = None, t_aligned: int | None = None,
               watch: str = "") -> None:
        oid = str(msg.get("observer_id") or "")
        if not oid:
            return
        kind = msg.get("type")
        with self.lock:
            s = self._sensor(oid)
            if s["first_rx"] is None:
                s["first_rx"] = t_rx_ms
            s["last_rx"] = t_rx_ms
            if port:
                s["port"], s["conn"] = port, conn_kind(port)
            tdev = msg.get("t_dev_ms")
            if isinstance(tdev, (int, float)) and s["boot_id"] is None:  # boot_id 가 없는 연결(USB·TCP): 되감김 = 재부팅
                if s["max_tdev"] is not None and tdev < s["max_tdev"] - 10_000:
                    s["reboots"] += 1
                    s["max_tdev"] = None
                    s["hb_prev"] = {}
                s["max_tdev"] = tdev if s["max_tdev"] is None else max(s["max_tdev"], tdev)
            if kind == "hello":
                s["fw"] = msg.get("fw")
            elif kind == "hb":
                s["hb"] = {**msg, "t_rx": t_rx_ms}
                if msg.get("net_proto"):
                    s["net_proto"] = msg["net_proto"]
                for k in HB_COUNTERS:
                    v = msg.get(k)
                    if not isinstance(v, (int, float)):
                        continue
                    prev = s["hb_prev"].get(k)
                    if prev is not None:
                        s["hb_delta"][k] += v - prev if v >= prev else v  # 줄어들면 재부팅: 새 값 전체가 증가분
                    s["hb_prev"][k] = v
            elif kind == "net":
                s["net"] = {k: msg.get(k) for k in ("heap_min", "heap_free", "n_sfail", "last_errno") if k in msg}
            elif kind in ("obs", "dsum"):
                s["n_obs"] += 1
                s["rx_times"].append(t_rx_ms)
                tok = str(msg.get("device_token") or "")
                cid = str(msg.get("ble_company_id") or "")
                t = t_aligned if t_aligned is not None else t_rx_ms
                rssi = msg.get("rssi_dbm") if kind == "obs" else msg.get("rssi_mean")
                s["win"].append((t, tok, cid, rssi))
                s["recent"].append({"t": t, "tok": tok[:8], "rssi": rssi,
                                    "pdu": msg.get("ble_pdu_type") or msg.get("wifi_frame_subtype") or "",
                                    "cid": cid, "mod": msg.get("modality", ""), "watch": watch})

    def on_dgram(self, oid: str, boot_id: int, seq: int, t_rx_ms: int, port: str | None = None) -> None:
        """UDP 데이터그램 머리말: boot_id 변경 = 재부팅, seq 공백 = 유실(늦게 오면 되돌림, net_udp.SeqTracker 와 같은 규칙)."""
        with self.lock:
            s = self._sensor(oid)
            if s["first_rx"] is None:
                s["first_rx"] = t_rx_ms
            s["last_rx"] = t_rx_ms
            if port:
                s["port"], s["conn"] = port, conn_kind(port)
            if s["boot_id"] is not None and s["boot_id"] != boot_id:
                s["reboots"] += 1
                s["hb_prev"] = {}
            s["boot_id"] = boot_id
            d, key = s["dg"], boot_id
            seen = d["seen"].setdefault(key, set())
            if seq in seen:
                d["duplicate"] += 1
                return
            seen.add(seq)
            d["received"] += 1
            nxt = d["next"].get(key)
            if nxt is None or seq == nxt:
                d["next"][key] = seq + 1
            elif seq > nxt:
                d["lost"] += seq - nxt
                d["next"][key] = seq + 1
            else:
                d["reordered"] += 1
                d["lost"] -= 1

    def on_udp_stats(self, udp: dict) -> None:
        with self.lock:
            for oid, st in udp.items():
                if oid.startswith("_") or not isinstance(st, dict):
                    continue
                self._sensor(oid)["udp_stats"] = st

    def set_pins(self, pins: list[str]) -> list[str]:
        clean = list(dict.fromkeys(normalize_pin(p) for p in pins))
        with self.lock:
            self.pins = clean
        return clean

    # --- 판정 ---
    def tick(self, now_ms: int) -> list[dict]:
        """상태를 다시 판정하고 바뀐 센서의 변화 기록(src "health" 줄 내용)을 돌려준다. 녹화 중이면 기록한다."""
        if not self.cfg:
            return []
        changes = []
        with self.lock:
            for s in self.sensors.values():
                age = None if s["last_rx"] is None else (now_ms - s["last_rx"]) / 1000
                st = state_of(age, self.cfg)
                if st != s["state"]:
                    ch = {"t_host_ms": now_ms, "src": "health", "observer_id": s["id"], "state": st,
                          "prev": s["state"], "since_last_rx_s": None if age is None else round(age, 3)}
                    if st == "offline" and s["state"] is not None:
                        s["disconnects"] += 1
                    s["state"], s["state_since"] = st, now_ms
                    s["history"].append({"t": now_ms, "state": st, "prev": ch["prev"]})
                    del s["history"][:-HISTORY_LEN]
                    changes.append(ch)
        rec = self.recorder_get()
        if rec:
            for ch in changes:
                rec.write(ch)
        return changes

    def _trim(self, s: dict, now_ms: int) -> None:
        while s["rx_times"] and s["rx_times"][0] < now_ms - RATE_WINDOW_MS:
            s["rx_times"].popleft()
        if self.cfg:
            lim = max(t for t, *_ in s["win"]) - self.cfg["window_s"] * 1000 if s["win"] else 0
            while s["win"] and s["win"][0][0] < lim:
                s["win"].popleft()

    def snapshot(self, now_ms: int) -> dict:
        """화면용 요약: 센서 목록 + pin 요약. 토큰은 앞 8자."""
        out = []
        with self.lock:
            for s in sorted(self.sensors.values(), key=lambda x: x["id"]):
                self._trim(s, now_ms)
                age = None if s["last_rx"] is None else (now_ms - s["last_rx"]) / 1000
                d = s["dg"]
                tot = d["received"] + d["lost"]
                out.append({"id": s["id"], "conn": s["conn"], "fw": s["fw"], "net_proto": s["net_proto"],
                            "state": s["state"] or (state_of(age, self.cfg) if self.cfg else None),
                            "age_s": age, "obs_per_s": len(s["rx_times"]) / (RATE_WINDOW_MS / 1000),
                            "n_obs": s["n_obs"], "dgram_received": d["received"], "dgram_lost": d["lost"],
                            "dgram_loss": (d["lost"] / tot) if tot else None, "reboots": s["reboots"],
                            "disconnects": s["disconnects"], "hb_delta": dict(s["hb_delta"]),
                            "hb_age_s": None if not s["hb"] else (now_ms - s["hb"]["t_rx"]) / 1000})
            pins = [self._pin_summary(p, now_ms) for p in self.pins] if self.cfg else []
        return {"cfg": self.cfg, "sensors": out, "pins": pins}

    def _pin_summary(self, pin: str, now_ms: int) -> dict:
        w_ms = self.cfg["window_s"] * 1000
        c_ms = self.cfg["coobs_window_s"] * 1000
        rows, hit_bins, active = [], {}, []
        for s in sorted(self.sensors.values(), key=lambda x: x["id"]):
            off = (self.clock.offset.get(s["id"]) if self.clock else None) or 0
            t_now = now_ms  # 정렬 시각은 호스트 시각 축이므로 같은 now 를 쓴다
            pts = [(t, r) for t, tok, cid, r in s["win"] if t > t_now - w_ms and pin_match(pin, tok, cid)]
            if s["state"] in (None, "online", "stale"):
                active.append(s["id"])
            ts = sorted(t for t, _ in pts)
            rs = sorted(r for _, r in pts if isinstance(r, (int, float)))
            gaps = [(b - a) / 1000 for a, b in zip(ts, ts[1:])]
            gs = sorted(gaps)
            last = ts[-1] if ts else None
            rows.append({"id": s["id"], "n": len(ts), "rate": len(ts) / self.cfg["window_s"],
                         "rssi_med": _q(rs, 0.5), "rssi_p10": _q(rs, 0.1), "rssi_p90": _q(rs, 0.9),
                         "rssi_max": rs[-1] if rs else None,
                         "last_ago_s": None if last is None else max(0.0, (t_now - last) / 1000),
                         "gap_med_s": _q(gs, 0.5), "gap_max_s": gs[-1] if gs else None, "offset_ms": off})
            hit_bins[s["id"]] = {int((t_now - t) // c_ms) for t in ts if 0 <= t_now - t < w_ms}
        n_bins = int(w_ms // c_ms)
        seen_by = [r["id"] for r in rows if r["n"] > 0]
        all_bins = sum(1 for k in range(n_bins) if active and all(k in hit_bins.get(i, ()) for i in active))
        return {"pin": pin if pin.startswith("cid:") else pin[:8], "key": pin, "sensors": rows,
                "n_seen": len(seen_by), "n_active": len(active), "n_bins": n_bins,
                "all_bins_ratio": (all_bins / n_bins) if (n_bins and active) else None}

    def detail(self, oid: str, now_ms: int) -> dict | None:
        with self.lock:
            s = self.sensors.get(oid)
            if s is None:
                return None
            return {"id": oid, "conn": s["conn"], "port": s["port"], "fw": s["fw"], "net_proto": s["net_proto"],
                    "state": s["state"], "boot_id": s["boot_id"], "reboots": s["reboots"],
                    "recent": list(s["recent"])[::-1], "hb": s["hb"], "udp_stats": s["udp_stats"], "net": s["net"],
                    "offset_ms": self.clock.offset.get(oid) if self.clock else None,
                    "history": list(s["history"])[::-1], "now": now_ms}
