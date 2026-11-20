"""보정 세션 관리(S15P31B104-240, 08 문서 §2–6): 라벨 입력 → 관측 기록 → 학습(작업 스레드) → 게이트 → 활성.

상태: RECORDING → FINISHING(마지막 시행 끝까지 관측이 들어오길 기다림) → TRAINING → ACTIVE | CANDIDATE | REJECTED | FAILED,
또는 ABORTED. 한 분석기 세션 문맥(`room_session_id`)에 진행 중 보정은 하나.

- 관측 기록: 엔진 메인 루프가 `drain()` 을 틱마다 부른다. 그 고사실 버퍼에서 직전 커서 뒤 ~ 워터마크까지 관측을 꺼내
  `sessions/<calib_id>/rows.csv` 에 `t_obs,t_server,receiver,rssi,src` 로 쓴다. `src` 는 이 세션 안에서만 쓰는 정수 번호이고
  토큰(src_key) 원문은 디스크·로그·status 에 남기지 않는다(번호 ↔ 토큰 표는 메모리에만, 세션이 끝나면 버림).
- 대상(안경) = 세션 동안 `name_pattern_id` 가 설정 패턴(`GLASSPIPE_CALIB_TARGET_PATTERNS`, 기본 `?P1`)과 한 번이라도 맞은
  송신원 전부(주소 교체로 여럿이면 합침) — 수작업 경로 `aiglass fp_charz.recording_sources` 와 같은 규칙.
- 라벨 시계: `clock="obs"` 는 관측 시각(t_obs, 노트북 시계 기반)을 그대로, `clock="server"`(기본, 시각을 안 주면 분석기 수신 시각)는
  기록 관측의 `median(t_server − t_obs)` 만큼 빼서 관측 시각으로 바꾼다(노트북·서버 시계 차 + 전송 지연 중앙값 보정).
- 분석기 프로세스가 재시작되면 진행 중 보정은 사라진다(메모리 상태). 다시 시작해야 한다.
- 보정 중인 고사실의 서비스 사건 전송은 엔진이 멈춘다(`suppress_events`, 착용자 이동이 경보·자리 사건으로 가지 않게).
"""
from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import json
import logging
import re
import secrets
import statistics
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

from glasspipe.contract import DataKind, RoomContext

from .store import CalibrationStore, StoreError, _atomic_write
from .train import CalibrationError, CalParams, CalRow, Trial, params_dict, train_fpmap

log = logging.getLogger("glasspipe.calibrate")

RECORDING, FINISHING, TRAINING = "RECORDING", "FINISHING", "TRAINING"
ACTIVE, CANDIDATE, REJECTED, FAILED, ABORTED = "ACTIVE", "CANDIDATE", "REJECTED", "FAILED", "ABORTED"
OPEN_STATES = (RECORDING, FINISHING, TRAINING)
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")
_LABEL_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
OFFSET_SAMPLES = 20000


class CalibrationRequestError(ValueError):
    """요청 오류. `status` = HTTP 상태(400 형식, 404 없음, 409 상태 충돌)."""

    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


def _utc_stamp(ms: int) -> str:
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


@dataclasses.dataclass
class _Label:
    trial_id: str
    seat: str
    t0: int | None
    t1: int | None
    clock: str
    status: str = "open"   # open | done | cancelled


class CalibrationSession:
    """보정 세션 1개(관측 기록·라벨). 잠금은 관리자가 잡는다."""

    def __init__(self, calib_id: str, room: RoomContext, seats: list[dict], target_patterns: frozenset[str],
                 sdir: Path, started_ms: int, params: CalParams, data_status: str | None):
        self.calib_id = calib_id
        self.room = room
        self.seats = seats            # [{fp_seat_id, layout_seat_id, label}] (비면 라벨에서)
        self.targets = target_patterns
        self.dir = sdir
        self.started_ms = started_ms
        self.params = params
        self.data_status = data_status
        self.state = RECORDING
        self.cursor_ms: int | None = None
        self.labels: list[_Label] = []
        self.src_idx: dict[str, int] = {}
        self.target_idx: set[int] = set()
        self.offsets: deque = deque(maxlen=OFFSET_SAMPLES)
        self.n_rows = 0
        self.n_target_rows = 0
        self.per_sensor_target: dict[str, int] = {}
        self.data_kinds: set[str] = set()
        self.finish_until_ms: int | None = None
        self.finish_deadline: float | None = None
        self.activate_on_pass = True
        self.result: dict | None = None
        self.error: str | None = None
        self.fpmap_id: str | None = None
        self.ended_ms: int | None = None
        self.dir.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.dir / "rows.csv", "w", encoding="utf-8", newline="")
        self._w = csv.writer(self._fh)
        self._w.writerow(["t_obs", "t_server", "receiver", "rssi", "src"])

    # ------------------------------------------------------------ 관측

    def add(self, observations) -> int:
        n = 0
        for o in observations:
            if o.rssi_dbm is None:
                continue
            i = self.src_idx.setdefault(o.src_key, len(self.src_idx))
            if o.name_pattern_id and i not in self.target_idx:
                if self.targets.intersection(p.strip() for p in o.name_pattern_id.split(";")):
                    self.target_idx.add(i)
            self._w.writerow([o.t_obs_ms, o.t_server_ms, o.receiver_id, o.rssi_dbm, i])
            self.offsets.append(o.t_server_ms - o.t_obs_ms)
            self.data_kinds.add(o.data_kind.value if isinstance(o.data_kind, DataKind) else str(o.data_kind))
            n += 1
        self.n_rows += n
        if n:
            self._fh.flush()
        return n

    def close_file(self) -> None:
        try:
            self._fh.close()
        except OSError:
            pass
        self.src_idx = {}   # 토큰 ↔ 번호 표는 기록이 끝나면 버린다

    def clock_offset_ms(self) -> int | None:
        return int(statistics.median(self.offsets)) if self.offsets else None

    def to_obs_ms(self, t: int, clock: str) -> int:
        if clock == "obs":
            return t
        off = self.clock_offset_ms()
        if off is None:
            raise CalibrationError("관측이 없어 서버 시각 라벨을 관측 시각으로 바꿀 수 없습니다")
        return t - off

    def read_target_rows(self) -> list[CalRow]:
        out = []
        with open(self.dir / "rows.csv", encoding="utf-8", newline="") as f:
            rd = csv.reader(f)
            next(rd, None)
            for row in rd:
                if int(row[4]) in self.target_idx:
                    out.append(CalRow(int(row[0]), row[2], float(row[3])))
        return out

    # ------------------------------------------------------------ 표시

    def summary(self) -> dict:
        done = [lb for lb in self.labels if lb.status == "done"]
        per_seat: dict[str, int] = {}
        for lb in done:
            per_seat[lb.seat] = per_seat.get(lb.seat, 0) + 1
        open_ = next((lb for lb in self.labels if lb.status == "open"), None)
        return {"calib_id": self.calib_id, "state": self.state, "room_session_id": self.room.room_session_id,
                "room_id": self.room.room_id, "layout_version": self.room.layout_version,
                "sensors": sorted(self.room.sensor_uids), "started_ms": self.started_ms, "ended_ms": self.ended_ms,
                "seats": [s["fp_seat_id"] for s in self.seats] or None,
                "trials_done": len(done), "trials_per_seat": per_seat,
                "open_trial": {"trial_id": open_.trial_id, "seat": open_.seat} if open_ else None,
                "rows": self.n_rows, "target_sources": len(self.target_idx),
                "clock_offset_ms": self.clock_offset_ms(), "fpmap_id": self.fpmap_id, "error": self.error,
                "result": self.result}


class CalibrationManager:
    """보정 세션들과 저장소. 엔진(메인 루프)·HTTP 스레드·학습 스레드가 함께 부르므로 내부 잠금을 쓴다."""

    def __init__(self, root: Path, *, target_patterns=("?P1",), auto_activate: bool = True,
                 deadline_s: float | None = 7.0, params: CalParams | None = None, env: str = "dev",
                 wall_ms: Callable[[], int] = lambda: int(time.time() * 1000), finish_timeout_s: float = 30.0,
                 train_inline: bool = False):
        self.store = CalibrationStore(root, wall_ms=wall_ms)
        self.targets = frozenset(target_patterns)
        self.auto_activate = auto_activate
        self.deadline_s = deadline_s
        self.params = params or CalParams()
        self.env = env
        self._wall_ms = wall_ms
        self.finish_timeout_s = finish_timeout_s
        self.train_inline = train_inline       # 시험용: 학습을 drain 호출 스레드에서 바로
        self._lock = threading.RLock()
        self._sessions: dict[str, CalibrationSession] = {}
        self._by_room: dict[str, str] = {}     # room_session_id → 진행 중 calib_id
        self._threads: list[threading.Thread] = []

    # ------------------------------------------------------------ 엔진 쪽

    def resolve_room(self, room: RoomContext) -> RoomContext:
        """활성 보정 맵이 있으면 문맥 fpmap_id 를 그 맵으로 바꾼다(없으면 그대로 = 기존 설정 맵)."""
        a = self.store.lookup(room.room_id, room.layout_version)
        if a is None or a.get("fpmap_id") == room.fpmap_id:
            return room
        return dataclasses.replace(room, fpmap_id=a["fpmap_id"])

    def fpmap_file(self, fpmap_id: str | None) -> Path | None:
        p = self.store.fpmap_path(fpmap_id) if fpmap_id else None
        return p if p is not None and p.is_file() else None

    def suppress_events(self, room_session_id: str) -> bool:
        with self._lock:
            cid = self._by_room.get(room_session_id)
            return cid is not None and self._sessions[cid].state in (RECORDING, FINISHING)

    def drain(self, source, active_rsids) -> None:
        """틱마다: 기록 중 세션에 새 관측을 더하고, 마감 조건이 된 세션의 학습을 시작한다."""
        start = []
        with self._lock:
            for cid in list(self._by_room.values()):
                s = self._sessions[cid]
                if s.state not in (RECORDING, FINISHING):
                    continue
                rsid = s.room.room_session_id
                if rsid in active_rsids:
                    wm = source.watermark_ms(rsid)
                    if wm is not None:
                        if s.cursor_ms is None:
                            s.cursor_ms = wm
                        elif wm > s.cursor_ms:
                            s.add(source.window(rsid, s.cursor_ms, wm))
                            s.cursor_ms = wm
                if s.state == FINISHING and (
                        (s.cursor_ms is not None and s.finish_until_ms is not None and s.cursor_ms >= s.finish_until_ms)
                        or time.monotonic() >= (s.finish_deadline or 0) or rsid not in active_rsids):
                    s.state = TRAINING
                    s.close_file()
                    start.append(s)
        for s in start:
            if self.train_inline:
                self._train(s)
            else:
                th = threading.Thread(target=self._train, args=(s,), name=f"calib-train-{s.calib_id}", daemon=True)
                self._threads.append(th)
                th.start()

    # ------------------------------------------------------------ 라벨 입력(HTTP 등)

    def start(self, room: RoomContext, seats: list[dict] | None = None, data_status: str | None = None) -> dict:
        if room.layout_version is None:
            raise CalibrationRequestError("세션 문맥에 layoutVersion 이 없어 보정할 수 없습니다", 409)
        if not room.sensor_uids:
            raise CalibrationRequestError("세션 문맥에 센서가 없습니다", 409)
        if data_status is not None and data_status not in ("real", "lab_experiment", "synthetic"):
            raise CalibrationRequestError("dataStatus 는 real|lab_experiment|synthetic")
        norm = self._norm_seats(seats or [])
        with self._lock:
            cur = self._by_room.get(room.room_session_id)
            if cur is not None and self._sessions[cur].state in OPEN_STATES:
                raise CalibrationRequestError(f"이 세션에 진행 중인 보정이 있습니다: {cur}", 409)
            now = self._wall_ms()
            cid = f"cal-{_utc_stamp(now)}-{secrets.token_hex(2)}"
            s = CalibrationSession(cid, room, norm, self.targets, self.store.sessions_dir / cid, now, self.params,
                                   data_status)
            self._sessions[cid] = s
            self._by_room[room.room_session_id] = cid
        log.info(json.dumps({"event": "calibration_started", "calib_id": cid, "room_session_id": room.room_session_id,
                             "layout_version": room.layout_version, "seats": len(norm)}))
        return s.summary()

    @staticmethod
    def _norm_seats(seats: list[dict]) -> list[dict]:
        out, seen = [], set()
        for i, x in enumerate(seats):
            if not isinstance(x, dict):
                raise CalibrationRequestError(f"seats[{i}] 는 객체")
            lid = x.get("seatId")
            lid = str(lid) if isinstance(lid, (int, str)) and not isinstance(lid, bool) and str(lid) else None
            lab = x.get("seatLabel") or x.get("label")
            fid = x.get("fpSeatId") or lab or lid
            if not isinstance(fid, str) or not _LABEL_RE.match(fid):
                raise CalibrationRequestError(f"seats[{i}] 자리 이름 형식 오류(영문·숫자·._- 64자 이내)")
            if fid in seen:
                raise CalibrationRequestError(f"seats 중복: {fid}")
            seen.add(fid)
            out.append({"fp_seat_id": fid, "layout_seat_id": lid, "label": lab if isinstance(lab, str) else fid})
        return out

    def _get(self, calib_id: str) -> CalibrationSession:
        s = self._sessions.get(calib_id)
        if s is None:
            raise CalibrationRequestError("없는 보정 세션", 404)
        return s

    def trial(self, calib_id: str, action: str, seat: str | None = None, t_ms: int | None = None,
              clock: str = "server", trial_id: str | None = None) -> dict:
        """시행 라벨. action = start(자리 필요) | end | cancel. 시각을 안 주면 분석기 수신 시각(clock=server)."""
        if clock not in ("server", "obs"):
            raise CalibrationRequestError("clock 은 server|obs")
        if t_ms is not None and (isinstance(t_ms, bool) or not isinstance(t_ms, int)):
            raise CalibrationRequestError("tMs 는 정수 epoch ms")
        if t_ms is None:
            t_ms, clock = self._wall_ms(), "server"
        with self._lock:
            s = self._get(calib_id)
            if s.state != RECORDING:
                raise CalibrationRequestError(f"기록 중이 아닙니다({s.state})", 409)
            open_ = next((lb for lb in s.labels if lb.status == "open"), None)
            if action == "start":
                if not isinstance(seat, str) or not _LABEL_RE.match(seat):
                    raise CalibrationRequestError("seat 형식 오류")
                if s.seats and seat not in {x["fp_seat_id"] for x in s.seats}:
                    raise CalibrationRequestError(f"보정 자리 목록에 없는 자리: {seat}")
                if open_ is not None:      # 끝내지 않은 시행이 있으면 취소(수작업 경로의 '취소한 시행은 뺀다')
                    open_.status = "cancelled"
                tid = trial_id if isinstance(trial_id, str) and _LABEL_RE.match(trial_id) else \
                    f"t{len(s.labels) + 1:03d}-{seat}"
                s.labels.append(_Label(tid, seat, t_ms, None, clock))
                return {"trial_id": tid, "seat": seat, "status": "open", "cancelled_previous": open_ is not None}
            if open_ is None:
                raise CalibrationRequestError("열린 시행이 없습니다", 409)
            if action == "end":
                if open_.clock != clock:
                    raise CalibrationRequestError("시행 시작·끝의 clock 이 다릅니다")
                if t_ms <= open_.t0:
                    raise CalibrationRequestError("끝 시각이 시작보다 빠릅니다")
                open_.t1, open_.status = t_ms, "done"
            elif action == "cancel":
                open_.status = "cancelled"
            else:
                raise CalibrationRequestError("action 은 start|end|cancel")
            return {"trial_id": open_.trial_id, "seat": open_.seat, "status": open_.status}

    def add_trials(self, calib_id: str, trials: list[dict], clock: str = "obs") -> int:
        """시작·끝을 모두 아는 시행을 한꺼번에(재생·사후 라벨). [{trialId?, seat, t0Ms, t1Ms}]."""
        n = 0
        for x in trials:
            self.trial(calib_id, "start", seat=x.get("seat"), t_ms=x.get("t0Ms"), clock=clock,
                       trial_id=x.get("trialId"))
            self.trial(calib_id, "end", t_ms=x.get("t1Ms"), clock=clock)
            n += 1
        return n

    def finish(self, calib_id: str, activate: bool | None = None) -> dict:
        """기록을 끝내고 학습을 예약한다. 마지막 시행 끝 시각까지 관측이 들어오면(또는 제한 시간) 학습 시작."""
        with self._lock:
            s = self._get(calib_id)
            if s.state != RECORDING:
                raise CalibrationRequestError(f"기록 중이 아닙니다({s.state})", 409)
            if any(lb.status == "open" for lb in s.labels):
                raise CalibrationRequestError("끝나지 않은 시행이 있습니다(end 또는 cancel)", 409)
            done = [lb for lb in s.labels if lb.status == "done"]
            if not done:
                raise CalibrationRequestError("끝난 시행이 없습니다", 409)
            try:
                s.finish_until_ms = max(s.to_obs_ms(lb.t1, lb.clock) for lb in done)
            except CalibrationError as e:
                raise CalibrationRequestError(str(e), 409) from None
            s.finish_deadline = time.monotonic() + self.finish_timeout_s
            s.activate_on_pass = self.auto_activate if activate is None else bool(activate)
            s.state = FINISHING
            s.ended_ms = self._wall_ms()
            return s.summary()

    def abort(self, calib_id: str) -> dict:
        with self._lock:
            s = self._get(calib_id)
            if s.state not in (RECORDING, FINISHING):
                raise CalibrationRequestError(f"중단할 수 없는 상태({s.state})", 409)
            s.state = ABORTED
            s.ended_ms = self._wall_ms()
            s.close_file()
            return s.summary()

    def activate(self, room_id: str, layout_version: int, fpmap_id: str) -> dict:
        try:
            return self.store.activate(room_id, layout_version, fpmap_id, by="api")
        except StoreError as e:
            raise CalibrationRequestError(str(e), 409) from None

    def rollback(self, room_id: str, layout_version: int) -> dict | None:
        try:
            return self.store.rollback(room_id, layout_version)
        except StoreError as e:
            raise CalibrationRequestError(str(e), 409) from None

    def wait_idle(self, timeout: float = 30.0) -> None:
        for th in list(self._threads):
            th.join(timeout)

    # ------------------------------------------------------------ 학습(작업 스레드)

    def _train(self, s: CalibrationSession) -> None:
        t0 = time.monotonic()
        try:
            labels = [lb for lb in s.labels if lb.status == "done"]
            trials = [Trial(lb.trial_id, lb.seat, s.to_obs_ms(lb.t0, lb.clock), s.to_obs_ms(lb.t1, lb.clock))
                      for lb in labels]
            seats = [x["fp_seat_id"] for x in s.seats] or sorted({t.seat for t in trials})
            seat_map = {x["fp_seat_id"]: {"layout_seat_id": x["layout_seat_id"], "label": x["label"]} for x in s.seats}
            rows = s.read_target_rows()
            replay = bool(s.data_kinds) and "LIVE" not in s.data_kinds
            data_status = s.data_status or ("lab_experiment" if replay else "real")
            room = s.room
            fid = f"cal-{_SAFE.sub('-', room.room_id)[:40]}-v{room.layout_version}-{_utc_stamp(s.started_ms)}-{s.calib_id[-4:]}"
            res = train_fpmap(rows, trials, seats=seats, sensors=list(room.sensor_uids), seat_map=seat_map,
                              fpmap_id=fid, room_id=room.room_id, layout_version=room.layout_version,
                              params=s.params, data_status=data_status, deadline_s=self.deadline_s,
                              basis={"calib_id": s.calib_id, "label_clock_offset_ms": s.clock_offset_ms(),
                                     "target_rule": f"name_pattern_id ∈ {sorted(self.targets)}",
                                     "n_target_sources": len(s.target_idx),
                                     "threshold_basis": "S15P31B104-237 one_session(τ30·α1·0.95, 마감 7 s). 서버 1세션 보정"})
            report = res.report() | {"params": params_dict(s.params), "data_status": data_status,
                                     "train_s": round(time.monotonic() - t0, 2), "n_target_rows": len(rows),
                                     "labels": [dataclasses.asdict(lb) for lb in s.labels]}
            state = REJECTED
            if res.doc is not None:
                self.store.write_fpmap(res.doc)
                s.fpmap_id = res.doc["fpmap_id"]
            if res.passed and res.doc is not None:
                state = CANDIDATE
                if self.env == "prod" and data_status != "real":
                    report["activation_skipped"] = "prod 는 실측(real) 맵만 활성"
                elif s.activate_on_pass:
                    report["activation"] = self.store.activate(room.room_id, room.layout_version, s.fpmap_id,
                                                               calib_id=s.calib_id, by="auto")
                    state = ACTIVE
            elif res.error:
                report["error"] = res.error
            with self._lock:
                s.result, s.state = report, state
        except Exception as e:  # noqa: BLE001 — 학습 실패가 분석기를 멈추지 않게
            with self._lock:
                s.error, s.state = f"{e.__class__.__name__}: {e}"[:300], FAILED
            report = {"error": s.error}
        try:
            _atomic_write(s.dir / "report.json",
                          (json.dumps(s.summary(), ensure_ascii=False, indent=1, default=str) + "\n").encode("utf-8"))
        except OSError:
            pass
        log.info(json.dumps({"event": "calibration_trained", "calib_id": s.calib_id, "state": s.state,
                             "fpmap_id": s.fpmap_id, "error": s.error}, ensure_ascii=False))

    # ------------------------------------------------------------ 상태

    def get(self, calib_id: str) -> dict:
        with self._lock:
            return self._get(calib_id).summary()

    def status(self) -> dict:
        with self._lock:
            sessions = [s.summary() for s in self._sessions.values()]
        for x in sessions:      # /status 에는 시행별 행을 빼고 요약만
            if x.get("result"):
                r = x["result"]
                x["result"] = {k: r.get(k) for k in ("passed", "fpmap_id", "error", "activation", "activation_skipped")} | {
                    "gates": [{k: g.get(k) for k in ("name", "passed", "reason")} for g in r.get("gates") or []],
                    "holdout_acc": (r.get("holdout") or {}).get("acc")}
        return {"enabled": True, "target_patterns": sorted(self.targets), "auto_activate": self.auto_activate,
                "params": params_dict(self.params), "sessions": sessions, "store": self.store.status()}


def parse_json_body(raw: bytes) -> dict[str, Any]:
    try:
        doc = json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, ValueError):
        raise CalibrationRequestError("본문이 UTF-8 JSON 이 아닙니다") from None
    if not isinstance(doc, dict):
        raise CalibrationRequestError("본문은 JSON 객체")
    return doc
